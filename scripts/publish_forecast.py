"""Ajusta el champion con todo el histórico, registra el alias `champion` y escribe gold.forecast.

    uv run python scripts/publish_forecast.py

p10/p50/p90 cubren las 8 semanas posteriores a la última semana observada. Los anchos son los del backtest conformal.
"""

import os
from pathlib import Path

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(variable, "1")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import duckdb  # noqa: E402
import mlflow  # noqa: E402
import pandas as pd  # noqa: E402

from pic.forecasting.features import build_exog  # noqa: E402
from pic.forecasting.global_model import MODEL_NAME  # noqa: E402
from pic.forecasting.production import apply_widths, forecast_prices, load_params, log_error_widths, write_forecast  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INTERIM = ROOT / "data" / "interim"
MODEL_REGISTRY_NAME = "precio_canasta"


def main() -> None:
    panel = pd.read_parquet(INTERIM / "panel_nixtla.parquet")
    meta = pd.read_parquet(INTERIM / "series_meta.parquet")
    frame = pd.read_parquet(INTERIM / "model_frame.parquet")
    params = load_params(INTERIM / "best_params.json")
    last_week = panel["ds"].max()
    connection = duckdb.connect(str(ROOT / "data/warehouse/pic.duckdb"))
    try:
        future = build_exog(connection, meta, last_week)
    finally:
        connection.close()
    future = future[future["ds"] > last_week]
    if future.groupby("unique_id").size().min() < 8:
        raise SystemExit("el exógeno futuro no cubre 8 semanas")

    widths = log_error_widths(pd.read_parquet(INTERIM / "conformal_tuned_cv.parquet"))
    predicted, forecaster = forecast_prices(frame, future, params)
    predicted["cutoff"] = last_week
    predicted["h"] = (predicted["ds"] - predicted["cutoff"]).dt.days // 7
    forecast = apply_widths(predicted, widths)
    forecast = forecast[["unique_id", "ds", "cutoff", "h", "p10", "p50", "p90", "modelo"]]
    if not (forecast["p10"] < forecast["p50"]).all() or not (forecast["p50"] < forecast["p90"]).all():
        raise SystemExit("los cuantiles quedaron desordenados")
    forecast.to_parquet(INTERIM / "forecast.parquet", index=False)

    connection = duckdb.connect(str(ROOT / "data/warehouse/pic.duckdb"))
    try:
        write_forecast(connection, forecast)
        rows = connection.execute("SELECT count(*), count(DISTINCT unique_id) FROM gold.forecast").fetchone()
    finally:
        connection.close()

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
    print(f"gold.forecast: {rows[0]} filas, {rows[1]} series, corte {last_week.date()}, alias champion versión {version}")
    print(forecast.groupby("h")[["p10", "p50", "p90"]].median().round(1).to_string())


if __name__ == "__main__":
    main()
