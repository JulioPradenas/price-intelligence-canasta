"""Publicación de gold.forecast (entrenando el champion) y chequeo de drift."""

from pathlib import Path

import pandas as pd
from dagster import AssetCheckResult, AssetCheckSeverity, AssetExecutionContext, AssetKey, asset, asset_check

from pic.forecasting.drift import report_from_frames
from pic.forecasting.publish import publish_champion
from pic.orchestration.resources import WarehouseResource

ROOT = Path(__file__).resolve().parents[4]
INTERIM = ROOT / "data" / "interim"
REFERENCE_FILES = ("model_frame.parquet", "global_tuned_cv.parquet", "panel_nixtla.parquet")


@asset(
    key=AssetKey(["gold", "forecast"]),
    group_name="gold",
    deps=[
        AssetKey(["gold", "fct_precio_semanal"]),
        AssetKey(["silver", "dim_calendario"]),
        AssetKey(["silver", "int_mayorista_semanal"]),
        AssetKey(["bronze", "indicadores"]),
    ],
    description="Entrena el champion (LightGBM global) y publica p10/p50/p90 a 8 semanas en gold.forecast.",
)
def forecast_table(context: AssetExecutionContext, warehouse: WarehouseResource) -> None:
    connection = warehouse.connect()
    try:
        forecast = publish_champion(connection, INTERIM)
    finally:
        connection.close()
    context.add_output_metadata(
        {
            "filas": len(forecast),
            "series": int(forecast["unique_id"].nunique()),
            "corte": str(forecast["cutoff"].iloc[0].date()),
        }
    )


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
