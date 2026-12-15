"""Publica las tablas chicas de gold al sandbox de BigQuery.

El sandbox no admite DML ni streaming inserts: cada tabla se exporta a parquet local y se sube con un
load job `WRITE_TRUNCATE`. La tabla queda con expiración de 55 días (el sandbox corta a los 60) y se
registra el tamaño de cada carga para vigilar la cuota de por vida.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from google.cloud import bigquery

PUBLISH_TABLES = (
    "forecast",
    "alertas",
    "alertas_semana",
    "fct_indice_canasta",
    "fct_brecha_canal",
    "transmision",
)
MAX_LOAD_BYTES = 50 * 1024 * 1024
EXPIRATION_DAYS = 55


@dataclass(frozen=True)
class PublishedTable:
    name: str
    rows: int
    bytes: int


def _export_query(con, table: str) -> str:
    """Proyecta la tabla casteando fechas/timestamps a DATE para que BigQuery no los cargue como INTEGER."""
    columns = []
    for name, dtype, *_ in con.execute(f"DESCRIBE gold.{table}").fetchall():
        quoted = str(name).replace('"', '""')
        kind = str(dtype).upper()
        if kind == "DATE" or kind.startswith("TIMESTAMP"):
            columns.append(f'CAST("{quoted}" AS DATE) AS "{quoted}"')
        else:
            columns.append(f'"{quoted}"')
    return f"SELECT {', '.join(columns)} FROM gold.{table}"


def _export_table(con, table: str, path: Path) -> int:
    if table not in PUBLISH_TABLES:
        raise ValueError(f"tabla no permitida: {table}")
    con.execute(f"COPY ({_export_query(con, table)}) TO ? (FORMAT PARQUET)", [str(path)])
    return path.stat().st_size


def publish_tables(
    con,
    client,
    dataset_id: str,
    tables: tuple[str, ...] = PUBLISH_TABLES,
    *,
    now: datetime | None = None,
    max_load_bytes: int = MAX_LOAD_BYTES,
    expiration_days: int = EXPIRATION_DAYS,
) -> list[PublishedTable]:
    """Sube las tablas a `dataset_id` (p. ej. `proyecto.gold`) y devuelve el resumen de cada carga."""
    expires = (now or datetime.now(UTC)) + timedelta(days=expiration_days)
    published: list[PublishedTable] = []
    with TemporaryDirectory() as tmp:
        for table in tables:
            path = Path(tmp) / f"{table}.parquet"
            size = _export_table(con, table, path)
            if size >= max_load_bytes:
                raise ValueError(f"{table}.parquet pesa {size} bytes; el límite por carga es {max_load_bytes}")
            rows = int(con.execute(f"SELECT count(*) FROM gold.{table}").fetchone()[0])
            job_config = bigquery.LoadJobConfig(
                source_format=bigquery.SourceFormat.PARQUET,
                write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            )
            table_id = f"{dataset_id}.{table}"
            with path.open("rb") as file_obj:
                job = client.load_table_from_file(file_obj, table_id, job_config=job_config)
            job.result()
            loaded = client.get_table(table_id)
            loaded.expires = expires
            client.update_table(loaded, ["expires"])
            published.append(PublishedTable(name=table, rows=rows, bytes=size))
    return published
