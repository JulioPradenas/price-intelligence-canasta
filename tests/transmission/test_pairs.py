import numpy as np
import pandas as pd
import pytest

from pic.transmission.pairs import Pair, complete_grid, eligible_pairs, pairs_frame
from pic.transmission.unit_root import classify, integration_table, summarize, unit_root

START = pd.Timestamp("2014-07-21")


def _weekly(n: int = 200, start: str = "2014-07-21") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="W-MON")


def _walk(n: int = 200, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 1_000 * np.exp(np.cumsum(rng.normal(0, 0.05, n)))


def _raw(
    producto: str = "Tomate",
    canal: str = "Feria libre",
    n: int = 200,
    unidad_base: str = "kg",
    seed: int = 0,
) -> pd.DataFrame:
    dates = _weekly(n)
    return pd.DataFrame(
        {
            "producto": producto,
            "unidad_base": unidad_base,
            "canal": canal,
            "ds": dates,
            "precio_retail": _walk(n, seed + 1),
            "precio_mayor": _walk(n, seed + 2),
        }
    )


# --- Día 1: pares ---------------------------------------------------------


def test_pair_round_trips_through_unique_id():
    pair = Pair("Tomate", "kg", "Feria libre")

    assert pair.unique_id == "Tomate|kg|Feria libre"
    assert Pair.parse(pair.unique_id) == pair


def test_complete_grid_fills_interior_gaps_and_keeps_both_series():
    raw = _raw(n=10)
    raw = raw.drop(index=[3, 4])

    filled = complete_grid(raw)

    assert len(filled) == 10
    assert filled["es_imputado"].sum() == 2
    assert filled["precio_retail"].notna().all()
    assert filled["precio_mayor"].notna().all()
    # La semana intermedia interpolada queda entre sus vecinas.
    assert filled["precio_retail"].iloc[2] < filled["precio_retail"].iloc[3] < filled["precio_retail"].iloc[5]


def test_complete_grid_drops_leading_weeks_without_retail():
    raw = _raw(n=10)
    trimmed = raw.copy()
    trimmed.loc[0:2, "precio_retail"] = np.nan

    filled = complete_grid(trimmed)

    # Las tres primeras semanas no tienen retail ni forma de interpolarse hacia atrás.
    assert len(filled) == 7
    assert filled["ds"].min() == raw["ds"].iloc[3]


def test_pairs_frame_adds_unique_id_and_logs():
    data = pairs_frame(complete_grid(_raw(n=5)))

    assert data["unique_id"].unique().tolist() == ["Tomate|kg|Feria libre"]
    assert data["log_retail"].iloc[0] == pytest.approx(np.log(data["precio_retail"].iloc[0]))
    assert data["log_mayor"].iloc[0] == pytest.approx(np.log(data["precio_mayor"].iloc[0]))


def test_eligible_pairs_requires_three_years_of_data():
    short = pairs_frame(complete_grid(_raw("Tomate", n=100)))
    long = pairs_frame(complete_grid(_raw("Palta", n=160)))

    pairs = eligible_pairs(pd.concat([short, long]), min_weeks=156, start=START)

    assert pairs == [Pair("Palta", "kg", "Feria libre")]


def test_eligible_pairs_excludes_series_starting_after_the_stable_window():
    late = _raw("Tomate", n=200)
    late["ds"] = _weekly(200, start="2016-01-04")

    pairs = eligible_pairs(pairs_frame(complete_grid(late)), min_weeks=156, start=START)

    assert pairs == []


def test_eligible_pairs_counts_only_observed_weeks():
    gappy = _raw("Tomate", n=200)
    # 60 huecos imputados dejan 140 semanas observadas, por debajo del mínimo.
    gappy = gappy.drop(index=range(0, 60))

    pairs = eligible_pairs(pairs_frame(complete_grid(gappy)), min_weeks=156, start=START)

    assert pairs == []


# --- Día 2: raíz unitaria ------------------------------------------------


def test_unit_root_labels_a_stationary_series_as_i0():
    rng = np.random.default_rng(7)
    series = pd.Series(rng.normal(0, 1, 300))

    result = unit_root(series)

    assert result.orden == "I(0)"
    assert result.adf_pvalue < 0.05


def test_unit_root_labels_a_random_walk_as_i1():
    rng = np.random.default_rng(3)
    series = pd.Series(np.cumsum(rng.normal(0, 1, 300)))

    result = unit_root(series)

    assert result.orden == "I(1)"
    assert result.adf_pvalue > 0.05
    assert result.kpss_pvalue < 0.05


@pytest.mark.parametrize(
    ("adf_pvalue", "kpss_pvalue", "orden", "nota"),
    [
        (0.01, 0.10, "I(0)", ""),
        (0.50, 0.01, "I(1)", ""),
        (0.50, 0.10, "I(1)", "solo KPSS rechaza"),
        (0.01, 0.01, "I(1)", "ambos rechazan: tendencia o estacionalidad"),
    ],
)
def test_classify_maps_the_two_pvalues_to_an_order(adf_pvalue, kpss_pvalue, orden, nota):
    assert classify(adf_pvalue, kpss_pvalue) == (orden, nota)


def test_classify_respects_a_custom_alpha():
    assert classify(0.04, 0.06, alpha=0.01) == ("I(1)", "solo KPSS rechaza")


def test_unit_root_rejects_series_too_short():
    with pytest.raises(ValueError, match="al menos 30"):
        unit_root(pd.Series(np.arange(10.0)))


def test_unit_root_ignores_non_finite_values():
    series = pd.Series(np.r_[np.random.default_rng(5).normal(0, 1, 300), np.nan, np.inf])

    result = unit_root(series)

    assert result.n == 300


def test_integration_table_reports_level_difference_and_spread():
    data = pairs_frame(complete_grid(_raw(n=200)))

    table = integration_table(data)

    assert set(table["variable"]) == {"log_retail", "log_mayor", "spread"}
    assert set(table["transformacion"]) == {"nivel", "diferencia"}
    assert len(table) == 5
    # Un paseo aleatorio en log es I(1), y su diferencia I(0).
    levels = table[(table["variable"] == "log_retail") & (table["transformacion"] == "nivel")]
    diffs = table[(table["variable"] == "log_retail") & (table["transformacion"] == "diferencia")]
    assert levels["orden"].iloc[0] == "I(1)"
    assert diffs["orden"].iloc[0] == "I(0)"


def test_summarize_counts_pairs_by_order():
    data = pd.concat([pairs_frame(complete_grid(_raw("Tomate"))), pairs_frame(complete_grid(_raw("Palta", seed=9)))])
    table = integration_table(data)

    summary = summarize(table)

    assert summary["pares"].sum() == len(table)
    assert set(summary["variable"]) == {"log_retail", "log_mayor", "spread"}
