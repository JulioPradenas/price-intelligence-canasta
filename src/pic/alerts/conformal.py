"""p-values conformales causales por serie, con calibración pooled.

La idea: un precio es anómalo si su perturbación es grande comparada con las perturbaciones de la misma
serie en el pasado. El p-value conformal mide eso sin suponer normalidad:

    p_t = (1 + #{s_j >= perturbación_t : j en la calibración}) / (1 + |calibración|)

Bajo H0 (la perturbación de hoy viene de la misma distribución que las del pasado) el p-value es
uniforme, así que se puede meter directo en Benjamini-Hochberg.

**Por qué la calibración no es solo la propia serie.** Con una ventana de 104 semanas el p-value más
chico alcanzable es 1/105 = 0,0095. Con 1.614 series, BH a q = 0,10 exige que el menor p-value sea
≤ 0,10/1614 = 6,2e-5, o sea 150 veces por debajo de ese piso: nunca habría ni una sola alerta. La
resolución de un p-value conformal está acotada por el tamaño de su conjunto de calibración, y 104
puntos no alcanzan para un test de multiplicidad sobre miles de series.

Se usa entonces calibración **pooled**: la perturbación de cada serie se compara contra las
perturbaciones de todas las series en la misma semana (o en una ventana de semanas recientes), lo que da
conjuntos de calibración de decenas de miles de puntos y resolución de 1e-5. Como las perturbaciones se
estandarizan por serie (ver `estandarizar`), son comparables entre productos de volatilidad muy distinta.

La calibración es estrictamente causal: solo usa semanas anteriores a `t`.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

MIN_CALIBRATION = 500
DEFAULT_WINDOW = 52
# Piso de la escala. La mediana móvil de |Δlog| puede ser 0 (o casi) en series con precios planos:
# 21 series tienen más de la mitad de las semanas sin cambio. Sin piso, dividir por esa escala da
# desvíos de miles y degrada la calibración pooled. 0,002 es 0,2 % de cambio semanal, por debajo del
# cual la serie se considera plana y cualquier movimiento se mide contra ese mínimo.
MIN_ESCALA = 0.002


@dataclass(frozen=True)
class ConformalResult:
    """p-values y la perturbación que los originó, alineados con el índice de entrada."""

    pvalues: np.ndarray
    estandarizado: np.ndarray


def estandarizar(perturbacion: pd.Series, grupo: pd.Series, semanas: pd.Series) -> pd.Series:
    """Divide la perturbación por su escala histórica por serie (desviación absoluta mediana).

    Sin esto, un producto de precio errático genera más alertas solo por ser volátil, que es la
    definición de alerta inútil. La escala se estima con una mediana móvil expandida, que no usa el
    futuro, y se acota por abajo en `MIN_ESCALA` para que una serie plana no produzca desvíos infinitos.
    """
    frame = pd.DataFrame({"x": perturbacion, "grupo": grupo, "semana": semanas}).sort_values("semana")
    escala = frame.groupby("grupo")["x"].transform(lambda s: s.abs().expanding().median().shift(1))
    escala = escala.clip(lower=MIN_ESCALA)
    return (frame["x"] / escala).reindex(perturbacion.index)


def conformal_pvalues(
    estandarizado: pd.Series,
    semanas: pd.Series,
    window: int = DEFAULT_WINDOW,
    min_calibration: int = MIN_CALIBRATION,
) -> pd.Series:
    """p-value conformal de cada observación contra la pooled de las `window` semanas anteriores.

    Devuelve NaN donde no hay calibración suficiente. La comparación incluye el punto en el numerador
    (`1 +`) pero nunca en el conjunto de calibración, que es lo que mantiene el test válido.
    """
    data = pd.DataFrame({"x": estandarizado.to_numpy(dtype=float), "semana": semanas.to_numpy()})
    pvalues = np.full(len(data), np.nan)
    semanas_ordenadas = np.sort(data["semana"].unique())

    for semana in semanas_ordenadas:
        posicion = np.searchsorted(semanas_ordenadas, semana)
        desde = max(0, posicion - window)
        previas = semanas_ordenadas[desde:posicion]
        if len(previas) == 0:
            continue
        calibracion = data.loc[data["semana"].isin(previas), "x"].to_numpy()
        calibracion = calibracion[np.isfinite(calibracion)]
        if len(calibracion) < min_calibration:
            continue
        actual = data["semana"] == semana
        valores = data.loc[actual, "x"].to_numpy()
        finitos = np.isfinite(valores)
        pvalues[actual.to_numpy().nonzero()[0][finitos]] = (
            1.0 + np.sum(calibracion[None, :] >= valores[finitos][:, None], axis=1)
        ) / (len(calibracion) + 1.0)
    return pd.Series(pvalues, index=estandarizado.index)


def perturbacion_log(panel: pd.DataFrame, columna: str = "log_precio", grupo: str = "serie_id") -> pd.Series:
    """Cambio semanal del log precio: Δlog = log(p_t) − log(p_{t−1}) dentro de cada serie."""
    ordenado = panel.sort_values([grupo, "semana_inicio"])
    return ordenado.groupby(grupo)[columna].diff().reindex(panel.index)


def residual_estacional(panel: pd.DataFrame, columna: str = "log_precio", grupo: str = "serie_id") -> pd.Series:
    """Perturbación que descuenta la estacionalidad semanal: Δlog menos la mediana de esa semana ISO.

    Las alzas de fiestas patrias o Navidad son predecibles y no deben tratarse como anomalías. La
    mediana por semana ISO se calcula sobre todo el panel, que es información disponible en cualquier
    corte (es un patrón, no un dato futuro de la serie).
    """
    diferencia = perturbacion_log(panel, columna=columna, grupo=grupo)
    semana_iso = panel.groupby(grupo)["semana_inicio"].transform(lambda s: s.dt.isocalendar().week.astype(int))
    patron = diferencia.groupby(semana_iso).transform("median")
    return diferencia - patron


def frequency_table(pvalues: pd.Series) -> pd.DataFrame:
    """Distribución de los p-values por tramo, para verificar que no estén pegados al piso."""
    finitos = pvalues.dropna()
    tramos = [0, 1e-4, 1e-3, 0.01, 0.05, 0.10, 0.25, 0.50, 1.0]
    conteo, _ = np.histogram(finitos, bins=tramos)
    return pd.DataFrame(
        {
            "desde": tramos[:-1],
            "hasta": tramos[1:],
            "observaciones": conteo,
            "fraccion": conteo / max(len(finitos), 1),
        }
    )
