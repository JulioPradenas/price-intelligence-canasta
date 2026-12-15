"""Control de falsas alarmas por semana con Benjamini-Hochberg.

Cada semana se contrastan 1.614 series a la vez. Sin corrección, con p < 0,05 se esperan ~81 alertas
falsas por semana aunque no pase nada; el objetivo del plan es un top-20 con tasa de falsos
descubrimientos ≤ 10 %. Benjamini-Hochberg al nivel `q` controla esa tasa y es menos conservador que
Bonferroni, que con 1.614 pruebas exigiría p < 6,2e-5 para cada una.

El BH se aplica **por semana** y no sobre el total del histórico: la pregunta que importa es "¿qué es
anómalo esta semana?", no "¿qué fue anómalo alguna vez en 12 años?".
"""

import numpy as np
import pandas as pd
from statsmodels.stats.multitest import multipletests

DEFAULT_Q = 0.10
NAIVE_ALPHA = 0.05


def benjamini_hochberg(pvalues: pd.Series | np.ndarray, q: float = DEFAULT_Q) -> np.ndarray:
    """Máscara de rechazos de BH a nivel `q`. Los NaN cuentan como no rechazo."""
    values = np.asarray(pvalues, dtype=float)
    resultado = np.zeros(len(values), dtype=bool)
    finitos = np.isfinite(values)
    if finitos.sum() == 0:
        return resultado
    rechazos, _, _, _ = multipletests(values[finitos], alpha=q, method="fdr_bh")
    resultado[finitos] = rechazos
    return resultado


def weekly_alerts(
    pvalues: pd.Series,
    semanas: pd.Series,
    q: float = DEFAULT_Q,
) -> pd.Series:
    """Marca de alerta por fila, aplicando BH dentro de cada semana por separado.

    Devuelve una serie booleana alineada con `pvalues`. Las filas con p-value NaN quedan en False.
    """
    alerta = pd.Series(False, index=pvalues.index, dtype=bool)
    for _, part in pvalues.groupby(semanas):
        alerta.loc[part.index] = benjamini_hochberg(part.to_numpy(), q=q)
    return alerta


def weekly_summary(
    pvalues: pd.Series,
    semanas: pd.Series,
    q: float = DEFAULT_Q,
    naive_alpha: float = NAIVE_ALPHA,
) -> pd.DataFrame:
    """Tabla por semana: cuántas series se contrastaron, cuántas habrían alertado sin corrección y
    cuántas alertan con BH. Es la tabla que responde al "listo cuando" del día 2 del plan.

    El umbral BH efectivo se calcula en la misma pasada que el conteo, para no recorrer el panel dos
    veces (son ~890 mil filas y 645 semanas).
    """
    frame = pd.DataFrame(
        {
            "semana": semanas.to_numpy(),
            "pvalue": pvalues.to_numpy(),
        }
    )
    naive = frame["pvalue"] < naive_alpha
    filas = []
    for semana, part in frame.groupby("semana", sort=True):
        values = part["pvalue"].to_numpy(dtype=float)
        finitos = np.isfinite(values)
        rechazos = benjamini_hochberg(values, q=q)
        umbral = float(values[rechazos].max()) if rechazos.any() else float("nan")
        filas.append(
            {
                "semana": semana,
                "series_contrastadas": int(finitos.sum()),
                "alertas_sin_fdr": int((naive.loc[part.index]).sum()),
                "alertas_fdr": int(rechazos.sum()),
                "umbral_bh": umbral,
            }
        )
    return pd.DataFrame(filas)


def bh_threshold(pvalues: pd.Series, q: float = DEFAULT_Q) -> float:
    """Umbral efectivo de BH: el p-value más grande que resultó rechazado.

    No es q/m: BH rechaza hasta el mayor k con p_(k) ≤ (k/m)·q, así que el umbral depende de cuánta
    señal haya esa semana. NaN si no hubo ningún rechazo. Es la cifra que hay que reportar junto al
    conteo, porque dice qué tan fuerte tuvo que ser la anomalía para entrar en el top-20.
    """
    values = np.asarray(pvalues, dtype=float)
    values = values[np.isfinite(values)]
    rechazos = benjamini_hochberg(values, q=q)
    if not rechazos.any():
        return float("nan")
    return float(values[rechazos].max())
