import io
from datetime import UTC, datetime, timedelta

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from dagster import materialize
from google.cloud import bigquery

from pic.orchestration.assets.publish import publish_bq_sandbox
from pic.orchestration.resources import BigQueryResource, WarehouseResource
from pic.publish.bq_sandbox import MAX_LOAD_BYTES, publish_tables


class _FakeJob:
    def result(self):
        return self


class _FakeTable:
    def __init__(self):
        self.expires = None


class _FakeClient:
    def __init__(self):
        self.loads = []
        self.updates = []
        self.tables = {}

    def load_table_from_file(self, file_obj, destination, job_config=None):
        self.loads.append({"destination": destination, "bytes": file_obj.read(), "job_config": job_config})
        self.tables[destination] = _FakeTable()
        return _FakeJob()

    def get_table(self, table_id):
        return self.tables[table_id]

    def update_table(self, table, fields):
        self.updates.append((table, fields))
        return table


def _warehouse():
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA gold")
    con.execute("CREATE TABLE gold.forecast (unique_id VARCHAR, p50 DOUBLE)")
    con.execute("INSERT INTO gold.forecast VALUES ('s1', 1000.0), ('s2', 900.0)")
    con.execute("CREATE TABLE gold.transmision (unique_id VARCHAR, beta DOUBLE)")
    con.execute("INSERT INTO gold.transmision VALUES ('par1', 0.5)")
    return con


def test_publish_uses_load_jobs_with_write_truncate_and_expiration():
    client = _FakeClient()
    now = datetime(2026, 12, 15, 12, tzinfo=UTC)

    published = publish_tables(_warehouse(), client, "proyecto.gold", tables=("forecast", "transmision"), now=now)

    assert [item.name for item in published] == ["forecast", "transmision"]
    assert published[0].rows == 2
    assert published[1].rows == 1
    assert all(item.bytes < MAX_LOAD_BYTES for item in published)
    assert [load["destination"] for load in client.loads] == ["proyecto.gold.forecast", "proyecto.gold.transmision"]
    for load in client.loads:
        assert load["bytes"]
        assert load["job_config"].source_format == bigquery.SourceFormat.PARQUET
        assert load["job_config"].write_disposition == bigquery.WriteDisposition.WRITE_TRUNCATE
    assert [fields for _, fields in client.updates] == [["expires"], ["expires"]]
    assert all(table.expires == now + timedelta(days=55) for table, _ in client.updates)


def test_publish_rejects_a_table_over_the_load_limit():
    client = _FakeClient()
    with pytest.raises(ValueError, match="límite por carga"):
        publish_tables(_warehouse(), client, "proyecto.gold", tables=("forecast",), max_load_bytes=10)
    assert client.loads == []


def test_publish_rejects_a_table_outside_the_allowlist():
    with pytest.raises(ValueError, match="tabla no permitida"):
        publish_tables(_warehouse(), _FakeClient(), "proyecto.gold", tables=("fct_precio_semanal",))


def test_publish_asset_is_skipped_without_a_gcp_project():
    result = materialize(
        [publish_bq_sandbox],
        resources={"warehouse": WarehouseResource(path="data/warehouse/pic.duckdb"), "bigquery": BigQueryResource(project="")},
    )

    assert result.success
    materialization = result.get_asset_materialization_events()[0].materialization
    assert materialization.metadata["status"].value == "omitido"


def test_bq_resource_requires_a_project():
    with pytest.raises(RuntimeError, match="GCP_PROJECT"):
        BigQueryResource(project="").dataset_id()
    assert BigQueryResource(project="proyecto").dataset_id() == "proyecto.gold"


def test_publish_exports_timestamp_columns_as_dates():
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA gold")
    con.execute("CREATE TABLE gold.forecast (unique_id VARCHAR, ds TIMESTAMP_NS, cutoff TIMESTAMP_NS, h BIGINT)")
    con.execute("INSERT INTO gold.forecast VALUES ('s1', TIMESTAMP '2026-12-07', TIMESTAMP '2026-12-07', 1)")
    client = _FakeClient()

    publish_tables(con, client, "proyecto.gold", tables=("forecast",))

    schema = pq.read_schema(io.BytesIO(client.loads[0]["bytes"]))
    assert pa.types.is_date32(schema.field("ds").type)
    assert pa.types.is_date32(schema.field("cutoff").type)
