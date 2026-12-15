"""Entrena el champion con todo el histórico, lo registra en MLflow y escribe `gold.forecast`.

El asset de Dagster `gold.forecast` y `scripts/publish_forecast.py` usan el mismo flujo: reconstruir el
panel y las features desde el warehouse (son baratos), ajustar LightGBM con los hiperparámetros del
tuning, calcular los anchos conformales del backtest y escribir `data/interim/forecast.parquet` más la
tabla `gold.forecast`. El registro en MLflow se puede desactivar para pruebas.
"""

import os
from pathlib import Path

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(variable, "1")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow  # noqa: E402
import pandas as pd  # noqa: E402

from pic.forecasting.features import build_exog, build_model_frame  # noqa: E402
from pic.forecasting.global_model import MODEL_NAME  # noqa: E402
from pic.forecasting.panel import build_panel, save_panel, series_metadata  # noqa: E402
from pic.forecasting.production import (  # noqa: E402
    apply_widths,
    forecast_prices,
    load_params,
    log_error_widths,
    write_forecast,
)

MODEL_REGISTRY_NAME = "precio_canasta"
ROOT = Path(__file__).resolve().parents[3]


def refresh_interim(con, interim: Path) -> tuple[pd.DataFrame, pd.Timestamp]:
    """Reconstruye panel, metadata y model_frame desde el warehouse y los guarda en `interim`."""
    panel = build_panel(con)
    meta = series_metadata(con)
    last_week = panel["ds"].max()
    exog = build_exog(con, meta, last_week)
    frame = build_model_frame(panel, meta, exog)
    save_panel(panel, interim / "panel_nixtla.parquet")
    meta.to_parquet(interim / "series_meta.parquet", index=False)
    frame.to_parquet(interim / "model_frame.parquet", index=False)
    exog[exog["ds"] > last_week].to_parquet(interim / "exog_futuro.parquet", index=False)
    return frame, last_week


def publish_champion(con, interim: Path, register_mlflow: bool = True) -> pd.DataFrame:
    """Ajusta el champion, escribe `data/interim/forecast.parquet` y `gold.forecast`; devuelve el pronóstico."""
    frame, last_week = refresh_interim(con, interim)
    params = load_params(interim / "best_params.json")
    meta = pd.read_parquet(interim / "series_meta.parquet")
    exog = build_exog(con, meta, last_week)
    future = exog[exog["ds"] > last_week]
    if future.groupby("unique_id").size().min() < 8:
        raise ValueError("el exógeno futuro no cubre 8 semanas")

    widths = log_error_widths(pd.read_parquet(interim / "conformal_tuned_cv.parquet"))
    predicted, forecaster = forecast_prices(frame, future, params)
    predicted["cutoff"] = last_week
    predicted["h"] = (predicted["ds"] - predicted["cutoff"]).dt.days // 7
    forecast = apply_widths(predicted, widths)
    forecast = forecast[["unique_id", "ds", "cutoff", "h", "p10", "p50", "p90", "modelo"]]
    if not (forecast["p10"] < forecast["p50"]).all() or not (forecast["p50"] < forecast["p90"]).all():
        raise ValueError("los cuantiles quedaron desordenados")

    forecast.to_parquet(interim / "forecast.parquet", index=False)
    write_forecast(con, forecast)

    if register_mlflow:
        mlflow.set_tracking_uri(f"sqlite:///{ROOT / 'mlflow.db'}")
        mlflow.set_experiment("champion")
        with mlflow.start_run(run_name="champion"):
            mlflow.log_params({**params, "cutoff": str(last_week.date()), "horizonte": 8})
            mlflow.log_metrics({f"ancho_log_h{horizon}": width for horizon, width in widths.items()})
            info = mlflow.lightgbm.log_model(
                forecaster.models_[MODEL_NAME].booster_,
                name="model",
                registered_model_name=MODEL_REGISTRY_NAME,
            )
        version = info.registered_model_version
        mlflow.MlflowClient().set_registered_model_alias(MODEL_REGISTRY_NAME, "champion", version)

    return forecast
