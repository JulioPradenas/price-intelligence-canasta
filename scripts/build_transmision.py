"""Escribe `gold.transmision` con el ECM asimétrico y el NARDL de los 25 pares.

Junta los dos modelos en una tabla por par: del ECM, los coeficientes del error de equilibrio partido,
el Wald de simetría y la vida media; del NARDL, los multiplicadores de largo plazo y la asimetría
relativa. Deja también la marca de si cada par corrige ambos tramos, que es la condición para que la
asimetría se pueda interpretar.
"""

from pathlib import Path

import duckdb

from pic.transmission.ecm import ecm_table
from pic.transmission.ecm import summarize as ecm_summary
from pic.transmission.nardl import nardl_table, write_transmision
from pic.transmission.pairs import build_pairs

WAREHOUSE = Path("data/warehouse/pic.duckdb")


def build_transmision(con) -> "object":
    """Estima ambos modelos y devuelve la tabla combinada."""
    data = build_pairs(con)
    ecm = ecm_table(data)
    nardl = nardl_table(data)

    combined = ecm[
        [
            "unique_id",
            "n",
            "beta_largo_plazo",
            "b_arriba",
            "b_abajo",
            "p_wald",
            "asimetrico",
            "corrige_ambos_tramos",
            "cohetes_y_plumas",
            "direccion",
            "vida_media_sube",
            "vida_media_baja",
            "vida_media",
        ]
    ].merge(
        nardl[
            [
                "unique_id",
                "rho",
                "theta_pos",
                "theta_neg",
                "p_wald_largo_plazo",
                "asimetria_relativa",
                "asimetrico_largo_plazo",
                "asimetrico_con_umbral",
                "mult_lp_pos",
                "mult_lp_neg",
                "mult_24_pos",
                "mult_24_neg",
            ]
        ],
        on="unique_id",
        how="outer",
    )
    return combined.sort_values("unique_id").reset_index(drop=True)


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
