"""Job semanal (ingesta -> dbt build), checks de frescura y schedule.

ODEPA publica un CSV por año; el job recarga la partición del año en curso (y la del anterior en las dos primeras semanas de enero)
y luego corre `dbt build` completo. La carga inicial desde cero es un backfill de todas las particiones (`make dagster`, Backfills).
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import duckdb
from dagster import (
    AssetCheckResult,
    AssetCheckSeverity,
    AssetKey,
    AssetSelection,
    RunRequest,
    ScheduleEvaluationContext,
    asset_check,
    define_asset_job,
    schedule,
)

from pic.orchestration.resources import WarehouseResource

CHILE = ZoneInfo("America/Santiago")
# ODEPA publica con rezago; más allá de este margen la fuente se considera atrasada.
MAX_LAG_DAYS = {"bronze.odepa_consumidor": 21, "bronze.odepa_mayorista": 14, "gold.fct_precio_semanal": 21}

weekly_refresh = define_asset_job(
    "weekly_refresh",
    selection=AssetSelection.all() - AssetSelection.assets(AssetKey("ckan_ping")),
    description=(
        "Recarga bronze (ODEPA, mindicador, INE), reconstruye silver/gold con dbt build, entrena el champion "
        "(gold.forecast), recalcula transmisión y alertas, exporta el snapshot de la API y publica gold en "
        "BigQuery si GCP_PROJECT está configurado."
    ),
)


def _max_date(warehouse: WarehouseResource, query: str) -> date | None:
    con = warehouse.connect()
    try:
        value = con.execute(query).fetchone()[0]
    except duckdb.CatalogException:
        return None
    finally:
        con.close()
    if value is None:
        return None
    return value.date() if isinstance(value, datetime) else date.fromisoformat(str(value))


def _freshness(table: str, latest: date | None, today: date) -> AssetCheckResult:
    limit = MAX_LAG_DAYS[table]
    if latest is None:
        return AssetCheckResult(passed=False, severity=AssetCheckSeverity.ERROR, metadata={"table": table, "motivo": "sin datos"})
    lag = (today - latest).days
    return AssetCheckResult(
        passed=lag <= limit,
        severity=AssetCheckSeverity.WARN,
        metadata={"table": table, "ultima_fecha": str(latest), "rezago_dias": lag, "maximo_dias": limit},
    )


@asset_check(asset=AssetKey(["bronze", "odepa_consumidor"]), description="El último dato al consumidor no supera 21 días de rezago.")
def consumidor_fresco(warehouse: WarehouseResource) -> AssetCheckResult:
    latest = _max_date(warehouse, 'SELECT max("Fecha inicio") FROM bronze.odepa_consumidor')
    return _freshness("bronze.odepa_consumidor", latest, date.today())


@asset_check(asset=AssetKey(["bronze", "odepa_mayorista"]), description="El último dato mayorista no supera 14 días de rezago.")
def mayorista_fresco(warehouse: WarehouseResource) -> AssetCheckResult:
    latest = _max_date(warehouse, "SELECT max(Fecha) FROM bronze.odepa_mayorista")
    return _freshness("bronze.odepa_mayorista", latest, date.today())


@asset_check(asset=AssetKey(["gold", "fct_precio_semanal"]), description="La última semana del panel gold no supera 21 días de rezago.")
def panel_gold_fresco(warehouse: WarehouseResource) -> AssetCheckResult:
    latest = _max_date(warehouse, "SELECT max(semana_inicio) FROM gold.fct_precio_semanal")
    return _freshness("gold.fct_precio_semanal", latest, date.today())

@asset_check(
    asset=AssetKey(["gold", "fct_precio_semanal"]),
    description="El corte de gold.forecast coincide con la última semana del panel; avisa si el pronóstico quedó atrás del precio.",
)
def forecast_al_dia(warehouse: WarehouseResource) -> AssetCheckResult:
    panel = _max_date(warehouse, "SELECT max(semana_inicio) FROM gold.fct_precio_semanal")
    cutoff = _max_date(warehouse, "SELECT max(cutoff) FROM gold.forecast")
    if panel is None or cutoff is None:
        return AssetCheckResult(
            passed=False,
            severity=AssetCheckSeverity.WARN,
            metadata={"motivo": "sin datos", "panel": str(panel), "forecast": str(cutoff)},
        )
    desfase = (panel - cutoff).days // 7
    return AssetCheckResult(
        passed=desfase <= 0,
        severity=AssetCheckSeverity.WARN,
        metadata={"panel": str(panel), "forecast": str(cutoff), "semanas_desfase": desfase},
    )


def years_to_refresh(today: date) -> list[str]:
    """Año en curso; en las dos primeras semanas de enero también el anterior, porque ODEPA cierra el CSV anual con rezago."""
    years = [today.year]
    if today.month == 1 and today.day <= 14:
        years.insert(0, today.year - 1)
    return [str(year) for year in years]


@schedule(job=weekly_refresh, cron_schedule="0 9 * * 1", execution_timezone="America/Santiago")
def weekly_refresh_schedule(context: ScheduleEvaluationContext) -> list[RunRequest]:
    scheduled = context.scheduled_execution_time
    today = scheduled.astimezone(CHILE).date() if scheduled else datetime.now(CHILE).date()
    week = today.isocalendar().week
    return [RunRequest(run_key=f"{year}-w{week}", partition_key=year) for year in years_to_refresh(today)]
