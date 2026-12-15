"""Assets de Dagster para el snapshot que sirve la API."""

from dagster import AssetCheckResult, AssetCheckSeverity, AssetExecutionContext, AssetKey, asset, asset_check

from pic.orchestration.resources import WarehouseResource
from pic.publish.snapshot import DEFAULT_SNAPSHOT_DIR, MAX_SNAPSHOT_BYTES, snapshot_size, write_snapshot


@asset(
    key=AssetKey(["api", "snapshot"]),
    group_name="api",
    deps=[
        AssetKey(["gold", "forecast"]),
        AssetKey(["gold", "alertas_semana"]),
        AssetKey(["gold", "fct_indice_canasta"]),
    ],
    description="Exporta gold.forecast + metadata, gold.alertas_semana y gold.fct_indice_canasta a api_snapshot/*.parquet.",
)
def api_snapshot(context: AssetExecutionContext, warehouse: WarehouseResource) -> None:
    connection = warehouse.connect()
    try:
        sizes = write_snapshot(connection)
    finally:
        connection.close()
    total = sum(sizes.values())
    if total >= MAX_SNAPSHOT_BYTES:
        raise ValueError(f"el snapshot pesa {total} bytes, sobre el límite de {MAX_SNAPSHOT_BYTES}")
    context.add_output_metadata({"bytes": total, "archivos": len(sizes), **{f"bytes_{name}": size for name, size in sizes.items()}})


@asset_check(
    asset=AssetKey(["api", "snapshot"]),
    description="El snapshot api_snapshot/ existe, tiene los seis parquet y pesa menos de 50 MB.",
)
def api_snapshot_bajo_limite() -> AssetCheckResult:
    directory = DEFAULT_SNAPSHOT_DIR
    archivos = {path.stem: path.stat().st_size for path in directory.glob("*.parquet")} if directory.exists() else {}
    total = snapshot_size(directory)
    faltan = {"forecast", "alertas_semana", "canasta", "kvi", "brecha_semanal", "brecha_ultima"} - set(archivos)
    return AssetCheckResult(
        passed=not faltan and total < MAX_SNAPSHOT_BYTES,
        severity=AssetCheckSeverity.WARN,
        metadata={"bytes": total, "max_bytes": MAX_SNAPSHOT_BYTES, "faltan": ", ".join(sorted(faltan)) or "ninguno"},
    )
