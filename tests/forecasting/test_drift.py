import numpy as np
import pandas as pd

from pic.forecasting.drift import build_report, population_stability_index, report_from_frames
from pic.orchestration.assets.forecast import drift_check


def test_psi_is_zero_on_the_same_sample_and_fires_on_a_shift():
    rng = np.random.default_rng(0)
    reference = rng.normal(size=4000)

    assert population_stability_index(reference, reference) == 0
    assert population_stability_index(reference, rng.normal(loc=3, size=4000)) > 0.25


def test_mase_ratio_fails_when_the_latest_origin_is_much_worse():
    report = build_report(psi={"dy": 0.01}, rolling_mase=3.0, reference_mase=1.5)

    assert report.failed
    assert any("MASE" in reason for reason in report.reasons)


def _history(volatility_shock: bool):
    """24 semanas: 12 de referencia adyacente + 12 recientes. y en log."""
    rng = np.random.default_rng(1)
    dates = pd.date_range("2024-01-01", periods=24, freq="W-MON")
    rows = []
    for series in range(12):
        noise = rng.normal(0, 0.02, len(dates))
        if volatility_shock:
            noise[-12:] = rng.normal(0, 0.4, 12)
        values = 5 + np.cumsum(noise)
        for ds, value in zip(dates, values, strict=True):
            rows.append((f"s{series}", ds, float(value)))
    frame = pd.DataFrame(rows, columns=["unique_id", "ds", "y"])
    cutoff = dates[15]
    forecasts = []
    panel = []
    for series in range(12):
        for ds in dates:
            panel.append((f"s{series}", ds, 100.0, False))
        for step in (1, 2):
            forecasts.append((f"s{series}", cutoff + pd.Timedelta(days=7 * step), cutoff, 100.0, 100.0))
    forecasts = pd.DataFrame(forecasts, columns=["unique_id", "ds", "cutoff", "y", "LGBM"])
    panel = pd.DataFrame(panel, columns=["unique_id", "ds", "y", "es_imputado"])
    return frame, forecasts, panel


def test_drift_check_fails_when_recent_volatility_jumps(tmp_path):
    frame, forecasts, panel = _history(volatility_shock=True)
    frame.to_parquet(tmp_path / "model_frame.parquet", index=False)
    forecasts.to_parquet(tmp_path / "global_tuned_cv.parquet", index=False)
    panel.to_parquet(tmp_path / "panel_nixtla.parquet", index=False)

    result = drift_check(tmp_path)

    assert not result.passed
    assert "PSI de dy" in result.metadata["motivos"].value


def test_stable_returns_do_not_trip_the_check():
    frame, forecasts, panel = _history(volatility_shock=False)

    report = report_from_frames(frame, forecasts, panel)

    assert not report.failed
    assert report.psi["dy"] < 0.25
