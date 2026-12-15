import duckdb

from pic.publish.snapshot import (
    MAX_SNAPSHOT_BYTES,
    build_snapshot_frames,
    snapshot_size,
    write_snapshot,
)


def _warehouse():
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA gold")
    con.execute(
        """
        CREATE TABLE gold.fct_precio_semanal (
            serie_id VARCHAR, es_elegible BOOLEAN, region_id INTEGER, region VARCHAR,
            tipo_punto VARCHAR, grupo VARCHAR, producto_base VARCHAR, producto VARCHAR,
            variedad VARCHAR, calidad VARCHAR, unidad VARCHAR, unidad_base VARCHAR
        )
        """
    )
    con.execute(
        """
        INSERT INTO gold.fct_precio_semanal VALUES
        ('s1', true, 13, 'Región Metropolitana de Santiago', 'Supermercado', 'Frutas', 'Tomate',
         'Tomate|Larga vida|Primera', 'Larga vida', 'Primera', '$/kilo', 'kg')
        """
    )
    con.execute(
        """
        CREATE TABLE gold.forecast (
            unique_id VARCHAR, ds TIMESTAMP, cutoff TIMESTAMP, h BIGINT,
            p10 DOUBLE, p50 DOUBLE, p90 DOUBLE, modelo VARCHAR
        )
        """
    )
    con.execute(
        """
        INSERT INTO gold.forecast VALUES
        ('s1', TIMESTAMP '2026-11-30', TIMESTAMP '2026-11-23', 1, 900, 1000, 1100, 'LGBM'),
        ('s1', TIMESTAMP '2026-12-07', TIMESTAMP '2026-11-23', 2, 910, 1010, 1110, 'LGBM')
        """
    )
    con.execute(
        """
        CREATE TABLE gold.alertas_semana (
            semana_inicio TIMESTAMP, tipo_alerta VARCHAR, entidad_id VARCHAR, region_id INTEGER,
            region VARCHAR, producto VARCHAR, producto_detalle VARCHAR, unidad VARCHAR,
            desvio DOUBLE, direccion VARCHAR, codigo_producto_ipc VARCHAR, peso_ipc DOUBLE,
            es_kvi BOOLEAN, severidad DOUBLE, ranking BIGINT
        )
        """
    )
    con.execute(
        """
        INSERT INTO gold.alertas_semana VALUES
        (TIMESTAMP '2026-11-23', 'brecha_canal', 's1', 13, 'Región Metropolitana de Santiago',
         'Tomate', 'Tomate|Larga vida|Primera', '$/kilo', 1.2, 'supermercado_caro', '1.1.7.1.1',
         1.5, true, 2.0, 1)
        """
    )
    con.execute(
        """
        CREATE TABLE gold.fct_indice_canasta (
            semana_inicio DATE, ambito VARCHAR, codigo_producto_ipc VARCHAR, glosa_producto VARCHAR,
            n_series BIGINT, precio_relativo DOUBLE, peso_ipc DOUBLE, peso DOUBLE,
            contribucion DOUBLE, indice DOUBLE, n_productos BIGINT, cobertura_peso_alimentos DOUBLE
        )
        """
    )
    con.execute(
        """
        INSERT INTO gold.fct_indice_canasta VALUES
        (DATE '2026-11-23', 'nacional', '1.1.7.1.1', 'TOMATE', 5, 1.1, 0.3, 0.2, 22.0, 110.0, 31, 0.56),
        (DATE '2026-11-23', 'rm', '1.1.7.1.1', 'TOMATE', 3, 1.2, 0.3, 0.2, 24.0, 112.0, 30, 0.55)
        """
    )
    con.execute("CREATE SCHEMA silver")
    con.execute(
        """
        CREATE TABLE silver.kvi (
            ranking INTEGER, codigo_producto_ipc VARCHAR, glosa_producto VARCHAR,
            ponderacion_pct_alimentos DOUBLE, frecuencia_compra VARCHAR, n_series_panel INTEGER,
            es_kvi BOOLEAN
        )
        """
    )
    con.execute(
        """
        INSERT INTO silver.kvi VALUES
        (1, '1.1.7.1.1', 'TOMATE', 3.0, 'alta', 5, true),
        (2, '1.1.7.1.2', 'LECHUGA', 1.0, 'media', 2, true)
        """
    )
    con.execute(
        """
        CREATE TABLE gold.fct_brecha_canal (
            semana_inicio DATE, region_id INTEGER, region VARCHAR, grupo VARCHAR, producto VARCHAR,
            unidad VARCHAR, precio_supermercado DOUBLE, precio_feria DOUBLE, ratio_sup_feria DOUBLE,
            n_semanas_previas BIGINT, ratio_p50_104s DOUBLE, ratio_p90_104s DOUBLE,
            brecha_sobre_p90 BOOLEAN
        )
        """
    )
    con.execute(
        """
        INSERT INTO gold.fct_brecha_canal VALUES
        (DATE '2026-11-23', 13, 'Región Metropolitana de Santiago', 'Frutas', 'Tomate|Primera', '$/kilo',
         2000, 1000, 2.0, 60, 1.5, 1.8, true),
        (DATE '2026-11-23', 5, 'Región de Valparaíso', 'Frutas', 'Manzana|Primera', '$/kilo',
         1500, 1000, 1.5, 60, 1.3, 1.6, false)
        """
    )
    return con


def test_snapshot_joins_forecast_with_series_metadata():
    frames = build_snapshot_frames(_warehouse())

    forecast = frames["forecast"]
    assert len(forecast) == 2
    assert forecast["producto_base"].iloc[0] == "Tomate"
    assert forecast["region"].iloc[0] == "Región Metropolitana de Santiago"
    assert forecast["tipo_punto"].iloc[0] == "Supermercado"
    assert forecast["variedad"].iloc[0] == "Larga vida"


def test_snapshot_exports_six_parquet_files(tmp_path):
    sizes = write_snapshot(_warehouse(), tmp_path)

    assert set(sizes) == {"forecast", "alertas_semana", "canasta", "kvi", "brecha_semanal", "brecha_ultima"}
    assert all((tmp_path / f"{name}.parquet").exists() for name in sizes)
    assert snapshot_size(tmp_path) == sum(sizes.values())


def test_snapshot_size_is_zero_for_a_missing_directory(tmp_path):
    assert snapshot_size(tmp_path / "no_existe") == 0


def test_snapshot_stays_under_the_size_limit(tmp_path):
    sizes = write_snapshot(_warehouse(), tmp_path)

    assert sum(sizes.values()) < MAX_SNAPSHOT_BYTES
