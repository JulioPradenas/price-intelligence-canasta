"""Assets de Dagster para `gold.alertas` (tres tipos) y `gold.alertas_semana` (top-20 por semana)."""

import duckdb
from dagster import AssetCheckResult, AssetCheckSeverity, AssetExecutionContext, AssetKey, asset, asset_check

from pic.alerts.production import build_alertas, build_alertas_semana, write_table
from pic.orchestration.resources import WarehouseResource

ALERTAS_DEPS = [
    AssetKey(["gold", "fct_precio_semanal"]),
    AssetKey(["gold", "fct_brecha_canal"]),
    AssetKey(["silver", "int_mayorista_semanal"]),
    AssetKey(["silver", "cruce_productos"]),
    AssetKey(["silver", "mapa_odepa_ipc"]),
    AssetKey(["silver", "ponderadores_ipc"]),
    AssetKey(["silver", "kvi"]),
]


@asset(
    key=AssetKey(["gold", "alertas"]),
    group_name="gold",
    deps=ALERTAS_DEPS,
    description="Alertas semanales de tres tipos: anomalía de precio (conformal + FDR), brecha de canal y desvío del ECM.",
)
def alertas_table(context: AssetExecutionContext, warehouse: WarehouseResource) -> None:
    connection = warehouse.connect()
    try:
        alertas = build_alertas(connection)
        write_table(connection, "alertas", alertas)
    finally:
        connection.close()
    context.add_output_metadata(
        {
            "filas": len(alertas),
            "semanas": int(alertas["semana_inicio"].nunique()),
            "por_tipo": alertas["tipo_alerta"].value_counts().to_dict(),
        }
    )


@asset(
    key=AssetKey(["gold", "alertas_semana"]),
    group_name="gold",
    deps=[AssetKey(["gold", "alertas"])],
    description="Top-20 de alertas por severidad en cada semana.",
)
def alertas_semana_table(context: AssetExecutionContext, warehouse: WarehouseResource) -> None:
    connection = warehouse.connect()
    try:
        alertas = connection.execute("SELECT * FROM gold.alertas").df()
        top = build_alertas_semana(alertas)
        write_table(connection, "alertas_semana", top)
    finally:
        connection.close()
    context.add_output_metadata(
        {
            "filas": len(top),
            "semanas": int(top["semana_inicio"].nunique()),
            "max_por_semana": int(top.groupby("semana_inicio").size().max()),
        }
    )


@asset_check(
    asset=AssetKey(["gold", "alertas_semana"]),
    description="gold.alertas tiene los tres tipos y gold.alertas_semana nunca supera 20 filas por semana.",
)
def alertas_coherentes(warehouse: WarehouseResource) -> AssetCheckResult:
    connection = warehouse.connect()
    try:
        tipos = connection.execute("SELECT count(DISTINCT tipo_alerta) FROM gold.alertas").fetchone()[0]
        maximo = connection.execute(
            "SELECT COALESCE(max(n), 0) FROM (SELECT count(*) AS n FROM gold.alertas_semana GROUP BY semana_inicio)"
        ).fetchone()[0]
        semanas = connection.execute("SELECT count(DISTINCT semana_inicio) FROM gold.alertas_semana").fetchone()[0]
    except duckdb.CatalogException:
        return AssetCheckResult(passed=False, severity=AssetCheckSeverity.ERROR, metadata={"motivo": "faltan tablas de alertas"})
    finally:
        connection.close()
    return AssetCheckResult(
        passed=bool(tipos == 3 and maximo <= 20 and semanas > 0),
        severity=AssetCheckSeverity.WARN,
        metadata={"tipos": tipos, "max_por_semana": maximo, "semanas": semanas},
    )
