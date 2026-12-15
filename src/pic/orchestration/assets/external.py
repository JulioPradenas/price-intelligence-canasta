from pathlib import Path

import duckdb
from dagster import AssetExecutionContext, MaterializeResult, asset

from pic.ingest.bronze import INDICADORES_TABLE, INE_ISUP_REGIONES_TABLE, INE_ISUP_TABLE, load_year, replace_table
from pic.ingest.ine import download_tabulado, parse_tabulado
from pic.ingest.mindicador import INDICATORS, MindicadorError, write_year_csv
from pic.orchestration.assets.bronze import _SINGLE_RUN, odepa_years
from pic.orchestration.resources import ExternalSourcesResource, WarehouseResource


@asset(
    group_name="bronze",
    key_prefix=["bronze"],
    partitions_def=odepa_years,
    backfill_policy=_SINGLE_RUN,
    description="Dólar observado, UF e IPC (variación mensual %) desde mindicador.cl, cargados como texto a bronze.indicadores.",
)
def indicadores(context: AssetExecutionContext, sources: ExternalSourcesResource, warehouse: WarehouseResource) -> MaterializeResult:
    rows_by_year: dict[str, int] = {}
    last_date: dict[str, str] = {}
    status = "ok"
    motivo = "ninguno"
    con = warehouse.connect()
    try:
        for partition in context.partition_keys:
            try:
                csv_path = write_year_csv(int(partition), Path(sources.raw_dir) / "mindicador", base_url=sources.mindicador_base_url)
            except MindicadorError as error:
                # mindicador.cl es una fuente gratuita e intermitente. Si ya hay datos del año, seguimos con ellos
                # y lo dejamos visible en el log y en la metadata en lugar de tumbar todo el job semanal.
                try:
                    existing = con.execute(
                        f"SELECT count(*) FROM {INDICADORES_TABLE} WHERE _source_year = ?", [int(partition)]
                    ).fetchone()[0]
                except duckdb.CatalogException:
                    existing = 0
                if not existing:
                    raise
                status = "sin_actualizar"
                motivo = str(error)
                context.log.warning(f"mindicador no disponible para {partition}: {error}; se reutilizan {existing} filas existentes")
            else:
                rows_by_year[partition] = load_year(con, csv_path, int(partition), table=INDICADORES_TABLE)
        for code, date in con.execute(f"SELECT codigo, max(fecha) FROM {INDICADORES_TABLE} GROUP BY 1").fetchall():
            last_date[code] = date
    finally:
        con.close()
    missing = [code for code in INDICATORS if code not in last_date]
    if missing:
        context.log.warning(f"Sin datos para {missing} en las particiones cargadas")
    return MaterializeResult(
        metadata={
            "table": INDICADORES_TABLE,
            "rows_by_year": rows_by_year,
            "last_date_by_indicator": last_date,
            "status": status,
            "motivo": motivo,
        }
    )


@asset(
    group_name="bronze",
    key_prefix=["bronze"],
    description="Índice de Ventas de Supermercados (ISUP) del INE: serie mensual de una región y foto del último mes por región.",
)
def ine_isup(context: AssetExecutionContext, sources: ExternalSourcesResource, warehouse: WarehouseResource) -> MaterializeResult:
    path, url = download_tabulado(Path(sources.raw_dir) / "ine_isup_tabulado.xlsx", page_url=sources.ine_isup_page)
    series, regions = parse_tabulado(path)
    con = warehouse.connect()
    try:
        n_series = replace_table(con, series, INE_ISUP_TABLE)
        n_regions = replace_table(con, regions, INE_ISUP_REGIONES_TABLE)
    finally:
        con.close()
    last = series.sort_values(["anio", "mes"]).iloc[-1]
    context.log.info(f"ISUP {url}")
    return MaterializeResult(
        metadata={
            "source_url": url,
            "series_rows": n_series,
            "regions_rows": n_regions,
            "region": str(last["region"]),
            "last_period": f"{int(last['anio'])}-{int(last['mes']):02d}",
        }
    )
