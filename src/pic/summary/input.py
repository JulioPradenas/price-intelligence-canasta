"""Arma el JSON de entrada del resumen semanal desde el snapshot de la API."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pic.publish.snapshot import DEFAULT_SNAPSHOT_DIR

AMBITOS = ("nacional", "rm")


def _iso_week(value: object) -> str:
    return pd.Timestamp(value).date().isoformat()


def _index_metrics(row: pd.Series) -> dict:
    cobertura = round(float(row["cobertura_peso_alimentos"]), 4)
    return {
        "indice": round(float(row["indice"]), 2),
        "n_productos": int(row["n_productos"]),
        "cobertura_peso_alimentos": cobertura,
        "cobertura_pct": round(cobertura * 100, 2),
    }


def build_input_from_frames(alerts: pd.DataFrame, canasta: pd.DataFrame) -> dict:
    """`alerts` es `alertas_semana` y `canasta` es `fct_indice_canasta` (formato snapshot)."""
    alerts = alerts.assign(semana_inicio=pd.to_datetime(alerts["semana_inicio"]))
    canasta = canasta.assign(semana_inicio=pd.to_datetime(canasta["semana_inicio"]))
    weeks = [week for week in (alerts["semana_inicio"].max(), canasta["semana_inicio"].max()) if pd.notna(week)]
    if not weeks:
        raise ValueError("el snapshot no tiene semanas")
    semana = max(weeks)

    top = alerts[alerts["semana_inicio"] == semana].sort_values("ranking").head(20)
    alertas = [
        {
            "ranking": int(row.ranking),
            "tipo_alerta": str(row.tipo_alerta),
            "producto": str(row.producto),
            "region": str(row.region),
            "unidad": str(row.unidad),
            "desvio": round(float(row.desvio), 2),
            "direccion": str(row.direccion),
            "peso_ipc": round(float(row.peso_ipc), 2),
            "es_kvi": bool(row.es_kvi),
            "severidad": round(float(row.severidad), 2),
        }
        for row in top.itertuples()
    ]

    indices: dict[str, dict] = {}
    for ambito in AMBITOS:
        rows = canasta[(canasta["semana_inicio"] == semana) & (canasta["ambito"] == ambito)]
        if rows.empty:
            raise ValueError(f"falta el índice {ambito} para la semana {_iso_week(semana)}")
        indices[ambito] = _index_metrics(rows.iloc[0])

    return {"semana_inicio": _iso_week(semana), "indice": indices, "alertas_top20": alertas}


def build_weekly_input(snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR) -> dict:
    snapshot_dir = Path(snapshot_dir)
    alerts = pd.read_parquet(snapshot_dir / "alertas_semana.parquet")
    canasta = pd.read_parquet(snapshot_dir / "canasta.parquet")
    return build_input_from_frames(alerts, canasta)
