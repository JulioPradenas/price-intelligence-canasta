import json
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pic.api.main import create_app


def _write_snapshot(directory):
    directory.mkdir(parents=True, exist_ok=True)
    forecast = pd.DataFrame(
        [
            {
                "unique_id": "s1", "ds": date(2026, 11, 30), "cutoff": date(2026, 11, 23),
                "h": 1, "p10": 900.0, "p50": 1000.0, "p90": 1100.0, "modelo": "LGBM",
                "region_id": 13, "region": "Región Metropolitana de Santiago", "tipo_punto": "Supermercado",
                "grupo": "Frutas", "producto_base": "Tomate", "producto_detalle": "Tomate|Larga vida|Primera",
                "variedad": "Larga vida", "calidad": "Primera", "unidad": "$/kilo", "unidad_base": "kg",
            },
            {
                "unique_id": "s2", "ds": date(2026, 11, 30), "cutoff": date(2026, 11, 23),
                "h": 1, "p10": 800.0, "p50": 900.0, "p90": 1000.0, "modelo": "LGBM",
                "region_id": 13, "region": "Región Metropolitana de Santiago", "tipo_punto": "Supermercado",
                "grupo": "Frutas", "producto_base": "Tomate", "producto_detalle": "Tomate|Larga vida|Segunda",
                "variedad": "Larga vida", "calidad": "Segunda", "unidad": "$/kilo", "unidad_base": "kg",
            },
            {
                "unique_id": "s3", "ds": date(2026, 11, 30), "cutoff": date(2026, 11, 23),
                "h": 1, "p10": 500.0, "p50": 600.0, "p90": 700.0, "modelo": "LGBM",
                "region_id": 5, "region": "Región de Valparaíso", "tipo_punto": "Feria libre",
                "grupo": "Frutas", "producto_base": "Manzana", "producto_detalle": "Manzana|Granny Smith|Primera",
                "variedad": "Granny Smith", "calidad": "Primera", "unidad": "$/kilo", "unidad_base": "kg",
            },
        ]
    )
    alertas = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 11, 23), "tipo_alerta": "brecha_canal", "entidad_id": "s1",
                "region_id": 13, "region": "Región Metropolitana de Santiago", "producto": "Tomate",
                "producto_detalle": "Tomate|Larga vida|Primera", "unidad": "$/kilo", "desvio": 1.2,
                "direccion": "supermercado_caro", "codigo_producto_ipc": "1.1.7.1.1", "peso_ipc": 1.5,
                "es_kvi": True, "severidad": 2.0, "ranking": 1,
            },
            {
                "semana_inicio": date(2026, 11, 16), "tipo_alerta": "anomalia_precio", "entidad_id": "s2",
                "region_id": 13, "region": "Región Metropolitana de Santiago", "producto": "Tomate",
                "producto_detalle": "Tomate|Larga vida|Segunda", "unidad": "$/kilo", "desvio": 0.9,
                "direccion": "sube", "codigo_producto_ipc": "1.1.7.1.1", "peso_ipc": 1.5,
                "es_kvi": True, "severidad": 1.5, "ranking": 1,
            },
        ]
    )
    canasta = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 11, 16), "ambito": "nacional", "codigo_producto_ipc": "1.1.7.1.1",
                "glosa_producto": "TOMATE", "n_series": 5, "precio_relativo": 1.0, "peso_ipc": 0.3,
                "peso": 0.2, "contribucion": 20.0, "indice": 105.0, "n_productos": 31,
                "cobertura_peso_alimentos": 0.56,
            },
            {
                "semana_inicio": date(2026, 11, 23), "ambito": "nacional", "codigo_producto_ipc": "1.1.7.1.1",
                "glosa_producto": "TOMATE", "n_series": 5, "precio_relativo": 1.1, "peso_ipc": 0.3,
                "peso": 0.2, "contribucion": 22.0, "indice": 110.0, "n_productos": 31,
                "cobertura_peso_alimentos": 0.56,
            },
            {
                "semana_inicio": date(2026, 11, 23), "ambito": "rm", "codigo_producto_ipc": "1.1.7.1.1",
                "glosa_producto": "TOMATE", "n_series": 3, "precio_relativo": 1.2, "peso_ipc": 0.3,
                "peso": 0.2, "contribucion": 24.0, "indice": 112.0, "n_productos": 30,
                "cobertura_peso_alimentos": 0.55,
            },
        ]
    )
    kvi = pd.DataFrame(
        [
            {
                "ranking": 1, "codigo_producto_ipc": "1.1.7.1.1", "glosa_producto": "TOMATE",
                "ponderacion_pct_alimentos": 3.0, "frecuencia_compra": "alta", "n_series_panel": 5,
            }
        ]
    )
    brecha_semanal = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 11, 16), "region": "Región Metropolitana de Santiago",
                "n_productos": 2, "n_registros": 2, "ratio_mediana": 1.4, "p90_mediana": 2.0,
                "n_sobre_p90": 1, "share_sobre_p90": 0.5,
            },
            {
                "semana_inicio": date(2026, 11, 23), "region": "Región Metropolitana de Santiago",
                "n_productos": 2, "n_registros": 2, "ratio_mediana": 1.5, "p90_mediana": 2.0,
                "n_sobre_p90": 1, "share_sobre_p90": 0.5,
            },
            {
                "semana_inicio": date(2026, 11, 23), "region": "Región de Valparaíso",
                "n_productos": 1, "n_registros": 1, "ratio_mediana": 1.6, "p90_mediana": 1.7,
                "n_sobre_p90": 0, "share_sobre_p90": 0.0,
            },
        ]
    )
    brecha_ultima = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 11, 23), "region": "Región Metropolitana de Santiago",
                "region_id": 13, "grupo": "Frutas", "producto": "Tomate|Primera", "unidad": "$/kilo",
                "precio_supermercado": 2000.0, "precio_feria": 1000.0, "ratio_sup_feria": 2.0,
                "ratio_p90_104s": 1.8, "n_semanas_previas": 60, "brecha_sobre_p90": True,
            },
            {
                "semana_inicio": date(2026, 11, 23), "region": "Región de Valparaíso",
                "region_id": 5, "grupo": "Frutas", "producto": "Manzana|Primera", "unidad": "$/kilo",
                "precio_supermercado": 1500.0, "precio_feria": 1000.0, "ratio_sup_feria": 1.5,
                "ratio_p90_104s": 1.6, "n_semanas_previas": 60, "brecha_sobre_p90": False,
            },
        ]
    )
    forecast.to_parquet(directory / "forecast.parquet", index=False)
    alertas.to_parquet(directory / "alertas_semana.parquet", index=False)
    canasta.to_parquet(directory / "canasta.parquet", index=False)
    kvi.to_parquet(directory / "kvi.parquet", index=False)
    brecha_semanal.to_parquet(directory / "brecha_semanal.parquet", index=False)
    brecha_ultima.to_parquet(directory / "brecha_ultima.parquet", index=False)


@pytest.fixture
def client(tmp_path):
    _write_snapshot(tmp_path)
    return TestClient(create_app(tmp_path))


def test_health_reports_counts_and_latest_dates(client):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["filas_pronostico"] == 3
    assert body["corte_pronostico"] == "2026-11-23"
    assert body["ultima_semana_alertas"] == "2026-11-23"


def test_forecast_resolves_case_and_region_alias(client):
    response = client.get("/forecast", params={"producto": "tomate", "region": "RM", "canal": "supermercado"})

    assert response.status_code == 200
    body = response.json()
    assert body["producto"] == "Tomate"
    assert body["region"] == "Región Metropolitana de Santiago"
    assert body["canal"] == "Supermercado"
    assert body["n_series"] == 2
    assert body["series"][0]["puntos"][0]["p50"] == 1000.0


def test_forecast_returns_404_for_unknown_product(client):
    response = client.get("/forecast", params={"producto": "inexistente", "region": "RM", "canal": "supermercado"})

    assert response.status_code == 404
    assert "inexistente" in response.json()["detail"]


def test_forecast_returns_404_when_combination_is_empty(client):
    response = client.get("/forecast", params={"producto": "Manzana", "region": "RM", "canal": "feria"})

    assert response.status_code == 404


def test_alertas_returns_the_latest_week_by_default(client):
    response = client.get("/alertas")

    assert response.status_code == 200
    body = response.json()
    assert body["semana"] == "2026-11-23"
    assert body["n"] == 1
    assert body["alertas"][0]["ranking"] == 1


def test_alertas_accepts_an_explicit_week(client):
    response = client.get("/alertas", params={"semana": "2026-11-16"})

    assert response.status_code == 200
    assert response.json()["alertas"][0]["tipo_alerta"] == "anomalia_precio"


def test_alertas_returns_empty_for_a_week_without_alerts(client):
    response = client.get("/alertas", params={"semana": "2026-01-05"})

    assert response.status_code == 200
    assert response.json()["n"] == 0


def test_canasta_returns_history_and_breakdown(client):
    response = client.get("/canasta", params={"ambito": "nacional", "semanas": 12})

    assert response.status_code == 200
    body = response.json()
    assert body["ambito"] == "nacional"
    assert body["indice"] == 110.0
    assert len(body["historico"]) == 2
    assert body["productos"][0]["glosa_producto"] == "TOMATE"


def test_canasta_accepts_rm_and_rejects_unknown_ambito(client):
    assert client.get("/canasta", params={"ambito": "rm"}).json()["indice"] == 112.0
    assert client.get("/canasta", params={"ambito": "otro"}).status_code == 422


def test_missing_snapshot_returns_503(tmp_path):
    response = TestClient(create_app(tmp_path / "vacio")).get("/health")

    assert response.status_code == 503


def test_resumen_returns_the_weekly_summary(client, tmp_path):
    payload = {
        "semana_inicio": "2026-12-07",
        "texto": "El índice nacional fue 114,16.",
        "fuente": "plantilla",
        "validado": True,
        "numeros_invalidos": [],
        "motivo": "GEMINI_API_KEY no configurada",
    }
    (tmp_path / "resumen_semanal.json").write_text(json.dumps(payload), encoding="utf-8")

    response = client.get("/resumen")

    assert response.status_code == 200
    body = response.json()
    assert body["semana_inicio"] == "2026-12-07"
    assert body["texto"] == payload["texto"]
    assert body["fuente"] == "plantilla"
    assert body["validado"] is True
    assert body["motivo"] == payload["motivo"]


def test_resumen_returns_404_when_missing(client):
    assert client.get("/resumen").status_code == 404


def test_resumen_returns_503_when_invalid(client, tmp_path):
    (tmp_path / "resumen_semanal.json").write_text("{", encoding="utf-8")

    assert client.get("/resumen").status_code == 503


def test_root_redirects_to_dashboard(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/dashboard"


def test_dashboard_pages_render(client):
    index = client.get("/dashboard")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert "Índice de la canasta" in index.text
    assert "Index" not in index.text

    kvi = client.get("/dashboard/kvi")
    assert kvi.status_code == 200
    assert "KVIs" in kvi.text
    assert "Productos KVI" in kvi.text

    brecha = client.get("/dashboard/brecha")
    assert brecha.status_code == 200
    assert "Brecha por canal" in brecha.text
    assert "Mayores brechas" in brecha.text

    alertas = client.get("/dashboard/alertas")
    assert alertas.status_code == 200
    assert "Top-20 alertas" in alertas.text
    assert "Top-20 · 23-11-2026" in alertas.text


def test_dashboard_brecha_accepts_region_and_rejects_unknown(client):
    response = client.get("/dashboard/brecha", params={"region": "Región de Valparaíso"})
    assert response.status_code == 200
    assert "Valparaíso" in response.text
    assert "Manzana|Primera" in response.text

    assert client.get("/dashboard/brecha", params={"region": "Región inexistente"}).status_code == 404


def test_dashboard_index_shows_the_weekly_summary(client, tmp_path):
    payload = {
        "semana_inicio": "2026-11-23",
        "texto": "Resumen de prueba con 110.",
        "fuente": "gemini",
        "validado": True,
        "numeros_invalidos": [],
        "motivo": None,
    }
    (tmp_path / "resumen_semanal.json").write_text(json.dumps(payload), encoding="utf-8")

    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "Resumen de la semana" in response.text
    assert "Resumen de prueba con 110." in response.text
    assert "Gemini" in response.text
