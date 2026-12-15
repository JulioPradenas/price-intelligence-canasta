from datetime import date, datetime

import duckdb
from dagster import AssetCheckKey, AssetKey, build_schedule_context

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


def test_weekly_job_covers_the_whole_gold_chain_and_leaves_out_the_ping():
    from pic.orchestration.definitions import defs

    keys = defs.resolve_job_def("weekly_refresh").asset_layer.executable_asset_keys

    assert {AssetKey(["bronze", "odepa_consumidor"]), AssetKey(["gold", "fct_indice_canasta"]), AssetKey(["silver", "kvi"])} <= keys
    assert AssetKey("ckan_ping") not in keys
    # El circuito de producción completo: forecast, transmisión y alertas van en el mismo job.
    assert {
        AssetKey(["gold", "forecast"]),
        AssetKey(["gold", "transmision"]),
        AssetKey(["gold", "alertas"]),
        AssetKey(["gold", "alertas_semana"]),
        AssetKey(["api", "snapshot"]),
        AssetKey(["api", "resumen"]),
        AssetKey(["publish", "bq_sandbox"]),
    } <= keys


def test_transmision_and_alerts_depend_on_dbt_tables():
    from pic.orchestration.definitions import defs

    graph = defs.resolve_asset_graph()
    transmision = graph.get(AssetKey(["gold", "transmision"]))
    alerts = graph.get(AssetKey(["gold", "alertas"]))

    assert AssetKey(["gold", "fct_precio_semanal"]) in transmision.parent_keys
    assert AssetKey(["gold", "fct_brecha_canal"]) in alerts.parent_keys
    assert AssetKey(["silver", "kvi"]) in alerts.parent_keys
    assert AssetKey(["gold", "alertas"]) in graph.get(AssetKey(["gold", "alertas_semana"])).parent_keys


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


def _warehouse_checks(tmp_path):
    import duckdb as _duckdb

    path = tmp_path / "pic.duckdb"
    con = _duckdb.connect(str(path))
    con.execute("CREATE SCHEMA gold")
    con.execute("CREATE TABLE gold.transmision (unique_id VARCHAR, beta_largo_plazo DOUBLE)")
    con.execute("INSERT INTO gold.transmision SELECT 'par' || i, 0.5 FROM range(12) t(i)")
    con.execute("CREATE TABLE gold.alertas (tipo_alerta VARCHAR)")
    con.execute("INSERT INTO gold.alertas VALUES ('anomalia_precio'), ('brecha_canal'), ('desvio_ecm')")
    con.execute("CREATE TABLE gold.alertas_semana (semana_inicio DATE, ranking INTEGER)")
    con.execute("INSERT INTO gold.alertas_semana SELECT DATE '2026-01-05' + i * INTERVAL 7 DAY, j FROM range(3) t(i), range(5) u(j)")
    con.close()
    return WarehouseResource(path=str(path))


def test_transmision_completa_passes_with_ten_pairs_or_more(tmp_path):
    from pic.orchestration.assets.transmission import transmision_completa

    result = transmision_completa(_warehouse_checks(tmp_path))

    assert result.passed
    assert result.metadata["pares"].value == 12


def test_transmision_completa_fails_when_a_pair_lacks_beta(tmp_path):
    from pic.orchestration.assets.transmission import transmision_completa

    warehouse = _warehouse_checks(tmp_path)
    import duckdb as _duckdb

    con = _duckdb.connect(str(warehouse.path))
    con.execute("UPDATE gold.transmision SET beta_largo_plazo = NULL WHERE unique_id = 'par0'")
    con.close()

    assert not transmision_completa(warehouse).passed


def test_alertas_coherentes_passes_with_three_types_and_top_twenty(tmp_path):
    from pic.orchestration.assets.alerts import alertas_coherentes

    result = alertas_coherentes(_warehouse_checks(tmp_path))

    assert result.passed
    assert result.metadata["tipos"].value == 3
    assert result.metadata["max_por_semana"].value == 5


def test_alertas_coherentes_fails_when_top_exceeds_twenty(tmp_path):
    from pic.orchestration.assets.alerts import alertas_coherentes

    warehouse = _warehouse_checks(tmp_path)
    import duckdb as _duckdb

    con = _duckdb.connect(str(warehouse.path))
    con.execute("DELETE FROM gold.alertas_semana")
    con.execute("INSERT INTO gold.alertas_semana SELECT DATE '2026-01-05', i FROM range(21) t(i)")
    con.close()

    assert not alertas_coherentes(warehouse).passed


def test_api_snapshot_check_fails_without_files(tmp_path, monkeypatch):
    from pic.orchestration.assets import api as api_assets

    monkeypatch.setattr(api_assets, "DEFAULT_SNAPSHOT_DIR", tmp_path)
    result = api_assets.api_snapshot_bajo_limite.node_def.compute_fn.decorated_fn()

    assert not result.passed
    assert "faltan" in result.metadata


def test_api_snapshot_check_passes_with_the_six_files(tmp_path, monkeypatch):
    from pic.orchestration.assets import api as api_assets

    for name in ("forecast", "alertas_semana", "canasta", "kvi", "brecha_semanal", "brecha_ultima"):
        (tmp_path / f"{name}.parquet").write_bytes(b"x" * 10)
    monkeypatch.setattr(api_assets, "DEFAULT_SNAPSHOT_DIR", tmp_path)
    result = api_assets.api_snapshot_bajo_limite.node_def.compute_fn.decorated_fn()

    assert result.passed


def test_publish_depends_on_gold_tables_and_the_snapshot():
    from pic.orchestration.definitions import defs

    graph = defs.resolve_asset_graph()
    publish = graph.get(AssetKey(["publish", "bq_sandbox"]))

    assert AssetKey(["gold", "forecast"]) in publish.parent_keys
    assert AssetKey(["gold", "fct_brecha_canal"]) in publish.parent_keys
    assert AssetKey(["api", "snapshot"]) in publish.parent_keys


def test_forecast_al_dia_is_checked_after_the_forecast_asset():
    from pic.orchestration.jobs import forecast_al_dia

    assert AssetCheckKey(asset_key=AssetKey(["gold", "forecast"]), name="forecast_al_dia") in forecast_al_dia.asset_and_check_keys


def test_resumen_depends_on_the_api_snapshot():
    from pic.orchestration.definitions import defs

    graph = defs.resolve_asset_graph()
    resumen = graph.get(AssetKey(["api", "resumen"]))

    assert AssetKey(["api", "snapshot"]) in resumen.parent_keys
