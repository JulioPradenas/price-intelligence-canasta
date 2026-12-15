"""ECM asimétrico de transmisión de precios ("rockets and feathers").

El spread de largo plazo es `ect = log_retail - log_mayor` (residuo de la regresión estática). Se parte
en dos según el signo:

    ect_arriba = max(ect, 0)   # el retail está caro respecto del mayorista: debería bajar
    ect_abajo  = min(ect, 0)   # el retail está barato respecto del mayorista: debería subir

y se estima

    Δlog_retail_t = a + b_arriba·ect_arriba_{t-1} + b_abajo·ect_abajo_{t-1}
                      + Σ c_i·Δlog_mayor_{t-i}^+ + Σ d_i·Δlog_mayor_{t-i}^-
                      + Σ e_i·Δlog_retail_{t-i} + ε_t

con `b_arriba` y `b_abajo` negativos si hay corrección de error. La lectura de la asimetría es la
siguiente, y es fácil de invertir:

- La velocidad con que el retail **baja** es |b_arriba|.
- La velocidad con que el retail **sube** es |b_abajo|.
- "Cohetes y plumas" es que suba más rápido de lo que baja: |b_abajo| > |b_arriba|, o sea vida media
  de la subida menor que la de la bajada.

Por eso los nombres del resultado hablan de sube/baja y no de signos del ECT: con el ECT partido, el
signo del coeficiente no indica la dirección del movimiento del precio.

Los errores estándar son HAC (Newey-West) porque la serie tiene autocorrelación y estacionalidad; sin
corregirla el Wald de simetría daría p-valores demasiado optimistas.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.regression.linear_model import OLS
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.tools import add_constant

# Rezagos máximos de las diferencias; se elige por AIC entre 1 y MAX_LAGS.
MAX_LAGS = 4
# HAC: banda de Newey-West. Un año de semanas cubre la autocorrelación estacional.
HAC_LAGS = 52
ALPHA = 0.05


@dataclass(frozen=True)
class ECMResult:
    """Resultado del ECM asimétrico sobre un par."""

    unique_id: str
    n: int
    lags: int
    alpha_largo_plazo: float
    beta_largo_plazo: float
    b_arriba: float
    b_abajo: float
    p_arriba: float
    p_abajo: float
    wald_simetria: float
    p_wald: float
    asimetrico: bool
    vida_media_sube: float
    vida_media_baja: float
    vida_media: float
    lb_pvalue: float
    r2: float

    @property
    def corrige_ambos_tramos(self) -> bool:
        """True si los dos tramos corrigen hacia el equilibrio (coeficientes negativos).

        Un coeficiente positivo en `ect_arriba` significa que el retail sigue subiendo cuando ya está
        caro respecto del mayorista: eso no es corrección de error sino divergencia. Cuando pasa, la
        relación estática de largo plazo no describe un equilibrio estable para ese par y la asimetría
        estimada no se puede interpretar como transmisión.
        """
        return self.b_arriba < 0 and self.b_abajo < 0

    @property
    def cohetes_y_plumas(self) -> bool:
        """True si el retail sube más rápido de lo que baja."""
        return self.asimetrico and abs(self.b_abajo) > abs(self.b_arriba)

    @property
    def direccion(self) -> str:
        """Lectura en palabras de la asimetría, para la tabla de resultados."""
        if not self.asimetrico:
            return "simetrico"
        if self.cohetes_y_plumas:
            return "sube mas rapido (cohetes y plumas)"
        return "baja mas rapido (plumas y cohetes)"

    def as_row(self) -> dict:
        return {
            "unique_id": self.unique_id,
            "n": self.n,
            "lags": self.lags,
            "beta_largo_plazo": self.beta_largo_plazo,
            "b_arriba": self.b_arriba,
            "b_abajo": self.b_abajo,
            "p_wald": self.p_wald,
            "asimetrico": self.asimetrico,
            "corrige_ambos_tramos": self.corrige_ambos_tramos,
            "cohetes_y_plumas": self.cohetes_y_plumas,
            "direccion": self.direccion,
            "vida_media_sube": self.vida_media_sube,
            "vida_media_baja": self.vida_media_baja,
            "vida_media": self.vida_media,
            "lb_pvalue": self.lb_pvalue,
            "r2": self.r2,
        }


def _require_finite(frame: pd.DataFrame) -> None:
    """Falla temprano y con un mensaje útil si la serie trae valores no finitos.

    Sin esto, una serie que explota numéricamente llega a la covarianza HAC como NaN y statsmodels
    responde con "dimensions that are asymptotically non-normal", que no dice nada del problema real.
    """
    for column in ("log_retail", "log_mayor"):
        values = frame[column].to_numpy(dtype=float)
        if not np.isfinite(values).all():
            raise ValueError(f"la serie {column} tiene valores no finitos; revisa la construcción del par")


def cointegrating_relation(retail: pd.Series, mayor: pd.Series) -> tuple[float, float]:
    """Regresión estática de largo plazo: log_retail = a + b·log_mayor + u. Devuelve (a, b)."""
    y = pd.Series(retail).astype(float).to_numpy()
    x = pd.Series(mayor).astype(float).to_numpy()
    fit = OLS(y, add_constant(x, has_constant="add")).fit()
    return float(fit.params[0]), float(fit.params[1])


def split_ect(spread: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Parte el spread en el tramo en que el retail está caro (arriba) y barato (abajo)."""
    values = pd.Series(spread).astype(float)
    return values.clip(lower=0), values.clip(upper=0)


def _design(ordered: pd.DataFrame, lags: int) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Devuelve (y, X, nombres) del ECM con rezagos 1..lags de las diferencias."""
    d_retail = ordered["log_retail"].diff()
    d_mayor = ordered["log_mayor"].diff()
    ect_arriba, ect_abajo = split_ect(ordered["ect"])

    columns = {"ect_arriba": ect_arriba.shift(1), "ect_abajo": ect_abajo.shift(1)}
    for lag in range(1, lags + 1):
        columns[f"d_mayor_pos_l{lag}"] = d_mayor.clip(lower=0).shift(lag)
        columns[f"d_mayor_neg_l{lag}"] = d_mayor.clip(upper=0).shift(lag)
        columns[f"d_retail_l{lag}"] = d_retail.shift(lag)

    frame = pd.DataFrame(columns)
    data = pd.concat([d_retail.rename("y"), frame], axis=1).dropna()
    return data["y"].to_numpy(), data[frame.columns].to_numpy(), list(frame.columns)


def select_lags(ordered: pd.DataFrame, max_lags: int = MAX_LAGS) -> int:
    """Elige los rezagos por AIC entre 1 y `max_lags`, usando el criterio de la regresión OLS simple."""
    with_ect = ordered.copy()
    alpha, beta = cointegrating_relation(with_ect["log_retail"], with_ect["log_mayor"])
    with_ect["ect"] = with_ect["log_retail"] - (alpha + beta * with_ect["log_mayor"])

    best_lags, best_aic = 1, np.inf
    for lags in range(1, max_lags + 1):
        y, X, _ = _design(with_ect, lags)
        fit = OLS(y, add_constant(X, has_constant="add")).fit()
        if fit.aic < best_aic:
            best_lags, best_aic = lags, fit.aic
    return best_lags


def _wald_symmetry(fit, names: list[str]) -> tuple[float, float]:
    """Wald de H0: b_arriba = b_abajo."""
    index = {name: i + 1 for i, name in enumerate(names)}  # +1 por la constante
    restriction = np.zeros(len(fit.params))
    restriction[index["ect_arriba"]] = 1
    restriction[index["ect_abajo"]] = -1
    test = fit.wald_test(restriction, scalar=True)
    return float(test.statistic), float(test.pvalue)


def half_life(beta: float) -> float:
    """Semanas para cerrar la mitad de una desviación: ln(0,5)/ln(1+beta).

    `beta` es el coeficiente del ECT, negativo si hay corrección de error. Fuera de (-1, 0) el ajuste
    no está definido (no revierte o sobre-corrige) y se reporta infinito.
    """
    phi = 1 + beta
    if phi <= 0 or phi >= 1:
        return float("inf")
    return float(np.log(0.5) / np.log(phi))


def ec_model(ordered: pd.DataFrame, lags: int | None = None, hac_lags: int = HAC_LAGS) -> ECMResult:
    """Estima el ECM asimétrico de un par ya con columnas `log_retail`, `log_mayor` y `ds`."""
    frame = ordered.sort_values("ds").reset_index(drop=True).copy()
    _require_finite(frame)
    alpha, beta = cointegrating_relation(frame["log_retail"], frame["log_mayor"])
    frame["ect"] = frame["log_retail"] - (alpha + beta * frame["log_mayor"])

    chosen = select_lags(frame) if lags is None else lags
    y, X, names = _design(frame, chosen)
    fit = OLS(y, add_constant(X, has_constant="add")).fit(cov_type="HAC", cov_kwds={"maxlags": hac_lags})

    index = {name: i + 1 for i, name in enumerate(names)}
    b_arriba = float(fit.params[index["ect_arriba"]])
    b_abajo = float(fit.params[index["ect_abajo"]])
    wald_stat, wald_p = _wald_symmetry(fit, names)

    return ECMResult(
        unique_id=str(frame["unique_id"].iloc[0]),
        n=len(y),
        lags=chosen,
        alpha_largo_plazo=alpha,
        beta_largo_plazo=beta,
        b_arriba=b_arriba,
        b_abajo=b_abajo,
        p_arriba=float(fit.pvalues[index["ect_arriba"]]),
        p_abajo=float(fit.pvalues[index["ect_abajo"]]),
        wald_simetria=wald_stat,
        p_wald=wald_p,
        asimetrico=bool(wald_p < ALPHA),
        vida_media_sube=half_life(b_abajo),
        vida_media_baja=half_life(b_arriba),
        vida_media=half_life((b_arriba + b_abajo) / 2),
        lb_pvalue=float(acorr_ljungbox(fit.resid, lags=[min(12, len(y) // 5)], return_df=True)["lb_pvalue"].iloc[0]),
        r2=float(fit.rsquared),
    )


def ecm_table(data: pd.DataFrame, lags: int | None = None) -> pd.DataFrame:
    """Una fila por par, ordenada por evidencia de asimetría."""
    rows = [ec_model(part, lags).as_row() for _, part in data.groupby("unique_id", sort=True)]
    table = pd.DataFrame(rows)
    return table.sort_values(["asimetrico", "p_wald"], ascending=[False, True]).reset_index(drop=True)


def summarize(table: pd.DataFrame) -> dict:
    """Conteos para la tabla de resultados del plan."""
    valida = table[table["corrige_ambos_tramos"]]
    return {
        "pares": len(table),
        "corrigen_ambos_tramos": int(table["corrige_ambos_tramos"].sum()),
        "asimetricos": int(valida["asimetrico"].sum()),
        "cohetes_y_plumas": int(valida["cohetes_y_plumas"].sum()),
        "plumas_y_cohetes": int((valida["asimetrico"] & ~valida["cohetes_y_plumas"]).sum()),
        "vida_media_mediana": float(valida["vida_media"].replace([np.inf, -np.inf], np.nan).median()),
    }
