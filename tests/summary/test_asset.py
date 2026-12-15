import json
from datetime import date

import pandas as pd
from dagster import materialize


def test_resumen_asset_falls_back_to_template_without_api_key(tmp_path, monkeypatch):
    from pic.orchestration.assets import summary as summary_assets

    alerts = pd.DataFrame(
        [
            {
                "semana_inicio": date(2026, 12, 7), "ranking": 1, "tipo_alerta": "anomalia_precio",
                "producto": "Malaya", "region": "Región de Los Lagos", "unidad": "$/kilo", "desvio": 3.39,
                "direccion": "sube", "peso_ipc": 9.64, "es_kvi": True, "severidad": 65.24,
            }
        ]
    )
    canasta = pd.DataFrame(
        [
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
    alerts.to_parquet(tmp_path / "alertas_semana.parquet", index=False)
    canasta.to_parquet(tmp_path / "canasta.parquet", index=False)
    monkeypatch.setattr(summary_assets, "DEFAULT_SNAPSHOT_DIR", tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    result = materialize([summary_assets.resumen_semanal])

    assert result.success
    payload = json.loads((tmp_path / "resumen_semanal.json").read_text(encoding="utf-8"))
    assert payload["fuente"] == "plantilla"
    assert payload["validado"] is True
    assert payload["input"]["indice"]["nacional"]["indice"] == 114.16
    metadata = result.get_asset_materialization_events()[0].materialization.metadata
    assert metadata["fuente"].value == "plantilla"
