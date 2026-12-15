"""Asset de publicación de gold en el sandbox de BigQuery."""

from dagster import AssetExecutionContext, AssetKey, asset

from pic.orchestration.resources import BigQueryResource, WarehouseResource
from pic.publish.bq_sandbox import PUBLISH_TABLES, publish_tables


@asset(
    key=AssetKey(["publish", "bq_sandbox"]),
    group_name="publish",
    deps=[AssetKey(["gold", table]) for table in PUBLISH_TABLES] + [AssetKey(["api", "snapshot"])],
    description=(
        "Sube forecast, alertas, alertas_semana, índice, brecha y transmisión al dataset gold del sandbox "
        "de BigQuery con load jobs WRITE_TRUNCATE y expiración de 55 días. Sin GCP_PROJECT se omite."
    ),
)
def publish_bq_sandbox(
    context: AssetExecutionContext,
    warehouse: WarehouseResource,
    bigquery: BigQueryResource,
) -> None:
    if not bigquery.project:
        context.add_output_metadata({"status": "omitido", "motivo": "GCP_PROJECT no configurado"})
        return
    client = bigquery.make_client()
    connection = warehouse.connect()
    try:
        published = publish_tables(connection, client, bigquery.dataset_id())
    finally:
        connection.close()
    context.add_output_metadata(
        {
            "status": "publicado",
            "tablas": len(published),
            "bytes": sum(item.bytes for item in published),
            "filas": sum(item.rows for item in published),
            **{f"bytes_{item.name}": item.bytes for item in published},
        }
    )
