import numpy as np
import pandas as pd
import pytest

from pic.transmission.cointegration import (
    cointegrated_pairs,
    cointegration_table,
    cointegration_test,
    engle_granger,
    johansen,
    persistence_table,
    summarize,
    variance_ratio,
)


def _weekly(n: int = 400) -> pd.DatetimeIndex:
    return pd.date_range("2014-07-21", periods=n, freq="W-MON")


def _random_walk(n: int, seed: int) -> np.ndarray:
    return np.cumsum(np.random.default_rng(seed).normal(0, 0.05, n))


def _cointegrated_pair(n: int = 400, seed: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Un factor común I(1): ambas series son I(1) y su diferencia es estacionaria."""
    common = _random_walk(n, seed)
    rng = np.random.default_rng(seed + 100)
    return common + rng.normal(0, 0.02, n), common + rng.normal(0, 0.02, n)


def _frame(pairs: dict[str, tuple[np.ndarray, np.ndarray]], n: int = 400) -> pd.DataFrame:
    dates = _weekly(n)
    pieces = []
    for unique_id, (retail, mayor) in pairs.items():
        pieces.append(
            pd.DataFrame({"unique_id": unique_id, "ds": dates, "log_retail": retail, "log_mayor": mayor})
        )
    return pd.concat(pieces, ignore_index=True)


# --- Engle-Granger y Johansen ---------------------------------------------


def test_engle_granger_detects_a_cointegrated_pair():
    retail, mayor = _cointegrated_pair()

    _, pvalue, rechaza = engle_granger(pd.Series(retail), pd.Series(mayor))

    assert rechaza
    assert pvalue < 0.05


def test_engle_granger_does_not_reject_two_independent_walks():
    # Dos paseos independientes no comparten tendencia estocástica: no hay cointegración.
    retail = _random_walk(400, 11)
    mayor = _random_walk(400, 12)

    _, pvalue, rechaza = engle_granger(pd.Series(retail), pd.Series(mayor))

    assert not rechaza
    assert pvalue > 0.05


def test_johansen_detects_one_cointegrating_vector():
    retail, mayor = _cointegrated_pair()

    trace, crit, rechaza, rango = johansen(pd.Series(retail), pd.Series(mayor))

    assert rechaza
    assert rango == 1
    assert trace > crit


def test_johansen_does_not_reject_two_independent_walks():
    retail = _random_walk(400, 21)
    mayor = _random_walk(400, 22)

    _, _, rechaza, rango = johansen(pd.Series(retail), pd.Series(mayor))

    assert not rechaza
    assert rango == 0


def test_cointegration_test_reports_both_approaches():
    retail, mayor = _cointegrated_pair()

    result = cointegration_test(pd.Series(retail), pd.Series(mayor))

    assert result.n == 400
    assert result.eg_rechaza
    assert result.johansen_rechaza
    assert result.rango == 1


def test_cointegration_test_rejects_series_too_short():
    with pytest.raises(ValueError, match="al menos 60"):
        cointegration_test(pd.Series(_random_walk(40, 1)), pd.Series(_random_walk(40, 2)))


def test_cointegration_test_rejects_mismatched_lengths():
    with pytest.raises(ValueError, match="mismo largo"):
        cointegration_test(pd.Series(_random_walk(400, 1)), pd.Series(_random_walk(300, 2)))


def test_cointegration_test_ignores_non_finite_values():
    retail, mayor = _cointegrated_pair()
    retail = np.r_[retail, np.nan, np.inf]

    result = cointegration_test(pd.Series(retail), pd.Series(mayor))

    # Los valores no finitos se descartan en la serie larga y ambas quedan con 400 puntos.
    assert result.n == 400


# --- tabla y resumen ------------------------------------------------------


def test_cointegration_table_is_one_row_per_pair_sorted_by_evidence():
    retail_a, mayor_a = _cointegrated_pair(seed=5)
    table_data = _frame(
        {
            "cointegrado|kg|Feria libre": (retail_a, mayor_a),
            "independiente|kg|Feria libre": (_random_walk(400, 31), _random_walk(400, 32)),
        }
    )

    table = cointegration_table(table_data)

    assert len(table) == 2
    # El par con evidencia queda primero.
    assert table["unique_id"].iloc[0] == "cointegrado|kg|Feria libre"
    assert set(table.columns) >= {"n", "eg_stat", "eg_pvalue", "eg_rechaza", "johansen_rechaza", "rango"}


def test_cointegrated_pairs_requires_both_tests():
    retail, mayor = _cointegrated_pair(seed=5)
    data = _frame(
        {
            "cointegrado|kg|Feria libre": (retail, mayor),
            "independiente|kg|Feria libre": (_random_walk(400, 31), _random_walk(400, 32)),
        }
    )

    table = cointegration_table(data)

    assert cointegrated_pairs(table) == ["cointegrado|kg|Feria libre"]


def test_summarize_counts_each_combination():
    table = pd.DataFrame(
        {
            "unique_id": ["a", "b", "c", "d"],
            "eg_rechaza": [True, True, False, False],
            "johansen_rechaza": [True, False, True, False],
        }
    )

    summary = summarize(table)

    assert summary == {
        "pares": 4,
        "eg_rechaza": 2,
        "johansen_rechaza": 2,
        "ambos": 1,
        "solo_eg": 1,
        "solo_johansen": 1,
    }


# --- persistencia ---------------------------------------------------------


def test_variance_ratio_grows_with_persistence():
    rng = np.random.default_rng(3)
    stationary = pd.Series(rng.normal(0, 1, 300))
    walk = pd.Series(_random_walk(300, 4))

    assert variance_ratio(walk) > 5 * variance_ratio(stationary)


def test_variance_ratio_of_white_noise_matches_the_theoretical_reference():
    # Ruido blanco: sd(nivel) = sigma y sd(diferencia) = sigma * sqrt(2), así que el ratio tiende a 1/sqrt(2).
    stationary = pd.Series(np.random.default_rng(6).normal(0, 1, 2000))

    assert variance_ratio(stationary) == pytest.approx(1 / np.sqrt(2), abs=0.05)


def test_persistence_table_includes_the_random_walk_reference():
    retail, mayor = _cointegrated_pair(n=200)

    table = persistence_table(_frame({"par|kg|Feria libre": (retail, mayor)}, n=200))

    row = table.iloc[0]
    assert row["vr_paseo_aleatorio"] == pytest.approx(np.sqrt(200 / 3))
    # En un par cointegrado el spread revierte, así que su ratio es menor que el de los niveles.
    assert row["vr_spread"] < row["vr_retail"]
