"""Construcción de `gold.transmision`: ECM asimétrico y NARDL de los 25 pares.

Junta ambos modelos en una tabla por par. Lo usan tanto `scripts/build_transmision.py` como el asset de
Dagster `gold.transmision`.
"""

import pandas as pd

from pic.transmission.ecm import ecm_table
from pic.transmission.nardl import nardl_table
from pic.transmission.pairs import build_pairs


def build_transmision(con) -> pd.DataFrame:
    """Estima el ECM y el NARDL de todos los pares y devuelve la tabla combinada."""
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
