import numpy as np
import pandas as pd
import pytest
from scipy import stats

from pic.alerts.conformal import (
    conformal_pvalues,
    estandarizar,
    frequency_table,
    perturbacion_log,
    residual_estacional,
)


def _weeks(n: int, start: str = "2014-07-21") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="W-MON")


# --- uniformidad bajo H0 ---------------------------------------------------


def test_pvalues_are_uniform_under_the_null():
    """El plan lo exige explícitamente: bajo H0 los p-values deben ser ~U(0,1), KS p > 0,05."""
    rng = np.random.default_rng(0)
    n = 4000
    values = rng.normal(0, 1, n)
    weeks = _weeks(n)

    pvalues = conformal_pvalues(pd.Series(values), pd.Series(weeks), window=200, min_calibration=100)

    validos = pvalues.dropna().to_numpy()
    assert len(validos) > 1000
    assert stats.kstest(validos, "uniform").pvalue > 0.05


def test_pvalues_are_uniform_with_pooled_series():
    """Con varias series en la calibración también debe cumplirse la uniformidad."""
    rng = np.random.default_rng(1)
    n_series, n_weeks = 200, 60
    values = rng.normal(0, 1, n_series * n_weeks)
    weeks = np.tile(_weeks(n_weeks), n_series)

    pvalues = conformal_pvalues(pd.Series(values), pd.Series(weeks), window=30, min_calibration=100)

    validos = pvalues.dropna().to_numpy()
    assert len(validos) > 1000
    assert stats.kstest(validos, "uniform").pvalue > 0.05


def test_pvalues_detect_a_large_step():
    """Con una anomalía real el p-value debe ser pequeño."""
    rng = np.random.default_rng(2)
    n = 500
    values = rng.normal(0, 1, n)
    values[-1] = 20.0
    weeks = _weeks(n)

    pvalues = conformal_pvalues(pd.Series(values), pd.Series(weeks), window=200, min_calibration=100)

    # Con 200 puntos de calibración, el mínimo posible es 1/201 ≈ 0,005.
    assert pvalues.iloc[-1] == pytest.approx(1 / 201)


# --- causalidad ------------------------------------------------------------


def test_pvalues_do_not_use_the_future():
    """Cambiar las observaciones futuras no debe mover los p-values anteriores."""
    rng = np.random.default_rng(3)
    n = 300
    weeks = pd.Series(_weeks(n))
    base = pd.Series(rng.normal(0, 1, n))
    alterado = base.copy()
    alterado.iloc[200:] += 1000.0

    p_base = conformal_pvalues(base, weeks, min_calibration=50)
    p_alterado = conformal_pvalues(alterado, weeks, min_calibration=50)

    assert np.allclose(
        p_base.iloc[:200].fillna(-1), p_alterado.iloc[:200].fillna(-1), equal_nan=True
    )


def test_the_current_point_is_excluded_from_its_calibration():
    """Si el punto entrara en su propia calibración, el p-value no podría bajar de 1/(n+1)."""
    rng = np.random.default_rng(4)
    n = 120
    values = pd.Series(rng.normal(0, 1, n))
    values.iloc[-1] = 100.0

    pvalues = conformal_pvalues(values, pd.Series(_weeks(n)), window=119, min_calibration=50)

    # Con 119 puntos de calibración anteriores, el mínimo posible es 1/120.
    assert pvalues.iloc[-1] == pytest.approx(1 / 120)


# --- resolución ------------------------------------------------------------


def test_the_pvalue_floor_is_one_over_calibration_size():
    """El piso se puede predecir: 1/(n+1). Es la razón de usar calibración pooled."""
    rng = np.random.default_rng(5)
    n_series, n_weeks = 50, 40
    values = rng.normal(0, 1, n_series * n_weeks)
    weeks = np.tile(_weeks(n_weeks), n_series)

    pvalues = conformal_pvalues(pd.Series(values), pd.Series(weeks), window=20, min_calibration=100)

    validos = pvalues.dropna().to_numpy()
    # El piso observado es 1/(n_series*window + 1) y no 1/(n_weeks + 1).
    assert validos.min() >= 1.0 / (n_series * 20 + 1)


def test_without_pooling_the_floor_makes_fdr_impossible():
    """Con calibración solo de una serie, el piso queda muy por encima del umbral de Benjamini-Hochberg.

    Es el hallazgo que motiva todo el diseño: 1.614 series a q = 0,10 exigen p <= 6,2e-5, y una ventana
    de 104 semanas no puede bajar de 1/105 = 0,0095.
    """
    piso_por_serie = 1.0 / 105
    umbral_bh = 0.10 / 1614

    assert piso_por_serie > 100 * umbral_bh


# --- estandarización -------------------------------------------------------


def test_standardization_removes_the_scale_of_each_series():
    rng = np.random.default_rng(6)
    chica = pd.Series(rng.normal(0, 0.01, 200))
    grande = pd.Series(rng.normal(0, 0.5, 200))
    values = pd.concat([chica, grande], ignore_index=True)
    grupos = pd.Series(["a"] * 200 + ["b"] * 200)
    weeks = pd.Series(list(_weeks(200)) * 2)

    estandarizado = estandarizar(values, grupos, weeks)

    # Después de estandarizar, las dos series tienen una mediana comparable.
    assert abs(estandarizado[:200].abs().median() - estandarizado[200:].abs().median()) < 0.2


def test_standardization_does_not_use_the_future():
    rng = np.random.default_rng(7)
    values = pd.Series(rng.normal(0, 0.1, 200))
    grupos = pd.Series(["a"] * 200)
    weeks = pd.Series(_weeks(200))
    alterado = values.copy()
    alterado.iloc[150:] *= 1000

    base = estandarizar(values, grupos, weeks)
    modificado = estandarizar(alterado, grupos, weeks)

    assert np.allclose(base.iloc[:100].fillna(0), modificado.iloc[:100].fillna(0), equal_nan=True)


# --- perturbaciones --------------------------------------------------------


def test_log_perturbation_is_the_first_difference_within_each_series():
    panel = pd.DataFrame(
        {
            "serie_id": ["a"] * 4 + ["b"] * 4,
            "semana_inicio": list(_weeks(4)) * 2,
            "log_precio": [1.0, 1.5, 1.6, 1.9, 2.0, 2.0, 2.5, 2.9],
        }
    )

    perturbacion = perturbacion_log(panel)

    assert perturbacion.iloc[:4].tolist()[1:] == pytest.approx([0.5, 0.1, 0.3])
    assert perturbacion.iloc[0] != perturbacion.iloc[0]  # NaN
    assert perturbacion.iloc[5] == pytest.approx(0.0)


def test_seasonal_residual_removes_a_week_that_always_rises():
    """Si la misma semana ISO sube todos los años, esa subida deja de ser una anomalía."""
    # Cinco años para que la mediana de cada semana ISO no se contamine con un año anómalo.
    fechas = pd.date_range("2020-01-06", periods=260, freq="W-MON")
    panel = pd.DataFrame({"serie_id": "a", "semana_inicio": fechas})
    iso = fechas.isocalendar().week.to_numpy()
    # Tendencia suave de 0,01 por semana más un salto de +1 en la semana ISO 10 de cada año.
    log_precio = 0.01 * np.arange(len(fechas)) + 1.0 * (iso == 10).astype(float)
    panel["log_precio"] = log_precio

    residual = residual_estacional(panel)

    # En la semana del salto la mediana de esa semana ISO se lleva la subida repetida.
    en_salto = residual[iso == 10]
    assert en_salto.abs().max() < 0.05
    # Y una subida puntual fuera de ese patrón sí queda como anomalía.
    panel_puntual = panel.copy()
    panel_puntual.loc[50, "log_precio"] += 1.0
    residual_puntual = residual_estacional(panel_puntual)
    assert residual_puntual.iloc[50] > 0.5


def test_frequency_table_separates_the_floor_from_the_bulk():
    rng = np.random.default_rng(8)
    values = rng.normal(0, 1, 5000)
    pvalues = conformal_pvalues(pd.Series(values), pd.Series(_weeks(5000)), window=200, min_calibration=100)

    table = frequency_table(pvalues)

    assert table["fraccion"].sum() == pytest.approx(1.0)
    assert table["observaciones"].sum() == pvalues.notna().sum()
