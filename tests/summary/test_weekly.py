import json
from datetime import date

import pandas as pd
import pytest
import requests

from pic.summary.input import build_input_from_frames, build_weekly_input
from pic.summary.weekly import (
    build_prompt,
    call_gemini,
    generate_summary,
    template_summary,
    validate_summary,
    write_summary,
)


def _frames():
    alerts = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 11, 30), "ranking": 1, "tipo_alerta": "brecha_canal",
                "producto": "Viejo", "region": "Región Metropolitana de Santiago", "unidad": "$/kilo",
                "desvio": 1.0, "direccion": "supermercado_caro", "peso_ipc": 1.0, "es_kvi": True, "severidad": 2.0,
            },
            {
                "semana_inicio": date(2026, 12, 7), "ranking": 2, "tipo_alerta": "brecha_canal",
                "producto": "Huevo color grande (primera)", "region": "Región Metropolitana de Santiago",
                "unidad": "$/bandeja 12 unidades", "desvio": 1.08, "direccion": "supermercado_caro",
                "peso_ipc": 2.13, "es_kvi": True, "severidad": 4.58,
            },
            {
                "semana_inicio": date(2026, 12, 7), "ranking": 1, "tipo_alerta": "anomalia_precio",
                "producto": "Malaya", "region": "Región de Los Lagos", "unidad": "$/kilo", "desvio": 3.39,
                "direccion": "sube", "peso_ipc": 9.64, "es_kvi": True, "severidad": 65.24,
            },
        ]
    )
    canasta = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 11, 30), "ambito": "nacional", "indice": 110.0,
                "n_productos": 31, "cobertura_peso_alimentos": 0.56,
            },
            {
                "semana_inicio": date(2026, 12, 7), "ambito": "nacional", "indice": 114.157353,
                "n_productos": 31, "cobertura_peso_alimentos": 0.567206,
            },
            {
                "semana_inicio": date(2026, 12, 7), "ambito": "rm", "indice": 112.454488,
                "n_productos": 31, "cobertura_peso_alimentos": 0.567206,
            },
        ]
    )
    return alerts, canasta


@pytest.fixture
def weekly_input():
    alerts, canasta = _frames()
    return build_input_from_frames(alerts, canasta)


def test_build_input_uses_latest_week_and_rounds_values(weekly_input):
    assert weekly_input["semana_inicio"] == "2026-12-07"
    assert weekly_input["indice"]["nacional"] == {
        "indice": 114.16,
        "n_productos": 31,
        "cobertura_peso_alimentos": 0.5672,
        "cobertura_pct": 56.72,
    }
    assert weekly_input["indice"]["rm"]["indice"] == 112.45
    assert [row["ranking"] for row in weekly_input["alertas_top20"]] == [1, 2]
    assert weekly_input["alertas_top20"][0]["severidad"] == 65.24


def test_build_weekly_input_reads_snapshot_parquet(tmp_path):
    alerts, canasta = _frames()
    alerts.to_parquet(tmp_path / "alertas_semana.parquet", index=False)
    canasta.to_parquet(tmp_path / "canasta.parquet", index=False)

    assert build_weekly_input(tmp_path)["semana_inicio"] == "2026-12-07"


def test_template_summary_only_cites_numbers_from_the_input(weekly_input):
    text = template_summary(weekly_input)

    assert validate_summary(text, weekly_input) == []
    assert "114,16" in text
    assert "Malaya" in text


def test_validation_flags_numbers_not_present_in_the_input(weekly_input):
    invalid = validate_summary("El índice fue 999 y la cobertura 56,72 %.", weekly_input)

    assert invalid == ["999"]


def test_prompt_contains_the_json_and_the_restriction(weekly_input):
    prompt = build_prompt(weekly_input)

    assert "2026-12-07" in prompt
    assert "No calcules" in prompt
    assert "JSON:" in prompt


def test_without_api_key_uses_the_template(weekly_input):
    result = generate_summary(weekly_input)

    assert result.fuente == "plantilla"
    assert result.validado
    assert result.texto == template_summary(weekly_input)
    assert "GEMINI_API_KEY" in result.motivo


def test_valid_gemini_response_is_used(weekly_input):
    result = generate_summary(
        weekly_input,
        client=lambda prompt: "En la semana del 2026-12-07, el índice nacional fue 114,16 y el de la RM 112,45.",
    )

    assert result.fuente == "gemini"
    assert result.validado
    assert result.motivo is None
    assert "114,16" in result.texto


def test_invalid_gemini_response_falls_back_to_the_template(weekly_input):
    result = generate_summary(weekly_input, client=lambda prompt: "El índice nacional fue 999.")

    assert result.fuente == "plantilla"
    assert result.texto == template_summary(weekly_input)
    assert result.numeros_invalidos == ("999",)
    assert "999" in result.motivo


def test_gemini_failure_falls_back_to_the_template(weekly_input):
    def fail(prompt):
        raise RuntimeError("429 quota exhausted")

    result = generate_summary(weekly_input, client=fail)

    assert result.fuente == "plantilla"
    assert result.texto == template_summary(weekly_input)
    assert "Gemini no disponible" in result.motivo


def test_call_gemini_sends_the_key_and_parses_the_text(monkeypatch):
    captured = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "hola"}]}}]}

    def fake_post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr(requests, "post", fake_post)

    assert call_gemini("prompt", api_key="secreta", model="modelo", timeout=12) == "hola"
    assert captured["url"].endswith("/models/modelo:generateContent")
    assert captured["headers"] == {"x-goog-api-key": "secreta"}
    assert "params" not in captured
    assert captured["timeout"] == 12


def test_write_summary_persists_the_input_and_result(tmp_path):
    alerts, canasta = _frames()
    alerts.to_parquet(tmp_path / "alertas_semana.parquet", index=False)
    canasta.to_parquet(tmp_path / "canasta.parquet", index=False)

    result = write_summary(tmp_path)

    payload = json.loads((tmp_path / "resumen_semanal.json").read_text(encoding="utf-8"))
    assert result.fuente == "plantilla"
    assert payload["semana_inicio"] == "2026-12-07"
    assert payload["texto"] == result.texto
    assert payload["input"]["indice"]["nacional"]["indice"] == 114.16
    assert "generado_en" in payload
