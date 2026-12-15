from dagster import Definitions

from pic.config import load_settings
from pic.orchestration.assets.alerts import alertas_coherentes, alertas_semana_table, alertas_table
from pic.orchestration.assets.api import api_snapshot, api_snapshot_bajo_limite
from pic.orchestration.assets.bronze import odepa_consumidor, odepa_mayorista
from pic.orchestration.assets.dbt import dbt_resource, pic_dbt_assets
from pic.orchestration.assets.external import indicadores, ine_isup
from pic.orchestration.assets.forecast import forecast_sin_drift, forecast_table
from pic.orchestration.assets.hello import ckan_ping
from pic.orchestration.assets.publish import publish_bq_sandbox
from pic.orchestration.assets.summary import resumen_semanal
from pic.orchestration.assets.transmission import transmision_completa, transmision_table
from pic.orchestration.jobs import (
    consumidor_fresco,
    forecast_al_dia,
    mayorista_fresco,
    panel_gold_fresco,
    weekly_refresh,
    weekly_refresh_schedule,
)
from pic.orchestration.resources import BigQueryResource, ExternalSourcesResource, OdepaCkanResource, WarehouseResource

settings = load_settings()

defs = Definitions(
    assets=[
        ckan_ping,
        odepa_consumidor,
        odepa_mayorista,
        indicadores,
        ine_isup,
        pic_dbt_assets,
        forecast_table,
        transmision_table,
        alertas_table,
        alertas_semana_table,
        api_snapshot,
        publish_bq_sandbox,
        resumen_semanal,
    ],
    asset_checks=[
        consumidor_fresco,
        mayorista_fresco,
        panel_gold_fresco,
        forecast_al_dia,
        forecast_sin_drift,
        transmision_completa,
        alertas_coherentes,
        api_snapshot_bajo_limite,
    ],
    jobs=[weekly_refresh],
    schedules=[weekly_refresh_schedule],
    resources={
        "warehouse": WarehouseResource(path=str(settings.warehouse_path)),
        "ckan": OdepaCkanResource(),
        "sources": ExternalSourcesResource(),
        "dbt": dbt_resource(),
        "bigquery": BigQueryResource(project=settings.gcp_project or "", location=settings.bq_location),
    },
)
