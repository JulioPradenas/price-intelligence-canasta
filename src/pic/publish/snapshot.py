"""Construye `api_snapshot/*.parquet`: las tablas de gold que sirve la API sin consultar el warehouse.

Seis archivos, chicos: pronóstico con metadata de serie, top-20 de alertas por semana, índice de canasta,
catálogo KVI, brecha de canal agregada por semana/región y brecha de la última semana. La API no carga
modelos ni DuckDB; solo lee estos parquet.
"""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SNAPSHOT_DIR = ROOT / "api_snapshot"
MAX_SNAPSHOT_BYTES = 50 * 1024 * 1024  # el plan exige < 50 MB

FORECAST_QUERY = """
    WITH meta AS (
        SELECT DISTINCT
            serie_id AS unique_id,
            region_id,
            region,
            tipo_punto,
            grupo,
            producto_base,
            producto,
            variedad,
            calidad,
            unidad,
            unidad_base
        FROM gold.fct_precio_semanal
        WHERE es_elegible
    )
    SELECT
        f.unique_id,
        CAST(f.ds AS DATE) AS ds,
        CAST(f.cutoff AS DATE) AS cutoff,
        f.h,
        f.p10,
        f.p50,
        f.p90,
        f.modelo,
        m.region_id,
        m.region,
        m.tipo_punto,
        m.grupo,
        m.producto_base,
        m.producto AS producto_detalle,
        m.variedad,
        m.calidad,
        m.unidad,
        m.unidad_base
    FROM gold.forecast AS f
    LEFT JOIN meta AS m ON m.unique_id = f.unique_id
"""

ALERTAS_QUERY = """
    SELECT
        CAST(semana_inicio AS DATE) AS semana_inicio,
        tipo_alerta,
        entidad_id,
        region_id,
        region,
        producto,
        producto_detalle,
        unidad,
        desvio,
        direccion,
        codigo_producto_ipc,
        peso_ipc,
        es_kvi,
        severidad,
        ranking
    FROM gold.alertas_semana
"""

CANASTA_QUERY = """
    SELECT
        CAST(semana_inicio AS DATE) AS semana_inicio,
        ambito,
        codigo_producto_ipc,
        glosa_producto,
        n_series,
        precio_relativo,
        peso_ipc,
        peso,
        contribucion,
        indice,
        n_productos,
        cobertura_peso_alimentos
    FROM gold.fct_indice_canasta
"""

KVI_QUERY = """
    SELECT
        ranking,
        codigo_producto_ipc,
        glosa_producto,
        ponderacion_pct_alimentos,
        frecuencia_compra,
        n_series_panel
    FROM silver.kvi
    WHERE es_kvi
    ORDER BY ranking
"""

BRECHA_SEMANAL_QUERY = """
    SELECT
        CAST(semana_inicio AS DATE) AS semana_inicio,
        region,
        count(DISTINCT producto) AS n_productos,
        count(*) AS n_registros,
        median(ratio_sup_feria) AS ratio_mediana,
        median(ratio_p90_104s) AS p90_mediana,
        sum(CASE WHEN brecha_sobre_p90 THEN 1 ELSE 0 END) AS n_sobre_p90,
        avg(CASE WHEN brecha_sobre_p90 THEN 1.0 ELSE 0.0 END) AS share_sobre_p90
    FROM gold.fct_brecha_canal
    GROUP BY 1, 2
"""

BRECHA_ULTIMA_QUERY = """
    SELECT
        CAST(semana_inicio AS DATE) AS semana_inicio,
        region,
        region_id,
        grupo,
        producto,
        unidad,
        precio_supermercado,
        precio_feria,
        ratio_sup_feria,
        ratio_p90_104s,
        n_semanas_previas,
        brecha_sobre_p90
    FROM gold.fct_brecha_canal
    WHERE semana_inicio = (SELECT max(semana_inicio) FROM gold.fct_brecha_canal)
"""


def build_snapshot_frames(con) -> dict[str, pd.DataFrame]:
    """Lee las tablas del warehouse y devuelve los frames que se exportan."""
    return {
        "forecast": con.execute(FORECAST_QUERY).df(),
        "alertas_semana": con.execute(ALERTAS_QUERY).df(),
        "canasta": con.execute(CANASTA_QUERY).df(),
        "kvi": con.execute(KVI_QUERY).df(),
        "brecha_semanal": con.execute(BRECHA_SEMANAL_QUERY).df(),
        "brecha_ultima": con.execute(BRECHA_ULTIMA_QUERY).df(),
    }


def write_snapshot(con, directory: Path = DEFAULT_SNAPSHOT_DIR) -> dict[str, int]:
    """Escribe los parquet y devuelve el tamaño en bytes de cada archivo."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    sizes: dict[str, int] = {}
    for name, frame in build_snapshot_frames(con).items():
        path = directory / f"{name}.parquet"
        frame.to_parquet(path, index=False)
        sizes[name] = path.stat().st_size
    return sizes


def snapshot_size(directory: Path = DEFAULT_SNAPSHOT_DIR) -> int:
    """Tamaño total de los parquet del snapshot (0 si el directorio no existe)."""
    directory = Path(directory)
    if not directory.exists():
        return 0
    return sum(path.stat().st_size for path in directory.glob("*.parquet"))
