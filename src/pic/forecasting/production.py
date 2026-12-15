"""Pronóstico productivo del champion: p10/p50/p90 para las 8 semanas siguientes al último dato.

p50 es el LightGBM con los parámetros de `best_params.json`. p10 y p90 salen del cuantil conformal
del backtest (error absoluto en log, por horizonte): el modelo se reentrena con todo el histórico y
los anchos no se reestiman sobre ese ajuste, así que la calibración sigue siendo la del backtest.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from pic.forecasting.conformal import finite_sample_quantile
from pic.forecasting.features import EXOG_COLUMNS, STATIC_COLUMNS
from pic.forecasting.global_model import MODEL_NAME, make_forecaster

FORECAST_COLUMNS = ["unique_id", "ds", "cutoff", "h", "p10", "p50", "p90", "modelo"]


def log_error_widths(backtest: pd.DataFrame, model: str = MODEL_NAME, level: int = 80) -> dict[int, float]:
    """Cuantil de |log(y) − log(yhat)| por horizonte. El nivel 80 da, en la escala del precio, p10 y p90."""
    data = backtest[["ds", "cutoff", "y", model]].dropna().copy()
    data["h"] = (data["ds"] - data["cutoff"]).dt.days // 7
    data["score"] = np.abs(np.log(data["y"]) - np.log(data[model]))
    return {int(horizon): finite_sample_quantile(part["score"].to_numpy(), level) for horizon, part in data.groupby("h")}


def apply_widths(forecasts: pd.DataFrame, widths: dict[int, float], model: str = MODEL_NAME) -> pd.DataFrame:
    """Agrega p10, p50 y p90. `forecasts` trae el punto en escala de precio y la columna `h`."""
    out = forecasts.copy()
    width = np.exp(out["h"].map(widths).to_numpy(dtype=float))
    out["p50"] = out[model]
    out["p10"] = out["p50"] / width
    out["p90"] = out["p50"] * width
    out["modelo"] = MODEL_NAME
    return out


def load_params(path: Path) -> dict:
    params = json.loads(path.read_text())
    params.pop("verbose", None)
    return params


def forecast_prices(frame: pd.DataFrame, future: pd.DataFrame, params: dict, h: int = 8) -> tuple[pd.DataFrame, object]:
    """Ajusta el champion con todo el frame (y en log) y pronostica h semanas en CLP."""
    static = [column for column in STATIC_COLUMNS if column in frame.columns]
    exog = [column for column in EXOG_COLUMNS if column in frame.columns]
    train = frame[["unique_id", "ds", "y", *exog, *static]].copy()
    for column in static:
        train[column] = train[column].astype("category")
    forecaster = make_forecaster(params)
    forecaster.fit(train, static_features=static)
    predicted = forecaster.predict(h=h, X_df=future[["unique_id", "ds", *exog]])
    predicted[MODEL_NAME] = np.exp(predicted[MODEL_NAME])
    return predicted, forecaster


def write_forecast(con, frame: pd.DataFrame) -> None:
    table = frame[FORECAST_COLUMNS]
    con.register("forecast_df", table)
    con.execute("CREATE OR REPLACE TABLE gold.forecast AS SELECT * FROM forecast_df")
    con.unregister("forecast_df")
