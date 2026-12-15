import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb
import openpyxl
import pytest
import requests
from dagster import materialize

from pic.ingest.bronze import replace_table
from pic.ingest.ine import IneError, find_tabulado_url, parse_tabulado
from pic.ingest.mindicador import MindicadorError, fetch_year
from pic.orchestration.assets.external import indicadores, ine_isup
from pic.orchestration.resources import ExternalSourcesResource, WarehouseResource


def _workbook(path):
    wb = openpyxl.Workbook()
    series = wb.active
    series.title = "Indice de ventas de supermercad"
    series["B7"] = "CIFRAS A PRECIOS CORRIENTES Y CONSTANTES GENERALES. REGIÓN MAULE"
    series["A12"] = "Año"
    for i, row in enumerate(
        [
            (2025, 12, 150.0, 1.0, 2.0, 3.0, 95.0, 0.5, 1.0, 2.0),
            ("2026/R", 1, 151.5, 1.0, 3.0, 1.0, 96.0, 1.0, 2.0, 1.0),
            ("Nota 1: texto al pie", None),
        ]
    ):
        for j, value in enumerate(row):
            series.cell(row=13 + i, column=1 + j, value=value)
    for title, base in (("Precios corrientes", 100.0), ("Precios Constantes", 90.0)):
        sheet = wb.create_sheet(title)
        sheet["B10"] = "Septiembre 2026"
        sheet["A12"] = "Región"
        sheet["A13"], sheet["B13"], sheet["C13"], sheet["D13"] = "Maule", base + 1, -1.0, base / 100
        sheet["A14"], sheet["B14"], sheet["C14"], sheet["D14"] = "Ñuble", base + 2, -2.0, base / 50
        sheet["A15"] = "/P: Cifras provisionales."
    wb.save(path)


def test_parse_tabulado_extracts_series_and_regional_snapshot(tmp_path):
    path = tmp_path / "isup.xlsx"
    _workbook(path)

    series, regions = parse_tabulado(path)

    assert series[["region", "anio", "mes", "estado"]].values.tolist() == [["Maule", 2025, 12, ""], ["Maule", 2026, 1, "R"]]
    assert series["indice_corriente"].tolist() == [150.0, 151.5]
    assert regions["region"].tolist() == ["Maule", "Ñuble"]
    assert regions["periodo"].unique().tolist() == ["Septiembre 2026"]
    assert regions["indice_constante"].tolist() == [91.0, 92.0]


def test_find_tabulado_url_picks_supermarket_xlsx_and_encodes_it():
    html = (
        '<a href="/x/otro.xlsx">otro</a>'
        '<a href="/docs/tabulado-%c3%adndice-de-ventas-de-supermercados-(isup)-septiembre-2026.xlsx?sfvrsn=ab_4">t</a>'
    )

    url = find_tabulado_url(html, "https://ine.test/pagina")

    assert url == "https://ine.test/docs/tabulado-%C3%ADndice-de-ventas-de-supermercados-(isup)-septiembre-2026.xlsx"


def test_find_tabulado_url_fails_when_page_has_no_xlsx():
    with pytest.raises(IneError):
        find_tabulado_url("<html></html>")


def test_replace_table_replaces_previous_content(tmp_path):
    import pandas as pd

    con = duckdb.connect(":memory:")
    replace_table(con, pd.DataFrame({"a": [1, 2, 3]}), "bronze.t")

    assert replace_table(con, pd.DataFrame({"a": [9]}), "bronze.t") == 1
    assert con.execute("SELECT a FROM bronze.t").fetchall() == [(9,)]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path
        if path.startswith("/api/"):
            _, _, indicator, year = path.split("/")
            if indicator == "roto":
                return self._send(500, b"boom", "text/plain")
            serie = [] if (indicator == "ipc" and year == "2026") else [{"fecha": f"{year}-03-01T03:00:00.000Z", "valor": 1.5}]
            return self._send(200, json.dumps({"codigo": indicator, "serie": serie}).encode(), "application/json")
        if path == "/pagina":
            return self._send(200, b'<a href="/isup-supermercados.xlsx">x</a>', "text/html")
        if path == "/isup-supermercados.xlsx":
            return self._send(200, self.server.xlsx_bytes, "application/octet-stream")
        self._send(404, b"nf", "text/plain")

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server(tmp_path):
    xlsx = tmp_path / "fake.xlsx"
    _workbook(xlsx)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.xlsx_bytes = xlsx.read_bytes()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_fetch_year_returns_rows_with_date_only(server):
    assert fetch_year("dolar", 2025, base_url=f"{server}/api") == [{"codigo": "dolar", "fecha": "2025-03-01", "valor": "1.5"}]


def test_fetch_year_raises_on_http_error(server):
    with pytest.raises(MindicadorError, match="500"):
        fetch_year("roto", 2025, base_url=f"{server}/api")


def test_assets_load_bronze_and_rematerializing_does_not_duplicate(server, tmp_path):
    db = tmp_path / "wh.duckdb"
    resources = {
        "sources": ExternalSourcesResource(
            mindicador_base_url=f"{server}/api", ine_isup_page=f"{server}/pagina", raw_dir=str(tmp_path / "raw")
        ),
        "warehouse": WarehouseResource(path=str(db)),
    }

    for _ in range(2):
        assert materialize([indicadores], partition_key="2026", resources=resources).success
        assert materialize([ine_isup], resources=resources).success

    con = duckdb.connect(str(db), read_only=True)
    try:
        assert dict(con.execute("SELECT codigo, count(*) FROM bronze.indicadores WHERE _source_year = 2026 GROUP BY 1").fetchall()) == {
            "dolar": 1,
            "uf": 1,
        }
        assert con.execute("SELECT count(*) FROM bronze.ine_isup").fetchone()[0] == 2
        assert con.execute("SELECT count(*) FROM bronze.ine_isup_regiones").fetchone()[0] == 2
    finally:
        con.close()


class _FlakySession:
    def __init__(self, failures):
        self.failures = failures
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        if self.calls <= self.failures:
            raise requests.ConnectionError("reset by peer")

        class Response:
            ok = True
            status_code = 200

            def json(self):
                return {"codigo": "dolar", "serie": [{"fecha": "2025-03-01T03:00:00.000Z", "valor": 1.5}]}

        return Response()


def test_fetch_year_retries_transient_connection_errors():
    session = _FlakySession(failures=2)

    rows = fetch_year("dolar", 2025, session=session, backoff_seconds=0)

    assert session.calls == 3
    assert rows == [{"codigo": "dolar", "fecha": "2025-03-01", "valor": "1.5"}]


def test_fetch_year_gives_up_after_the_last_attempt():
    session = _FlakySession(failures=10)

    with pytest.raises(MindicadorError, match="3 intentos"):
        fetch_year("dolar", 2025, session=session, backoff_seconds=0)

    assert session.calls == 3


def test_indicadores_reuses_existing_data_when_source_fails(server, tmp_path, monkeypatch):
    from pic.orchestration.assets import external as external_assets

    db = tmp_path / "wh.duckdb"
    resources = {
        "sources": ExternalSourcesResource(
            mindicador_base_url=f"{server}/api", ine_isup_page=f"{server}/pagina", raw_dir=str(tmp_path / "raw")
        ),
        "warehouse": WarehouseResource(path=str(db)),
    }
    assert materialize([indicadores], partition_key="2026", resources=resources).success

    def fail(*args, **kwargs):
        raise MindicadorError("sin conexión")

    monkeypatch.setattr(external_assets, "write_year_csv", fail)
    result = materialize([indicadores], partition_key="2026", resources=resources)

    assert result.success
    metadata = result.get_asset_materialization_events()[0].materialization.metadata
    assert metadata["status"].value == "sin_actualizar"
    assert "sin conexión" in metadata["motivo"].value
    con = duckdb.connect(str(db), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM bronze.indicadores WHERE _source_year = 2026").fetchone()[0] == 2
    finally:
        con.close()


def test_indicadores_fails_when_source_fails_without_existing_data(tmp_path, monkeypatch):
    from pic.orchestration.assets import external as external_assets

    def fail(*args, **kwargs):
        raise MindicadorError("sin conexión")

    monkeypatch.setattr(external_assets, "write_year_csv", fail)
    resources = {
        "sources": ExternalSourcesResource(mindicador_base_url="http://127.0.0.1:1/api", raw_dir=str(tmp_path / "raw")),
        "warehouse": WarehouseResource(path=str(tmp_path / "wh.duckdb")),
    }
    result = materialize([indicadores], partition_key="2026", resources=resources, raise_on_error=False)

    assert not result.success
