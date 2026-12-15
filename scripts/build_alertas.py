"""Construye las alertas semanales y escribe `gold.alertas` y `gold.alertas_semana`.

`gold.alertas` tiene todas las filas de los tres tipos (`anomalia_precio`, `brecha_canal`, `desvio_ecm`).
`gold.alertas_semana` es el top-20 por severidad de cada semana.

    .venv/bin/python scripts/build_alertas.py

La lógica vive en `pic.alerts.production`; los assets de Dagster usan la misma.
"""

from pathlib import Path

import duckdb

from pic.alerts.production import build_alertas, build_alertas_semana, write_table

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse" / "pic.duckdb"


def main() -> None:
    con = duckdb.connect(str(WAREHOUSE))
    try:
        alertas = build_alertas(con)
        top = build_alertas_semana(alertas)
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
