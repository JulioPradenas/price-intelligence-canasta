"""Drift del champion: PSI de las variaciones del log precio y MASE del último origen vs backtest.

Se compara la ventana reciente con la ventana adyacente anterior (no con toda la historia): el nivel
del precio y del dólar se mueven con inflación y FX, y el PSI sobre niveles dispara siempre. El PSI
va sobre la primera diferencia del log precio por serie. PSI > 0,25 o un MASE del último origen
> 1,25 × el del backtest declara drift. Un origen malo solo no alcanza.
"""

from dataclasses import dataclass
from datetime import timedelta

import numpy as np
import pandas as pd

from pic.forecasting.global_model import MODEL_NAME
from pic.forecasting.metrics import evaluate

PSI_THRESHOLD = 0.25
MASE_RATIO = 1.25
RECENT_WEEKS = 12
PSI_FEATURE = "dy"


def population_stability_index(reference: np.ndarray, current: np.ndarray, bins: int = 10) -> float | None:
    """PSI entre dos muestras. None si no hay suficiente dato o la referencia no tiene dispersión para armar bins."""
    reference = np.asarray(reference, dtype=float)
    current = np.asarray(current, dtype=float)
    reference = reference[np.isfinite(reference)]
    current = current[np.isfinite(current)]
    if len(reference) < bins or len(current) < bins:
        return None
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return None
    edges[0] = -np.inf
    edges[-1] = np.inf
    reference_share = np.histogram(reference, edges)[0].astype(float)
    current_share = np.histogram(current, edges)[0].astype(float)
    reference_share /= reference_share.sum()
    current_share /= current_share.sum()
    reference_share = np.clip(reference_share, 1e-6, None)
    current_share = np.clip(current_share, 1e-6, None)
    reference_share /= reference_share.sum()
    current_share /= current_share.sum()
    return float(np.sum((current_share - reference_share) * np.log(current_share / reference_share)))


def log_price_changes(frame: pd.DataFrame) -> np.ndarray:
    """Primera diferencia del log precio por serie. `frame` trae y en log (model_frame)."""
    ordered = frame.sort_values(["unique_id", "ds"])
    return ordered.groupby("unique_id", observed=True)["y"].diff().dropna().to_numpy()


def feature_psi(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
    value = population_stability_index(log_price_changes(reference), log_price_changes(current))
    return {PSI_FEATURE: value} if value is not None else {}


def split_recent(frame: pd.DataFrame, weeks: int = RECENT_WEEKS) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ventana adyacente previa y las últimas `weeks` semanas."""
    end = frame["ds"].max()
    recent_start = end - timedelta(days=7 * int(weeks))
    reference_start = recent_start - timedelta(days=7 * int(weeks))
    reference = frame[(frame["ds"] > reference_start) & (frame["ds"] <= recent_start)]
    current = frame[frame["ds"] > recent_start]
    return reference, current


@dataclass(frozen=True)
class DriftReport:
    failed: bool
    psi: dict[str, float]
    rolling_mase: float
    reference_mase: float
    reasons: tuple[str, ...]


def build_report(
    psi: dict[str, float],
    rolling_mase: float,
    reference_mase: float,
    psi_threshold: float = PSI_THRESHOLD,
    mase_ratio: float = MASE_RATIO,
) -> DriftReport:
    reasons = []
    for name, value in psi.items():
        if value > psi_threshold:
            reasons.append(f"PSI de {name} = {value:.3f} supera {psi_threshold}")
    if reference_mase > 0 and rolling_mase > reference_mase * mase_ratio:
        reasons.append(
            f"MASE del último origen {rolling_mase:.3f} supera {mase_ratio} × el backtest {reference_mase:.3f}"
        )
    return DriftReport(
        failed=bool(reasons),
        psi=dict(psi),
        rolling_mase=rolling_mase,
        reference_mase=reference_mase,
        reasons=tuple(reasons),
    )


def _overall_mase(forecasts: pd.DataFrame, panel: pd.DataFrame) -> float:
    metrics = evaluate(forecasts, panel, [MODEL_NAME], levels=())
    return float(metrics.loc[metrics["h"] == "todos", "mase"].iloc[0])


def mase_pair(forecasts: pd.DataFrame, panel: pd.DataFrame) -> tuple[float, float]:
    """MASE del último origen y MASE de todos los orígenes del backtest."""
    latest = forecasts["cutoff"].max()
    return _overall_mase(forecasts[forecasts["cutoff"] == latest], panel), _overall_mase(forecasts, panel)


def report_from_frames(frame: pd.DataFrame, forecasts: pd.DataFrame, panel: pd.DataFrame) -> DriftReport:
    reference, current = split_recent(frame)
    rolling, overall = mase_pair(forecasts, panel)
    return build_report(feature_psi(reference, current), rolling, overall)
