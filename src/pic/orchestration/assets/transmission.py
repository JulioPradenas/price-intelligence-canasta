"""Asset de Dagster para `gold.transmision` (ECM asimétrico + NARDL de los 25 pares)."""

import duckdb
from dagster import AssetCheckResult, AssetCheckSeverity, AssetExecutionContext, AssetKey, asset, asset_check

from pic.orchestration.resources import WarehouseResource
from pic.transmission.nardl import write_transmision
from pic.transmission.production import build_transmision


@asset(
    key=AssetKey(["gold", "transmision"]),
    group_name="gold",
    deps=[
        AssetKey(["gold", "fct_precio_semanal"]),
        AssetKey(["silver", "int_mayorista_semanal"]),
        AssetKey(["silver", "cruce_productos"]),
    ],
    description="ECM asimétrico y NARDL por par producto×unidad×canal en la Región Metropolitana.",
)
def transmision_table(context: AssetExecutionContext, warehouse: WarehouseResource) -> None:
    connection = warehouse.connect()
    try:
        table = build_transmision(connection)
        write_transmision(connection, table)
    finally:
        connection.close()
    context.add_output_metadata(
        {
            "filas": len(table),
            "pares": int(table["unique_id"].nunique()),
            "corrigen_ambos_tramos": int(table["corrige_ambos_tramos"].sum()),
            "asimetricos_nivel": int(table["asimetrico_con_umbral"].sum()),
        }
    )


@asset_check(
    asset=AssetKey(["gold", "transmision"]),
    description="gold.transmision tiene al menos 10 pares y cada uno con su beta de largo plazo.",
)
def transmision_completa(warehouse: WarehouseResource) -> AssetCheckResult:
    connection = warehouse.connect()
    try:
        filas, pares, con_beta = connection.execute(
            "SELECT count(*), count(DISTINCT unique_id), count(beta_largo_plazo) FROM gold.transmision"
        ).fetchone()
    except duckdb.CatalogException:
        return AssetCheckResult(passed=False, severity=AssetCheckSeverity.ERROR, metadata={"motivo": "gold.transmision no existe"})
    finally:
        connection.close()
    return AssetCheckResult(
        passed=bool(pares >= 10 and con_beta == pares),
        severity=AssetCheckSeverity.WARN,
        metadata={"filas": filas, "pares": pares, "pares_con_beta": con_beta},
    )
