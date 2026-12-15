"""Cointegración entre el precio mayorista y el retail: Engle-Granger y Johansen.

Engle-Granger es un test de una sola ecuación: regresa `log_retail` sobre `log_mayor`, guarda el
residuo y comprueba que esté estacionario. Johansen testea el rango de cointegración del sistema y
sirve de robustez, sobre todo cuando el sentido de la regresión importa.

Se reportan los dos porque no miden lo mismo. Engle-Granger asume que el mayorista mueve al retail y
puede fallar si el retail retroalimenta. Johansen no impone dirección, pero con 645 semanas las
pruebas de traza y máximo autovalor suelen coincidir; cuando no lo hacen, se queda el criterio
conservador (traza).

El resultado de esta etapa decide qué pares pasan al ECM del día 4: hace falta que ambas series sean
I(1) y que exista una combinación estacionaria.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import coint
from statsmodels.tsa.vector_ar.vecm import coint_johansen

ALPHA = 0.05
# Rezagos del VECM: el plan no fija uno, y con datos semanales 2 rezagos cubren el efecto de la
# semana previa sin comerse grados de libertad.
JOHANSEN_LAGS = 2
# Johansen requiere más observaciones que variables y rezagos; el mínimo evita resultados basura.
MIN_OBS = 60


@dataclass(frozen=True)
class CointegrationTest:
    """Resultado de Engle-Granger y Johansen sobre un par."""

    n: int
    eg_stat: float
    eg_pvalue: float
    eg_rechaza: bool
    johansen_trace_stat: float
    johansen_crit_95: float
    johansen_rechaza: bool
    rango: int

    def as_row(self) -> dict:
        return {
            "n": self.n,
            "eg_stat": self.eg_stat,
            "eg_pvalue": self.eg_pvalue,
            "eg_rechaza": self.eg_rechaza,
            "johansen_trace_stat": self.johansen_trace_stat,
            "johansen_crit_95": self.johansen_crit_95,
            "johansen_rechaza": self.johansen_rechaza,
            "rango": self.rango,
        }


def _clean(values: pd.Series) -> np.ndarray:
    series = pd.Series(values).astype(float).replace([np.inf, -np.inf], np.nan).dropna()
    if len(series) < MIN_OBS:
        raise ValueError(f"la serie tiene {len(series)} observaciones; se necesitan al menos {MIN_OBS}")
    return series.to_numpy()


def engle_granger(retail: pd.Series, mayor: pd.Series) -> tuple[float, float, bool]:
    """Test de cointegración de Engle-Granger sobre `log_retail` contra `log_mayor`."""
    y = _clean(retail)
    x = _clean(mayor)
    if len(y) != len(x):
        raise ValueError("las dos series deben tener el mismo largo")
    stat, pvalue, _ = coint(y, x, trend="c", autolag="aic")
    return float(stat), float(pvalue), bool(pvalue < ALPHA)


def johansen(retail: pd.Series, mayor: pd.Series, lags: int = JOHANSEN_LAGS) -> tuple[float, float, bool, int]:
    """Traza de Johansen: H0 es rango <= 0 contra rango >= 1.

    Devuelve (estadístico de traza, crítico al 95 %, si rechaza rango nulo, rango estimado).
    """
    y = _clean(retail)
    x = _clean(mayor)
    if len(y) != len(x):
        raise ValueError("las dos series deben tener el mismo largo")
    data = np.column_stack([y, x])
    result = coint_johansen(data, det_order=0, k_ar_diff=lags)
    trace = float(result.lr1[0])
    crit_95 = float(result.cvt[0, 1])
    rechaza = trace > crit_95
    rango = int(np.sum(result.lr1 > result.cvt[:, 1]))
    return trace, crit_95, bool(rechaza), rango


def cointegration_test(retail: pd.Series, mayor: pd.Series, lags: int = JOHANSEN_LAGS) -> CointegrationTest:
    """Combina ambas pruebas sobre un par."""
    eg_stat, eg_p, eg_rechaza = engle_granger(retail, mayor)
    trace, crit, joh_rechaza, rango = johansen(retail, mayor, lags)
    return CointegrationTest(
        n=len(_clean(retail)),
        eg_stat=eg_stat,
        eg_pvalue=eg_p,
        eg_rechaza=eg_rechaza,
        johansen_trace_stat=trace,
        johansen_crit_95=crit,
        johansen_rechaza=joh_rechaza,
        rango=rango,
    )


def cointegration_table(data: pd.DataFrame, lags: int = JOHANSEN_LAGS) -> pd.DataFrame:
    """Una fila por par, ordenada por evidencia de cointegración (Engle-Granger primero)."""
    rows = []
    for unique_id, part in data.groupby("unique_id", sort=True):
        ordered = part.sort_values("ds")
        result = cointegration_test(ordered["log_retail"], ordered["log_mayor"], lags)
        rows.append({"unique_id": unique_id, **result.as_row()})
    table = pd.DataFrame(rows)
    return table.sort_values(["eg_rechaza", "eg_pvalue"], ascending=[False, True]).reset_index(drop=True)


def cointegrated_pairs(table: pd.DataFrame) -> list[str]:
    """Pares que pasan Engle-Granger y confirman con Johansen; son los que entran al ECM."""
    both = table[table["eg_rechaza"] & table["johansen_rechaza"]]
    return both["unique_id"].tolist()


def summarize(table: pd.DataFrame) -> dict:
    """Conteos para la tabla de resultados del plan."""
    return {
        "pares": len(table),
        "eg_rechaza": int(table["eg_rechaza"].sum()),
        "johansen_rechaza": int(table["johansen_rechaza"].sum()),
        "ambos": len(cointegrated_pairs(table)),
        "solo_eg": int((table["eg_rechaza"] & ~table["johansen_rechaza"]).sum()),
        "solo_johansen": int((~table["eg_rechaza"] & table["johansen_rechaza"]).sum()),
    }


def variance_ratio(series: pd.Series) -> float:
    """Desvío del nivel sobre el de su primera diferencia.

    Es un diagnóstico barato de persistencia. Referencias con T observaciones (verificadas por
    simulación, no de forma analítica): un paseo aleatorio puro da cerca de sqrt(T/3) y el ruido blanco
    cerca de 0.707, porque el nivel y la primera diferencia tienen desvíos parecidos. Un valor muy por
    debajo de la referencia del paseo indica reversión a la media, y en ese caso el ADF puede rechazar la
    raíz unitaria por persistencia alta y no por estacionariedad propiamente tal.
    """
    values = _clean(series)
    return float(values.std() / np.diff(values).std())


def persistence_table(data: pd.DataFrame) -> pd.DataFrame:
    """Ratio de varianza de los niveles y del spread, por par.

    Se reporta junto a los tests de cointegración porque acota cuánto pesa la lectura clásica de
    "I(1) más cointegración": si los niveles ya revierten, el spread revierte por construcción y la
    cointegración deja de ser evidencia fuerte.
    """
    rows = []
    for unique_id, part in data.groupby("unique_id", sort=True):
        ordered = part.sort_values("ds")
        spread = ordered["log_retail"] - ordered["log_mayor"]
        rows.append(
            {
                "unique_id": unique_id,
                "n": len(ordered),
                "vr_retail": variance_ratio(ordered["log_retail"]),
                "vr_mayor": variance_ratio(ordered["log_mayor"]),
                "vr_spread": variance_ratio(spread),
                "vr_paseo_aleatorio": float(np.sqrt(len(ordered) / 3)),
            }
        )
    return pd.DataFrame(rows)
