"""NARDL propio: sumas parciales y multiplicadores dinámicos.

ADVERTENCIA METODOLÓGICA, LEER ANTES DE USAR EL WALD.

En este diseño θ⁺ y θ⁻ son casi colineales: las sumas parciales `mayor_pos` y `mayor_neg` están
correlacionadas en −0,99 y, al entrar ambas en niveles, la correlación entre los dos coeficientes
estimados es de 0,99994. La consecuencia es que el error estándar de la diferencia θ⁺ − θ⁻ es del orden
de 0,0005 mientras los errores estándar individuales son del orden de 0,035: un factor de 70. El test de
Wald, por lo tanto, declara "asimétrico" (p < 0,001) un par en el que θ⁺ y θ⁻ difieren en 0,002 sobre
0,31, es decir un 0,9 %, lo que no tiene contenido económico.

Por eso el contraste de largo plazo NO se usa como veredicto. Se reporta la diferencia relativa entre los
multiplicadores de largo plazo, `asimetria_relativa`, y se exige un umbral económico (10 %) además de la
significancia. `p_wald_largo_plazo` se conserva para trazabilidad, pero un valor chico en este diseño no
es evidencia de asimetría.


El ECM asimétrico del día 4 separa el error de equilibrio por signo. El NARDL de Shin, Yu y Greenwood-Nimmo
hace algo distinto y complementario: separa también el **shock** del mayorista en sus tramos acumulados.

    mayor_pos_t = Σ_{j=1..t} max(Δlog_mayor_j, 0)
    mayor_neg_t = Σ_{j=1..t} min(Δlog_mayor_j, 0)

Con esas dos series se estima en forma de corrección de error:

    Δretail_t = c + ρ·retail_{t-1} + θ⁺·mayor_pos_{t-1} + θ⁻·mayor_neg_{t-1}
                  + Σ_i φ_i·Δretail_{t-i}
                  + Σ_j (ω_j⁺·Δmayor_pos_{t-j} + ω_j⁻·Δmayor_neg_{t-j}) + ε_t

La forma de multiplicadores dinámicos es lo que se reporta: cuánto se mueve el retail acumuladamente h
semanas después de un alza del mayorista, y cuánto después de una baja. La suma de los ω normalizada por
la velocidad de ajuste da el multiplicador de largo plazo,

    m_h = (Σ_{j=0..h} ω_j) / (1 − Σ φ_i)

y la asimetría de largo plazo es |m∞⁺| frente a |m∞⁻|. Es más informativa que el Wald del día 4 porque
dice no solo si difieren, sino cuánto y en cuántas semanas.

Se implementa a mano, sin la librería `pynardl`, porque el requisito es explícito y porque así los
rezagos y el tratamiento de las sumas parciales quedan auditables.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.regression.linear_model import OLS
from statsmodels.tools import add_constant

HORIZON = 24
ALPHA = 0.05
# Umbral económico: por debajo de 10 % de diferencia entre multiplicadores no se habla de asimetría.
MIN_ASIMETRIA_RELATIVA = 0.10


@dataclass(frozen=True)
class NARDLResult:
    """Resultado del NARDL sobre un par."""

    unique_id: str
    n: int
    lags_retail: int
    lags_mayor: int
    rho: float
    p_rho: float
    theta_pos: float
    theta_neg: float
    p_theta_pos: float
    p_theta_neg: float
    wald_largo_plazo: float
    p_wald_largo_plazo: float
    asimetrico_largo_plazo: bool
    multiplicador_pos: np.ndarray
    multiplicador_neg: np.ndarray

    @property
    def multiplicador_pos_largo_plazo(self) -> float:
        """Multiplicador de largo plazo analítico: θ⁺/(−ρ).

        No se usa el último punto de la trayectoria porque con ρ chico (ajuste lento) 24 semanas no
        alcanzan para converger: en un par con ρ = −0,05 la trayectoria queda hasta un 45 % por debajo
        del valor de largo plazo.
        """
        return _long_run(self.theta_pos, self.rho)

    @property
    def multiplicador_neg_largo_plazo(self) -> float:
        return _long_run(self.theta_neg, self.rho)

    @property
    def asimetria_relativa(self) -> float:
        """Diferencia entre los multiplicadores de largo plazo, relativa al tramo positivo.

        Es la medida con contenido económico: cuánto más transmite un alza que una baja del mayorista,
        en proporción. No depende de la colinealidad que invalida el Wald de este diseño.
        """
        pos = self.multiplicador_pos_largo_plazo
        neg = self.multiplicador_neg_largo_plazo
        if not np.isfinite(pos) or not np.isfinite(neg) or abs(pos) < 1e-12:
            return float("nan")
        return float((pos - neg) / abs(pos))

    @property
    def asimetrico_con_umbral(self) -> bool:
        """Asimetría si el Wald rechaza Y la diferencia relativa supera el 10 %.

        El doble requisito es deliberado: el Wald solo no sirve en este diseño (ver el docstring del
        módulo), y la magnitud sola no distingue una diferencia sistemática de ruido.
        """
        return bool(self.p_wald_largo_plazo < ALPHA and abs(self.asimetria_relativa) >= MIN_ASIMETRIA_RELATIVA)

    @property
    def multiplicador_pos_24(self) -> float:
        """Valor de la trayectoria acumulada a 24 semanas, sin extrapolar a convergencia."""
        return float(self.multiplicador_pos[-1])

    @property
    def multiplicador_neg_24(self) -> float:
        return float(self.multiplicador_neg[-1])

    @property
    def ajuste_semanas(self) -> float:
        """Semanas para cerrar la mitad de una desviación, a partir de rho (ln 0,5 / ln(1+rho))."""
        phi = 1 + self.rho
        if phi <= 0 or phi >= 1:
            return float("inf")
        return float(np.log(0.5) / np.log(phi))

    def tabla_multiplicadores(self, horizon: int | None = None) -> pd.DataFrame:
        """Multiplicadores h = 0..horizon, en columnas, para graficar o escribir a tabla."""
        last = len(self.multiplicador_pos) - 1 if horizon is None else min(horizon, len(self.multiplicador_pos) - 1)
        return pd.DataFrame(
            {
                "h": np.arange(last + 1),
                "multiplicador_pos": self.multiplicador_pos[: last + 1],
                "multiplicador_neg": self.multiplicador_neg[: last + 1],
            }
        )


def partial_sums(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Sumas parciales acumuladas de los cambios positivos y negativos.

    `neg` se acumula como suma de los cambios negativos (no su valor absoluto), así
    `pos + neg` reconstruye la serie menos su punto inicial. Ambas parten de 0.
    """
    changes = pd.Series(series).astype(float).diff().fillna(0.0)
    pos = changes.clip(lower=0).cumsum()
    neg = changes.clip(upper=0).cumsum()
    return pos, neg


def _design(frame: pd.DataFrame, lags_retail: int, lags_mayor: int) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Devuelve (y, X, nombres) en la parametrización de corrección de error del NARDL."""
    d_retail = frame["retail"].diff()
    pos, neg = partial_sums(frame["mayor"])
    d_pos = pos.diff()
    d_neg = neg.diff()

    columns = {
        "retail_l1": frame["retail"].shift(1),
        "mayor_pos_l1": pos.shift(1),
        "mayor_neg_l1": neg.shift(1),
    }
    for lag in range(1, lags_retail + 1):
        columns[f"d_retail_l{lag}"] = d_retail.shift(lag)
    for lag in range(0, lags_mayor + 1):
        columns[f"d_pos_l{lag}"] = d_pos.shift(lag)
        columns[f"d_neg_l{lag}"] = d_neg.shift(lag)

    matrix = pd.DataFrame(columns)
    data = pd.concat([d_retail.rename("y"), matrix], axis=1).dropna()
    return data["y"].to_numpy(), data[matrix.columns].to_numpy(), list(matrix.columns)


def nardl(
    ordered: pd.DataFrame,
    lags_retail: int = 2,
    lags_mayor: int = 2,
    horizon: int = HORIZON,
) -> NARDLResult:
    """Estima el NARDL de un par con columnas `log_retail`, `log_mayor` y `ds`."""
    frame = ordered.sort_values("ds").reset_index(drop=True).copy()
    frame["retail"] = frame["log_retail"]
    frame["mayor"] = frame["log_mayor"]
    _require_finite(frame)

    y, X, names = _design(frame, lags_retail, lags_mayor)
    fit = OLS(y, add_constant(X, has_constant="add")).fit(cov_type="HAC", cov_kwds={"maxlags": 12})

    index = {name: i + 1 for i, name in enumerate(names)}
    rho = float(fit.params[index["retail_l1"]])
    phi = [float(fit.params[index[f"d_retail_l{lag}"]]) for lag in range(1, lags_retail + 1)]
    omega_pos = [float(fit.params[index[f"d_pos_l{lag}"]]) for lag in range(0, lags_mayor + 1)]
    omega_neg = [float(fit.params[index[f"d_neg_l{lag}"]]) for lag in range(0, lags_mayor + 1)]

    pos_mult = _multipliers(omega_pos, phi, float(fit.params[index["mayor_pos_l1"]]), rho, horizon)
    neg_mult = _multipliers(omega_neg, phi, float(fit.params[index["mayor_neg_l1"]]), rho, horizon)
    wald_stat, wald_p = _wald_long_run(fit, names, lags_retail, lags_mayor, phi)

    return NARDLResult(
        unique_id=str(frame["unique_id"].iloc[0]),
        n=len(y),
        lags_retail=lags_retail,
        lags_mayor=lags_mayor,
        rho=rho,
        p_rho=float(fit.pvalues[index["retail_l1"]]),
        theta_pos=float(fit.params[index["mayor_pos_l1"]]),
        theta_neg=float(fit.params[index["mayor_neg_l1"]]),
        p_theta_pos=float(fit.pvalues[index["mayor_pos_l1"]]),
        p_theta_neg=float(fit.pvalues[index["mayor_neg_l1"]]),
        wald_largo_plazo=wald_stat,
        p_wald_largo_plazo=wald_p,
        asimetrico_largo_plazo=bool(wald_p < ALPHA),
        multiplicador_pos=pos_mult,
        multiplicador_neg=neg_mult,
    )


def _long_run(theta: float, rho: float) -> float:
    """Multiplicador de largo plazo θ/(−ρ); NaN si ρ no es negativo."""
    return float(theta / (-rho)) if rho < 0 else float("nan")


def _multipliers(omega: list[float], phi: list[float], theta: float, rho: float, horizon: int) -> np.ndarray:
    """Multiplicador dinámico acumulado hasta `horizon`, por la recursión de impulso-respuesta.

    El ECM se escribe como ARDL en niveles. Con d_mayor_pos como shock:

        Δy_t = ρ·y_{t-1} + Σφ_i·Δy_{t-i} + θ·x_{t-1} + Σω_j·Δx_{t-j}

    y entonces y_t = a_0·y_{t-1} + a_1·y_{t-2} + ... + b_0·x_t + b_1·x_{t-1} + ... con
    a_0 = 1+ρ+φ_1, a_i = φ_{i+1}−φ_i, y b_0 = ω_0, b_1 = ω_1−ω_0+θ, b_j = ω_j−ω_{j−1}.

    La respuesta al impulso se acumula con ψ_h = b_h + Σ a_i·ψ_{h−i}. El valor de largo plazo de esta
    recursión es θ/(−ρ): dividir la suma de ω por (1−Σφ) da un número distinto y equivocado, porque
    omite θ, que es justamente el término que ancla el nivel.
    """
    if rho >= 0 or abs(rho) < 1e-8:
        return np.full(horizon + 1, np.nan)

    a = [1 + rho + (phi[0] if phi else 0.0)]
    a += [(phi[i] - phi[i - 1]) for i in range(1, len(phi))]
    a.append(-phi[-1] if phi else 0.0)

    b = [omega[0]] if omega else [0.0]
    for j in range(1, len(omega)):
        b.append(omega[j] - omega[j - 1] + (theta if j == 1 else 0.0))
    b.append(-omega[-1] if omega else 0.0)

    psi = np.zeros(horizon + 1)
    for h in range(horizon + 1):
        value = b[h] if h < len(b) else 0.0
        for i in range(1, min(len(a), h) + 1):
            value += a[i - 1] * psi[h - i]
        psi[h] = value
    return np.cumsum(psi)


def _wald_long_run(fit, names: list[str], lags_retail: int, lags_mayor: int, phi: list[float]) -> tuple[float, float]:
    """Wald de H0: igual multiplicador de largo plazo para alzas y bajas del mayorista.

    El multiplicador de largo plazo es θ/(−ρ), y ρ es común a los dos tramos, así que contrastar
    θ⁺ = θ⁻ equivale a contrastar los multiplicadores de largo plazo. Es una restricción lineal.
    """
    index = {name: i + 1 for i, name in enumerate(names)}
    restriction = np.zeros(len(fit.params))
    restriction[index["mayor_pos_l1"]] = 1
    restriction[index["mayor_neg_l1"]] = -1
    try:
        test = fit.wald_test(restriction, scalar=True)
        return float(test.statistic), float(test.pvalue)
    except ValueError:
        return float("nan"), float("nan")


def _require_finite(frame: pd.DataFrame) -> None:
    for column in ("retail", "mayor"):
        if not np.isfinite(frame[column].to_numpy(dtype=float)).all():
            raise ValueError(f"la serie {column} tiene valores no finitos")


def nardl_table(data: pd.DataFrame, pares: list[str] | None = None, **kwargs) -> pd.DataFrame:
    """Fila resumen por par: coeficientes, Wald de largo plazo y multiplicadores a 4, 12 y 24 semanas."""
    selected = sorted(pares) if pares else sorted(data["unique_id"].unique())
    rows = []
    for unique_id in selected:
        result = nardl(data[data["unique_id"] == unique_id], **kwargs)
        row = {
            "unique_id": result.unique_id,
            "n": result.n,
            "rho": result.rho,
            "theta_pos": result.theta_pos,
            "theta_neg": result.theta_neg,
            "p_wald_largo_plazo": result.p_wald_largo_plazo,
            "asimetrico_largo_plazo": result.asimetrico_largo_plazo,
            "asimetria_relativa": result.asimetria_relativa,
            "asimetrico_con_umbral": result.asimetrico_con_umbral,
            "ajuste_semanas": result.ajuste_semanas,
            "mult_4_pos": result.multiplicador_pos[4],
            "mult_4_neg": result.multiplicador_neg[4],
            "mult_12_pos": result.multiplicador_pos[12],
            "mult_12_neg": result.multiplicador_neg[12],
            "mult_24_pos": result.multiplicador_pos_24,
            "mult_24_neg": result.multiplicador_neg_24,
            "mult_lp_pos": result.multiplicador_pos_largo_plazo,
            "mult_lp_neg": result.multiplicador_neg_largo_plazo,
        }
        rows.append(row)
    return pd.DataFrame(rows)


def write_transmision(con, table: pd.DataFrame) -> None:
    """Escribe `gold.transmision` con una fila por par."""
    con.register("transmision_df", table)
    con.execute("CREATE SCHEMA IF NOT EXISTS gold")
    con.execute("CREATE OR REPLACE TABLE gold.transmision AS SELECT * FROM transmision_df")
    con.unregister("transmision_df")
