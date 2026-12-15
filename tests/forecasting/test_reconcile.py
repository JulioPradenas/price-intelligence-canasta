import numpy as np
import pandas as pd

from pic.forecasting.global_model import MODEL_NAME
from pic.forecasting.reconcile import (
    BOTTOM_UP,
    MINT,
    backtest_reconciled,
    build_hierarchy,
    fill_missing_weeks,
    max_aggregation_gap,
    origin_cutoffs,
)


def _bottom(n_weeks=48):
    dates = pd.date_range("2024-01-01", periods=n_weeks, freq="W-MON")
    rng = np.random.default_rng(0)
    rows = []
    for clase, products in (("A", ("a1", "a2")), ("B", ("b1", "b2"))):
        for product in products:
            level = 3.0 + rng.normal(0, 0.2, n_weeks).cumsum()
            for ds, value in zip(dates, level, strict=True):
                rows.append(("nacional", clase, product, ds, float(abs(value) + 1)))
    return pd.DataFrame(rows, columns=["ambito", "clase", "producto", "ds", "y"])


def test_leaves_sum_to_the_total():
    y_df, s_df, tags = build_hierarchy(_bottom(n_weeks=8))

    assert max_aggregation_gap(y_df, s_df) < 1e-6
    assert set(tags["ambito"]) == {"nacional"}
    assert y_df["unique_id"].nunique() == 1 + 2 + 4


def test_a_missing_monday_is_filled_without_breaking_the_sum():
    bottom = _bottom(n_weeks=8)
    gap = bottom["ds"].unique()[3]
    holed = bottom[bottom["ds"] != gap]

    filled = fill_missing_weeks(holed)
    y_df, s_df, _ = build_hierarchy(filled)

    assert filled["ds"].nunique() == 8
    assert max_aggregation_gap(y_df, s_df) < 1e-6


def test_cutoffs_match_the_price_backtest_window():
    dates = pd.date_range("2014-07-21", "2026-11-23", freq="W-MON")

    cutoffs = origin_cutoffs(dates)

    assert cutoffs[0] == pd.Timestamp("2025-11-24")
    assert cutoffs[-1] == pd.Timestamp("2026-09-28")
    assert len(cutoffs) == 12


def test_reconciled_forecasts_stay_coherent():
    y_df, s_df, tags = build_hierarchy(_bottom())
    forecasts = backtest_reconciled(
        y_df,
        s_df,
        tags,
        h=2,
        n_windows=1,
        step_size=4,
        params={"n_estimators": 15, "num_leaves": 7, "min_child_samples": 5},
        lags=[1, 2, 4],
    )

    assert {MODEL_NAME, BOTTOM_UP, MINT} <= set(forecasts.columns)
    for column in (BOTTOM_UP, MINT):
        gap = max(max_aggregation_gap(part, s_df, value=column) for _, part in forecasts.groupby(["cutoff", "ds"]))
        assert gap < 1e-6
