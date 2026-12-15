from datetime import date, datetime

import duckdb
from dagster import AssetKey, build_schedule_context

from pic.orchestration.jobs import _freshness, forecast_al_dia, weekly_refresh_schedule, years_to_refresh
from pic.orchestration.resources import WarehouseResource


def test_year_in_progress_is_refreshed_alone():
    assert years_to_refresh(date(2026, 11, 30)) == ["2026"]


def test_previous_year_is_refreshed_in_the_first_two_weeks_of_january():
    assert years_to_refresh(date(2027, 1, 11)) == ["2026", "2027"]
    assert years_to_refresh(date(2027, 1, 18)) == ["2027"]


def test_freshness_passes_within_the_lag_and_warns_beyond_it():
    assert _freshness("bronze.odepa_consumidor", date(2026, 11, 23), date(2026, 11, 30)).passed
    stale = _freshness("bronze.odepa_consumidor", date(2026, 10, 1), date(2026, 11, 30))
    assert not stale.passed
    assert stale.metadata["rezago_dias"].value == 60


def test_freshness_fails_without_data():
    assert not _freshness("gold.fct_precio_semanal", None, date(2026, 11, 30)).passed


def test_weekly_job_covers_bronze_and_dbt_and_leaves_out_the_ping():
    from pic.orchestration.definitions import defs

    keys = defs.resolve_job_def("weekly_refresh").asset_layer.executable_asset_keys

    assert {AssetKey(["bronze", "odepa_consumidor"]), AssetKey(["gold", "fct_indice_canasta"]), AssetKey(["silver", "kvi"])} <= keys
    assert AssetKey("ckan_ping") not in keys
    # El fit de 1.614 series no va en el refresh de ingesta; se publica con scripts/publish_forecast.py.
    assert AssetKey(["gold", "forecast"]) not in keys


def test_schedule_requests_the_current_year_partition_every_monday():
    context = build_schedule_context(scheduled_execution_time=datetime(2026, 11, 30, 9, 0))

    requests = weekly_refresh_schedule(context)

    assert [request.partition_key for request in requests] == ["2026"]
    assert weekly_refresh_schedule.cron_schedule == "0 9 * * 1"


def test_missing_table_is_reported_as_no_data(tmp_path):
    from pic.orchestration.jobs import _max_date

    path = tmp_path / "empty.duckdb"
    duckdb.connect(str(path)).close()

    assert _max_date(WarehouseResource(path=str(path)), "SELECT max(x) FROM bronze.nada") is None


def _warehouse_with(tmp_path, panel: str, cutoff: str):
    path = tmp_path / "pic.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA gold")
    con.execute("CREATE TABLE gold.fct_precio_semanal (semana_inicio DATE)")
    con.execute("CREATE TABLE gold.forecast (cutoff TIMESTAMP)")
    con.execute("INSERT INTO gold.fct_precio_semanal VALUES (?)", [panel])
    con.execute("INSERT INTO gold.forecast VALUES (?)", [cutoff])
    con.close()
    return WarehouseResource(path=str(path))


def test_forecast_al_dia_passes_when_cutoff_matches_the_panel(tmp_path):
    warehouse = _warehouse_with(tmp_path, "2026-11-23", "2026-11-23")

    result = forecast_al_dia(warehouse)

    assert result.passed
    assert result.metadata["semanas_desfase"].value == 0


def test_forecast_al_dia_warns_when_the_panel_advanced(tmp_path):
    warehouse = _warehouse_with(tmp_path, "2026-11-30", "2026-11-23")

    result = forecast_al_dia(warehouse)

    assert not result.passed
    assert result.metadata["semanas_desfase"].value == 1


def test_forecast_al_dia_warns_without_tables(tmp_path):
    path = tmp_path / "vacio.duckdb"
    duckdb.connect(str(path)).close()

    assert not forecast_al_dia(WarehouseResource(path=str(path))).passed
