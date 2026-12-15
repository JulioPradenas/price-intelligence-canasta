"""Construcción de `gold.alertas` y `gold.alertas_semana`.

`gold.alertas` tiene las filas de los tres tipos (`anomalia_precio`, `brecha_canal`, `desvio_ecm`).
`gold.alertas_semana` es el top-20 por severidad de cada semana. Lo usan el script y los assets de
Dagster.
"""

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

Q = 0.10
TOP = 20


def build_alertas(con) -> pd.DataFrame:
    """Estimación completa de las alertas de todos los tipos, con peso IPC, KVI y severidad."""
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
    return alertas.sort_values(["semana_inicio", "tipo_alerta", "desvio"]).reset_index(drop=True)


def build_alertas_semana(alertas: pd.DataFrame) -> pd.DataFrame:
    """Top-20 por severidad de cada semana."""
    return top_semanal(alertas, n=TOP)


def write_table(con, name: str, frame: pd.DataFrame) -> None:
    """Escribe `gold.<name>` reemplazando la tabla completa."""
    con.register("frame_df", frame)
    con.execute(f"CREATE OR REPLACE TABLE gold.{name} AS SELECT * FROM frame_df")
    con.unregister("frame_df")
