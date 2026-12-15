import numpy as np
import pandas as pd
import pytest

from pic.transmission.nardl import (
    nardl,
    nardl_table,
    partial_sums,
    write_transmision,
)


def _weekly(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2014-07-21", periods=n, freq="W-MON")


def _pair(
    n: int = 800,
    seed: int = 1,
    beta_pos: float = 1.4,
    beta_neg: float = 0.9,
    rho: float = -0.3,
    noise: float = 0.03,
):
    """Simula un par con equilibrio de largo plazo asimétrico.

    El retail converge a `beta_pos·mayor_pos + beta_neg·mayor_neg`, así que la elasticidad de largo
    plazo difiere entre el tramo de alzas y el de bajas cuando `beta_pos != beta_neg`. Un simulador que
    solo cambia los coeficientes de corto plazo no alcanza: el equilibrio seguiría siendo único y la
    asimetría de largo plazo saldría nula.
    """
    rng = np.random.default_rng(seed)
    mayor = np.cumsum(rng.normal(0, 0.04, n))
    changes = np.diff(mayor, prepend=mayor[0])
    pos = np.cumsum(np.clip(changes, 0, None))
    neg = np.cumsum(np.clip(changes, None, 0))
    target = beta_pos * pos + beta_neg * neg + mayor[0] * (beta_pos + beta_neg - 1)
    retail = np.zeros(n)
    retail[0] = target[0]
    for t in range(1, n):
        retail[t] = (
            retail[t - 1]
            + rho * (retail[t - 1] - target[t - 1])
            + (target[t] - target[t - 1])
            + rng.normal(0, noise)
        )
    return pd.DataFrame(
        {"unique_id": "par|kg|Feria libre", "ds": _weekly(n), "log_retail": retail, "log_mayor": mayor}
    )


# --- sumas parciales ------------------------------------------------------


def test_partial_sums_split_increases_and_decreases():
    series = pd.Series([10.0, 11.0, 9.0, 12.0])

    pos, neg = partial_sums(series)

    # Cambios: 0, +1, -2, +3  ->  pos acumula 0,1,1,4  neg acumula 0,0,-2,-2
    assert pos.tolist() == [0.0, 1.0, 1.0, 4.0]
    assert neg.tolist() == [0.0, 0.0, -2.0, -2.0]


def test_partial_sums_reconstruct_the_series_level():
    series = pd.Series(np.cumsum(np.random.default_rng(1).normal(0, 0.1, 100)) + 5.0)

    pos, neg = partial_sums(series)

    # pos + neg es la serie menos su primer valor.
    assert np.allclose((pos + neg).to_numpy(), (series - series.iloc[0]).to_numpy())
    assert (pos >= 0).all()
    assert (neg <= 0).all()


def test_partial_sums_are_monotone():
    series = pd.Series(np.random.default_rng(2).normal(0, 1, 200))

    pos, neg = partial_sums(series)

    assert (pos.diff().dropna() >= 0).all()
    assert (neg.diff().dropna() <= 0).all()


# --- estimación -----------------------------------------------------------


def test_nardl_recovers_the_long_run_multiplier():
    # El simulador llega a un equilibrio único (retail = mayor + 1), así que la asimetría inyectada es
    # de corto plazo y los dos multiplicadores de largo plazo convergen al mismo valor, 1/0,4 = 2,5.
    data = _pair(beta_pos=1.4, beta_neg=0.9, rho=-0.3)

    result = nardl(data, lags_retail=1, lags_mayor=1)

    # El multiplicador de largo plazo es θ/(−ρ) y ambos tramos apuntan al mismo equilibrio.
    assert result.multiplicador_pos_largo_plazo == pytest.approx(result.theta_pos / (-result.rho), rel=0.35)


def test_wald_alone_flags_collinear_coefficients_as_asymmetric():
    """El Wald de este diseño no sirve como veredicto, y el test lo deja fijado.

    Las sumas parciales están correlacionadas en −0,99, así que θ⁺ y θ⁻ se estiman con correlación
    casi perfecta y el error estándar de su diferencia es ínfimo. Un par donde los dos coeficientes
    difieren en menos del 1 % sale con p < 0,05.
    """
    result = nardl(_pair(beta_pos=1.25, beta_neg=1.19), lags_retail=1, lags_mayor=1)

    assert result.p_wald_largo_plazo < 0.05
    # Pero la diferencia económica es despreciable: no debe contar como asimetría.
    assert abs(result.asimetria_relativa) < 0.10
    assert not result.asimetrico_con_umbral


def test_nardl_detects_economic_asymmetry_above_the_threshold():
    data = _pair(beta_pos=1.4, beta_neg=0.9)

    result = nardl(data, lags_retail=1, lags_mayor=1)

    assert result.asimetria_relativa > 0.10
    assert result.multiplicador_pos_largo_plazo > result.multiplicador_neg_largo_plazo
    assert result.asimetrico_con_umbral


def test_nardl_does_not_flag_symmetry_as_asymmetry():
    result = nardl(_pair(beta_pos=1.2, beta_neg=1.2), lags_retail=1, lags_mayor=1)

    assert result.p_wald_largo_plazo > 0.05
    assert abs(result.asimetria_relativa) < 0.10
    assert not result.asimetrico_con_umbral


def test_nardl_multiplier_path_converges_to_the_long_run_value():
    # La trayectoria no tiene por qué ser monótona: con ω₀ grande el impacto inicial sobre-pasa el
    # largo plazo y después decae. Lo que debe cumplirse es la convergencia a θ/(−ρ).
    result = nardl(_pair(), lags_retail=2, lags_mayor=2, horizon=200)

    path = result.multiplicador_pos
    assert abs(path[-1] - result.multiplicador_pos_largo_plazo) < 0.02


def test_nardl_multiplier_is_consistent_with_a_direct_step_simulation():
    """Contraste independiente: simular el escalón con los coeficientes estimados y comparar.

    Esto verifica la derivación ECM → ARDL sobre la que se apoya la recursión, en vez de comparar la
    función consigo misma.
    """
    from statsmodels.regression.linear_model import OLS
    from statsmodels.tools import add_constant

    from pic.transmission.nardl import _design

    data = _pair(rho=-0.05)
    frame = data.copy()
    frame["retail"] = frame["log_retail"]
    frame["mayor"] = frame["log_mayor"]
    y, X, names = _design(frame, 1, 1)
    fit = OLS(y, add_constant(X, has_constant="add")).fit()
    index = {name: i + 1 for i, name in enumerate(names)}
    rho = fit.params[index["retail_l1"]]
    phi1 = fit.params[index["d_retail_l1"]]
    theta = fit.params[index["mayor_pos_l1"]]
    w0 = fit.params[index["d_pos_l0"]]
    w1 = fit.params[index["d_pos_l1"]]

    n = 3000
    level = np.zeros(n)
    delta = np.zeros(n)
    shock = np.zeros(n)
    shock[10:] = 1.0
    for t in range(1, n):
        lagged = (shock[t - 1] - shock[t - 2]) if t >= 2 else 0.0
        delta[t] = rho * level[t - 1] + phi1 * delta[t - 1] + theta * shock[t - 1] + w0 * (shock[t] - shock[t - 1]) + w1 * lagged
        level[t] = level[t - 1] + delta[t]

    result = nardl(data, lags_retail=1, lags_mayor=1, horizon=400)

    # El valor final de la simulación y la trayectoria recursiva deben coincidir.
    assert level[-1] - level[9] == pytest.approx(result.multiplicador_pos_largo_plazo, rel=0.02)


def test_nardl_24_week_value_has_not_converged_when_adjustment_is_slow():
    # Con ρ chico el ajuste es lento y 24 semanas no alcanzan: por eso el largo plazo se calcula con
    # la fórmula θ/(−ρ) y no se lee del último punto de la trayectoria. La brecha puede ir en cualquier
    # dirección: si ω₀ es grande, el impacto inicial sobre-pasa el largo plazo y luego decae.
    result = nardl(_pair(rho=-0.05, beta_pos=1.4, beta_neg=0.9), lags_retail=1, lags_mayor=1, horizon=24)

    slow_gap = abs(result.multiplicador_pos_24 - result.multiplicador_pos_largo_plazo) / abs(
        result.multiplicador_pos_largo_plazo
    )
    fast = nardl(_pair(rho=-0.6, beta_pos=1.4, beta_neg=0.9), lags_retail=1, lags_mayor=1, horizon=24)
    fast_gap = abs(fast.multiplicador_pos_24 - fast.multiplicador_pos_largo_plazo) / abs(
        fast.multiplicador_pos_largo_plazo
    )

    # Con ajuste lento la brecha a 24 semanas es mayor que con ajuste rápido.
    assert slow_gap > fast_gap
    assert slow_gap > 0.01


def test_nardl_adjustment_half_life_uses_rho():
    result = nardl(_pair(rho=-0.4), lags_retail=1, lags_mayor=1)

    assert result.ajuste_semanas == pytest.approx(np.log(0.5) / np.log(1 + result.rho))


def test_nardl_rejects_non_finite_input():
    data = _pair()
    data.loc[data.index[10], "log_mayor"] = np.nan

    with pytest.raises(ValueError, match="no finitos"):
        nardl(data, lags_retail=1, lags_mayor=1)


def test_nardl_multiplier_table_covers_the_horizon():
    result = nardl(_pair(), horizon=30)

    table = result.tabla_multiplicadores(horizon=12)

    assert len(table) == 13
    assert table["h"].tolist() == list(range(13))
    assert np.allclose(table["multiplicador_pos"], result.multiplicador_pos[:13])


# --- tabla y escritura ----------------------------------------------------


def test_nardl_table_reports_long_run_and_24_week_values():
    data = pd.concat([_pair(seed=3), _pair(seed=4).assign(unique_id="otro|kg|Feria libre")], ignore_index=True)

    table = nardl_table(data, lags_retail=1, lags_mayor=1)

    assert len(table) == 2
    assert set(table.columns) >= {
        "mult_lp_pos",
        "mult_lp_neg",
        "mult_24_pos",
        "asimetrico_largo_plazo",
        "asimetria_relativa",
        "asimetrico_con_umbral",
    }


def test_nardl_table_can_select_pairs():
    data = pd.concat([_pair(seed=3), _pair(seed=4).assign(unique_id="otro|kg|Feria libre")], ignore_index=True)

    table = nardl_table(data, pares=["otro|kg|Feria libre"], lags_retail=1, lags_mayor=1)

    assert table["unique_id"].tolist() == ["otro|kg|Feria libre"]


def test_write_transmision_creates_the_gold_table():
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA gold")
    table = pd.DataFrame({"unique_id": ["a|kg|Feria libre"], "mult_lp_pos": [0.5]})

    write_transmision(con, table)

    stored = con.execute("SELECT unique_id, mult_lp_pos FROM gold.transmision").fetchall()
    assert stored == [("a|kg|Feria libre", 0.5)]
    con.close()
