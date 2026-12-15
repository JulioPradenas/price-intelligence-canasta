import numpy as np
import pandas as pd

from pic.forecasting.production import apply_widths, log_error_widths


def test_level_80_width_is_the_log_error_quantile_and_brackets_the_median():
    cutoff = pd.Timestamp("2026-01-05")
    rows = []
    for step in (1, 2):
        for error in np.linspace(-0.2, 0.2, 50):
            rows.append((cutoff + pd.Timedelta(weeks=step), cutoff, 100 * np.exp(error), 100.0))
    backtest = pd.DataFrame(rows, columns=["ds", "cutoff", "y", "LGBM"])
    widths = log_error_widths(backtest, level=80)

    point = pd.DataFrame({"unique_id": ["s"], "ds": [cutoff + pd.Timedelta(weeks=1)], "cutoff": [cutoff], "h": [1], "LGBM": [250.0]})
    forecast = apply_widths(point, widths)

    assert forecast["p10"].iloc[0] < 250 < forecast["p90"].iloc[0]
    assert forecast["p50"].iloc[0] == 250
    assert np.isclose(forecast["p90"].iloc[0] / forecast["p50"].iloc[0], np.exp(widths[1]))
