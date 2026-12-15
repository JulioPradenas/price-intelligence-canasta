"""Publicación de gold.forecast y chequeo de drift.

El fit del champion y el alias de MLflow los hace `scripts/publish_forecast.py`. Este asset solo
carga el parquet al warehouse. Queda fuera de `weekly_refresh`: entrenar 1.614 series no va en el
job de ingesta (la Fase 11 lo engancha al schedule).
"""

from pathlib import Path

import pandas as pd
from dagster import AssetCheckResult, AssetCheckSeverity, AssetExecutionContext, AssetKey, asset, asset_check

from pic.forecasting.drift import report_from_frames
from pic.forecasting.production import write_forecast
from pic.orchestration.resources import WarehouseResource

ROOT = Path(__file__).resolve().parents[4]
INTERIM = ROOT / "data" / "interim"
REFERENCE_FILES = ("model_frame.parquet", "global_tuned_cv.parquet", "panel_nixtla.parquet")


@asset(
    key=AssetKey(["gold", "forecast"]),
    group_name="gold",
    description="Pronóstico del champion (p10, p50, p90) a 8 semanas, cargado desde data/interim/forecast.parquet.",
)
def forecast_table(context: AssetExecutionContext, warehouse: WarehouseResource) -> None:
    path = INTERIM / "forecast.parquet"
    if not path.exists():
        raise FileNotFoundError("Falta data/interim/forecast.parquet. Correr scripts/publish_forecast.py")
    frame = pd.read_parquet(path)
    connection = warehouse.connect()
    try:
        write_forecast(connection, frame)
    finally:
        connection.close()
    context.add_output_metadata({"filas": len(frame), "series": int(frame["unique_id"].nunique()), "corte": str(frame["cutoff"].iloc[0])})


def drift_check(interim: Path) -> AssetCheckResult:
    missing = [name for name in REFERENCE_FILES if not (interim / name).exists()]
    if missing:
        return AssetCheckResult(passed=False, severity=AssetCheckSeverity.WARN, metadata={"motivo": "faltan " + ", ".join(missing)})
    report = report_from_frames(
        pd.read_parquet(interim / "model_frame.parquet"),
        pd.read_parquet(interim / "global_tuned_cv.parquet"),
        pd.read_parquet(interim / "panel_nixtla.parquet"),
    )
    return AssetCheckResult(
        passed=not report.failed,
        metadata={
            "psi": ", ".join(f"{name}={value:.3f}" for name, value in report.psi.items()) or "sin features",
            "mase_rodante": report.rolling_mase,
            "mase_backtest": report.reference_mase,
            "motivos": "; ".join(report.reasons) or "ninguno",
        },
    )


@asset_check(
    asset=AssetKey(["gold", "forecast"]),
    description="PSI de las features recientes y MASE del último origen contra el backtest. Falla si hay drift.",
)
def forecast_sin_drift() -> AssetCheckResult:
    return drift_check(INTERIM)
