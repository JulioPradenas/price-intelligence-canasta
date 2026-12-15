"""Reconciliación de las contribuciones al índice de canasta.

La jerarquía es canasta (ámbito) → clase IPC → producto IPC. El grupo IPC de alimentos es un solo nodo,
así que el nivel que suma de verdad es la clase (carnes, frutas, lácteos, ...). Se reconcilian
contribuciones `100 · w_i · precio_relativo`, que suman al índice. Los precios individuales no se reconcilian.

La canasta es estable: solo entran productos con dato todas las semanas, y el peso IPC se renormaliza
una vez entre ellos. Así la matriz S no cambia en el tiempo. El índice publicado repondera cada semana
según qué productos tienen dato, y por eso no es el que se reconcilia.
"""

from datetime import timedelta

import lightgbm as lgb
import numpy as np
import pandas as pd
from hierarchicalforecast.core import HierarchicalReconciliation
from hierarchicalforecast.methods import BottomUp, MinTrace
from hierarchicalforecast.utils import aggregate
from mlforecast import MLForecast
from mlforecast.lag_transforms import RollingMean
from mlforecast.target_transforms import Differences

from pic.forecasting.backtest import FREQ, HORIZON, N_WINDOWS, STEP_SIZE
from pic.forecasting.global_model import MODEL_NAME
from pic.forecasting.metrics import evaluate

SPEC = [["ambito"], ["ambito", "clase"], ["ambito", "clase", "producto"]]
BOTTOM_UP = f"{MODEL_NAME}/BottomUp"
MINT = f"{MODEL_NAME}/MinTrace_method-mint_shrink"
METHODS = (MODEL_NAME, BOTTOM_UP, MINT)
# Mismo espacio de features que el modelo de precios, con menos árboles: aquí hay ~60 series, no 1.614.
INDEX_PARAMS = {
    "n_estimators": 200,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 20,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "random_state": 0,
    "verbose": -1,
    "n_jobs": 1,
}
LAGS = [1, 2, 4, 52]

STABLE_SQL = """
WITH observed AS (
    SELECT
        indice.ambito,
        pond.codigo_clase AS clase,
        indice.codigo_producto_ipc AS producto,
        CAST(indice.semana_inicio AS TIMESTAMP) AS ds,
        indice.precio_relativo,
        pond.ponderacion_pct_alimentos AS peso_ipc
    FROM gold.fct_indice_canasta AS indice
    INNER JOIN silver.ponderadores_ipc AS pond ON indice.codigo_producto_ipc = pond.codigo_producto
),
span AS (
    SELECT ambito, count(DISTINCT ds) AS n_semanas
    FROM observed
    GROUP BY ambito
),
stable AS (
    SELECT observed.ambito, observed.producto
    FROM observed
    INNER JOIN span USING (ambito)
    GROUP BY observed.ambito, observed.producto, span.n_semanas
    HAVING count(DISTINCT observed.ds) = span.n_semanas
),
weights AS (
    SELECT stable.ambito, stable.producto, any_value(observed.peso_ipc) AS peso_ipc
    FROM stable
    INNER JOIN observed USING (ambito, producto)
    GROUP BY stable.ambito, stable.producto
),
renorm AS (
    SELECT ambito, producto, peso_ipc, peso_ipc / sum(peso_ipc) OVER (PARTITION BY ambito) AS peso
    FROM weights
)
SELECT observed.ambito, observed.clase, observed.producto, observed.ds, 100 * renorm.peso * observed.precio_relativo AS y, renorm.peso
FROM observed
INNER JOIN renorm USING (ambito, producto)
"""


def fill_missing_weeks(bottom: pd.DataFrame) -> pd.DataFrame:
    """Completa lunes faltantes interpolando la contribución. Hay un lunes sin dato (2022-05-02) y mlforecast exige grilla W-MON."""
    frames = []
    for (ambito, clase, producto), part in bottom.groupby(["ambito", "clase", "producto"], sort=False):
        ordered = part.sort_values("ds").set_index("ds")
        full = pd.date_range(ordered.index.min(), ordered.index.max(), freq=FREQ)
        ordered = ordered.reindex(full)
        ordered["y"] = ordered["y"].interpolate(method="time")
        if "peso" in ordered.columns:
            ordered["peso"] = ordered["peso"].ffill().bfill()
        ordered = ordered.reset_index(names="ds")
        ordered["ambito"] = ambito
        ordered["clase"] = clase
        ordered["producto"] = producto
        frames.append(ordered)
    filled = pd.concat(frames, ignore_index=True)
    if filled["y"].isna().any():
        raise ValueError("quedaron contribuciones vacías después de interpolar la grilla semanal")
    return filled


def load_stable_contributions(con) -> pd.DataFrame:
    """Contribuciones semanales de la canasta estable. `y` suma al índice de esa canasta."""
    frame = con.execute(STABLE_SQL).df()
    frame["ds"] = pd.to_datetime(frame["ds"])
    return fill_missing_weeks(frame)


def build_hierarchy(bottom: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """`Y_df` con todos los niveles, matriz S y tags de hierarchicalforecast."""
    frame = bottom[["ambito", "clase", "producto", "ds", "y"]].copy()
    frame["ds"] = pd.to_datetime(frame["ds"])
    y_df, s_df, tags = aggregate(frame, SPEC)
    return y_df, s_df, tags


def max_aggregation_gap(y_df: pd.DataFrame, s_df: pd.DataFrame, value: str = "y") -> float:
    """Máxima |S · hojas − serie| sobre todas las fechas. Cero si la jerarquía es coherente."""
    bottom_columns = [column for column in s_df.columns if column != "unique_id"]
    wide = y_df.pivot(index="ds", columns="unique_id", values=value)
    summing = s_df.set_index("unique_id")[bottom_columns]
    reconstructed = wide[bottom_columns].to_numpy() @ summing.to_numpy().T
    actual = wide[summing.index].to_numpy()
    return float(np.nanmax(np.abs(reconstructed - actual)))


def origin_cutoffs(dates: pd.Series, h: int = HORIZON, n_windows: int = N_WINDOWS, step_size: int = STEP_SIZE) -> list[pd.Timestamp]:
    """Orígenes del backtest: el último deja h semanas observadas, y hacia atrás se retrocede `step_size`."""
    last = pd.Timestamp(pd.Series(dates).max())
    return [last - timedelta(days=7 * int(h + step_size * i)) for i in reversed(range(n_windows))]


def _forecaster(params: dict | None, lags: list[int]) -> MLForecast:
    model = lgb.LGBMRegressor(**{**INDEX_PARAMS, **(params or {})})
    return MLForecast(
        models={MODEL_NAME: model},
        freq=FREQ,
        lags=lags,
        lag_transforms={1: [RollingMean(window_size=4), RollingMean(window_size=13)]},
        date_features=["month", "week"],
        target_transforms=[Differences([1])],
        num_threads=1,
    )


def forecast_origin(
    y_df: pd.DataFrame,
    s_df: pd.DataFrame,
    tags: dict,
    cutoff: pd.Timestamp,
    h: int = HORIZON,
    params: dict | None = None,
    lags: list[int] | None = None,
) -> pd.DataFrame:
    """Pronóstico de un origen y su versión reconciliada (BottomUp y MinT-shrink). Entrena solo con ds <= cutoff."""
    train = y_df.loc[y_df["ds"] <= cutoff, ["unique_id", "ds", "y"]]
    forecaster = _forecaster(params, lags or LAGS)
    forecaster.fit(train, fitted=True, static_features=[])
    predicted = forecaster.predict(h=h)
    fitted = forecaster.forecast_fitted_values().drop(columns=["h"])
    reconciled = HierarchicalReconciliation(reconcilers=[BottomUp(), MinTrace(method="mint_shrink")]).reconcile(
        Y_hat_df=predicted, Y_df=fitted, S_df=s_df, tags=tags
    )
    reconciled["cutoff"] = pd.Timestamp(cutoff)
    observed = y_df[["unique_id", "ds", "y"]]
    return reconciled.drop(columns="y", errors="ignore").merge(observed, on=["unique_id", "ds"], how="left")


def backtest_reconciled(
    y_df: pd.DataFrame,
    s_df: pd.DataFrame,
    tags: dict,
    h: int = HORIZON,
    n_windows: int = N_WINDOWS,
    step_size: int = STEP_SIZE,
    params: dict | None = None,
    lags: list[int] | None = None,
) -> pd.DataFrame:
    pieces = []
    for cutoff in origin_cutoffs(y_df["ds"], h=h, n_windows=n_windows, step_size=step_size):
        pieces.append(forecast_origin(y_df, s_df, tags, cutoff, h=h, params=params, lags=lags))
    return pd.concat(pieces, ignore_index=True)


def index_metrics(forecasts: pd.DataFrame, y_df: pd.DataFrame, tags: dict, models: tuple[str, ...] = METHODS) -> pd.DataFrame:
    """MASE del índice (nivel canasta) por ámbito y horizonte. `models` son las columnas a comparar."""
    rows = []
    scopes = [("todos", list(tags["ambito"])), *[(scope, [scope]) for scope in tags["ambito"]]]
    for label, ids in scopes:
        panel = y_df.loc[y_df["unique_id"].isin(ids), ["unique_id", "ds", "y"]].assign(es_imputado=False)
        part = forecasts[forecasts["unique_id"].isin(ids)]
        metrics = evaluate(part, panel, list(models), levels=())
        metrics["ambito"] = label
        rows.append(metrics)
    return pd.concat(rows, ignore_index=True)
