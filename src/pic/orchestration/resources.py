import time
from pathlib import Path

import duckdb
from dagster import ConfigurableResource

from pic.config import PUBLISH_DATASET
from pic.ingest.ckan import CKAN_BASE
from pic.ingest.ine import ISUP_PAGE
from pic.ingest.mindicador import MINDICADOR_BASE

LOCK_RETRY_SECONDS = 120


class WarehouseResource(ConfigurableResource):
    path: str = "data/warehouse/pic.duckdb"

    def connect(self) -> duckdb.DuckDBPyConnection:
        """Abre el warehouse; si otro proceso tiene el lock de escritura (DuckDB admite un solo escritor), reintenta."""
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + LOCK_RETRY_SECONDS
        while True:
            try:
                return duckdb.connect(self.path)
            except duckdb.IOException:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)


class OdepaCkanResource(ConfigurableResource):
    base_url: str = CKAN_BASE
    raw_dir: str = "data/raw"
    package_id: str = "precios-consumidor"
    mayorista_package_id: str = "precios-mayoristas-de-frutas-y-hortalizas"


class ExternalSourcesResource(ConfigurableResource):
    mindicador_base_url: str = MINDICADOR_BASE
    ine_isup_page: str = ISUP_PAGE
    raw_dir: str = "data/raw"


class BigQueryResource(ConfigurableResource):
    """Conexión al sandbox de BigQuery. Sin GCP_PROJECT el asset de publicación se omite."""

    project: str = ""
    location: str = "US"
    dataset: str = PUBLISH_DATASET

    def dataset_id(self) -> str:
        if not self.project:
            raise RuntimeError("GCP_PROJECT no está definido; es necesario solo para publicar gold en BigQuery")
        return f"{self.project}.{self.dataset}"

    def make_client(self):
        from google.cloud import bigquery

        if not self.project:
            raise RuntimeError("GCP_PROJECT no está definido; es necesario solo para publicar gold en BigQuery")
        return bigquery.Client(project=self.project, location=self.location)
