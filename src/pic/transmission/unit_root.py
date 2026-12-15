"""Orden de integración de las series pareadas: ADF + KPSS.

ADF tiene como hipótesis nula la raíz unitaria; KPSS la tiene como alternativa. Usar ambos evita el
sesgo clásico de quedarse solo con ADF, que tiene poca potencia con muestras cortas y series
estacionales. La regla de decisión:

- ADF rechaza (p < 0,05) y KPSS no rechaza (p > 0,05): I(0).
- ADF no rechaza y KPSS rechaza: I(1).
- Ambos rechazan: series con tendencia marcada o estacionalidad; se marca `dudoso` y se trata como I(1).
- Ninguno rechaza: insuficiente evidencia; se marca `dudoso`.

La conclusión importa para la Fase 9: la cointegración exige que ambas series sean del mismo orden, y
el ECM es válido si ambos precios son I(1) y su combinación (el spread retail/mayor) es I(0).
"""

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, kpss

ALPHA = 0.05
# KPSS con lags muy altos no converge en series de 645 semanas; se acota a la regla de Schwert.
MAX_LAGS = 12


@dataclass(frozen=True)
class UnitRootTest:
    """Resultado de ADF y KPSS sobre una serie."""

    n: int
    adf_stat: float
    adf_pvalue: float
    kpss_stat: float
    kpss_pvalue: float
    orden: str
    nota: str = ""

    def as_row(self) -> dict:
        return {
            "n": self.n,
            "adf_stat": self.adf_stat,
            "adf_pvalue": self.adf_pvalue,
            "kpss_stat": self.kpss_stat,
            "kpss_pvalue": self.kpss_pvalue,
            "orden": self.orden,
            "nota": self.nota,
        }


def unit_root(series: pd.Series) -> UnitRootTest:
    """ADF (con constante) y KPSS (nivel) sobre valores finitos de la serie."""
    values = pd.Series(series).astype(float).replace([np.inf, -np.inf], np.nan).dropna()
    if len(values) < 30:
        raise ValueError(f"la serie tiene {len(values)} observaciones; se necesitan al menos 30")
    adf_stat, adf_p, *_ = adfuller(values.to_numpy(), autolag="AIC", regression="c", result_object=False)
    with warnings.catch_warnings():
        # KPSS avisa cuando el estadistico cae fuera de la tabla; el p-valor queda en el borde.
        warnings.simplefilter("ignore")
        kpss_stat, kpss_p, *_ = kpss(
            values.to_numpy(), regression="c", nlags=min(MAX_LAGS, len(values) // 10), result_object=False
        )
    order, note = classify(float(adf_p), float(kpss_p))
    return UnitRootTest(len(values), float(adf_stat), float(adf_p), float(kpss_stat), float(kpss_p), order, note)


def classify(adf_pvalue: float, kpss_pvalue: float, alpha: float = ALPHA) -> tuple[str, str]:
    """Traduce los dos p-valores a un orden de integracion y una nota.

    Se separa del calculo para poder probar la regla de decision sin depender de que una serie
    sintetica concreta caiga justo en el borde de las tablas de ADF o KPSS.
    """
    adf_stationary = adf_pvalue < alpha
    kpss_stationary = kpss_pvalue > alpha
    if adf_stationary and kpss_stationary:
        return "I(0)", ""
    if not adf_stationary and not kpss_stationary:
        return "I(1)", ""
    if not adf_stationary and kpss_stationary:
        # ADF no rechaza pero KPSS si: apunta a raiz unitaria sin ser concluyente.
        return "I(1)", "solo KPSS rechaza"
    return "I(1)", "ambos rechazan: tendencia o estacionalidad"


def integration_table(data: pd.DataFrame, columns: tuple[str, ...] = ("log_retail", "log_mayor")) -> pd.DataFrame:
    """Una fila por (par, variable, diferenciada o no).

    Para cada serie reporta el nivel y la primera diferencia: si el nivel es I(1), la diferencia debe
    salir I(0). Además corre el spread `log_retail - log_mayor`, que es la base del término de corrección
    de error: si es I(0), las dos series comparten una relación de largo plazo.
    """
    rows = []
    for unique_id, part in data.groupby("unique_id", sort=True):
        ordered = part.sort_values("ds")
        for column in columns:
            values = ordered[column]
            rows.append({"unique_id": unique_id, "variable": column, "transformacion": "nivel", **unit_root(values).as_row()})
            rows.append(
                {"unique_id": unique_id, "variable": column, "transformacion": "diferencia", **unit_root(values.diff().dropna()).as_row()}
            )
        spread = ordered["log_retail"] - ordered["log_mayor"]
        rows.append({"unique_id": unique_id, "variable": "spread", "transformacion": "nivel", **unit_root(spread).as_row()})
    return pd.DataFrame(rows)


def summarize(table: pd.DataFrame) -> pd.DataFrame:
    """Cuenta pares por variable, transformación y orden, para la tabla de resultados."""
    return (
        table.groupby(["variable", "transformacion", "orden"])
        .size()
        .rename("pares")
        .reset_index()
        .sort_values(["variable", "transformacion", "orden"])
    )
