"""Construye las alertas semanales y escribe `gold.alertas` y `gold.alertas_semana`.

`gold.alertas` tiene todas las filas de los tres tipos (`anomalia_precio`, `brecha_canal`, `desvio_ecm`).
`gold.alertas_semana` es el top-20 por severidad de cada semana.

    .venv/bin/python scripts/build_alertas.py
"""

from pathlib import Path

import duckdb
import pandas as pd

from pic.alerts.conformal import conformal_pvalues, estandarizar, residual_estacional
from pic.alerts.fdr import weekly_alerts
from pic.alerts.table import (
    alertas_brecha,
    alertas_ecm,
    alertas_precio,
    asignar_kvi,
    asignar_peso_ipc,
    top_semanal,
    unificar,
)
from pic.transmission.pairs import build_pairs

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse" / "pic.duckdb"
Q = 0.10
TOP = 20


def build_all(con) -> tuple[pd.DataFrame, pd.DataFrame]:
    panel = con.execute(
        """
        SELECT serie_id, semana_inicio, log_precio, region_id, region,
               producto, producto_base, unidad
        FROM gold.fct_precio_semanal
        WHERE es_elegible AND log_precio IS NOT NULL
        """
    ).df()
    estandarizado = estandarizar(residual_estacional(panel), panel["serie_id"], panel["semana_inicio"])
    pvalues = conformal_pvalues(estandarizado, panel["semana_inicio"])
    alerta = weekly_alerts(pvalues, panel["semana_inicio"], q=Q)

    brecha = con.execute("SELECT * FROM gold.fct_brecha_canal").df()
    pairs = build_pairs(con)

    alertas = unificar(
        alertas_precio(panel, estandarizado, alerta),
        alertas_brecha(brecha),
        alertas_ecm(pairs),
    )
    mapa = con.execute("SELECT producto_odepa, codigo_producto_ipc FROM silver.mapa_odepa_ipc").df()
    ponderadores = con.execute(
        "SELECT codigo_producto, ponderacion_pct_alimentos FROM silver.ponderadores_ipc"
    ).df()
    kvi = con.execute("SELECT codigo_producto_ipc, es_kvi FROM silver.kvi").df()

    alertas = asignar_peso_ipc(alertas, mapa, ponderadores)
    alertas = asignar_kvi(alertas, kvi)
    alertas = alertas.sort_values(["semana_inicio", "tipo_alerta", "desvio"]).reset_index(drop=True)
    return alertas, top_semanal(alertas, n=TOP)


def write_table(con, name: str, frame: pd.DataFrame) -> None:
    con.register("frame_df", frame)
    con.execute(f"CREATE OR REPLACE TABLE gold.{name} AS SELECT * FROM frame_df")
    con.unregister("frame_df")


def main() -> None:
    con = duckdb.connect(str(WAREHOUSE))
    try:
        alertas, top = build_all(con)
        write_table(con, "alertas", alertas)
        write_table(con, "alertas_semana", top)
        print(f"gold.alertas: {len(alertas)} filas")
        print(f"gold.alertas_semana: {len(top)} filas ({top['semana_inicio'].nunique()} semanas)")
        print("por tipo:", alertas["tipo_alerta"].value_counts().to_dict())
        print("semanas con alerta:", alertas["semana_inicio"].nunique())
    finally:
        con.close()


if __name__ == "__main__":
    main()
