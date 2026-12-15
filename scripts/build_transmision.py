"""Escribe `gold.transmision` con el ECM asimétrico y el NARDL de los 25 pares.

    .venv/bin/python scripts/build_transmision.py

La lógica vive en `pic.transmission.production`; el asset de Dagster `gold.transmision` usa la misma.
"""

from pathlib import Path

import duckdb

from pic.transmission.ecm import summarize as ecm_summary
from pic.transmission.nardl import write_transmision
from pic.transmission.production import build_transmision

WAREHOUSE = Path(__file__).resolve().parents[1] / "data" / "warehouse" / "pic.duckdb"


def main() -> None:
    connection = duckdb.connect(str(WAREHOUSE))
    try:
        table = build_transmision(connection)
        write_transmision(connection, table)
        rows = connection.execute("SELECT count(*), count(DISTINCT unique_id) FROM gold.transmision").fetchone()
        print(f"gold.transmision: {rows[0]} filas, {rows[1]} pares")
        print(f"ECM: {ecm_summary(table[table['corrige_ambos_tramos'].notna()])}")
        print(f"NARDL asimetría sobre umbral: {int(table['asimetrico_con_umbral'].sum())} pares")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
