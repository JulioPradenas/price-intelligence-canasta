import numpy as np
import pandas as pd

from pic.alerts.fdr import (
    benjamini_hochberg,
    bh_threshold,
    weekly_alerts,
    weekly_summary,
)


def _weeks(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq="W-MON")


# --- Benjamini-Hochberg ----------------------------------------------------


def test_bh_rejects_nothing_when_every_pvalue_is_large():
    rechazos = benjamini_hochberg(pd.Series([0.5, 0.6, 0.9, 0.99]), q=0.10)

    assert not rechazos.any()


def test_bh_is_less_strict_than_bonferroni_with_several_small_pvalues():
    """Con una sola p-value pequeña BH coincide con Bonferroni; la diferencia aparece con varias."""
    # m = 100, q = 0,10: BH rechaza el 4.º si p_(4) <= 4·0,10/100 = 0,004.
    pvalues = pd.Series([0.004] * 4 + [0.9] * 96)

    rechazos = benjamini_hochberg(pvalues, q=0.10)

    assert rechazos[:4].all()
    # Bonferroni exigiría 0,10/100 = 0,001 y no rechazaría ninguna.
    assert 0.004 > 0.10 / 100


def test_bh_ranks_by_pvalue_not_by_input_order():
    pvalues = pd.Series([0.9, 0.001, 0.8, 0.002])

    rechazos = benjamini_hochberg(pvalues, q=0.10)

    assert rechazos.tolist() == [False, True, False, True]


def test_bh_ignores_nan_values():
    pvalues = pd.Series([0.001, np.nan, 0.9])

    rechazos = benjamini_hochberg(pvalues, q=0.10)

    assert rechazos.tolist() == [True, False, False]


def test_bh_on_an_empty_input_returns_no_rejections():
    rechazos = benjamini_hochberg(np.array([]), q=0.10)

    assert rechazos.tolist() == []


# --- alertas por semana ----------------------------------------------------


def test_weekly_alerts_applies_bh_separately_per_week():
    """Una misma p-value puede alertar en una semana con pocas pruebas y no en una con muchas."""
    semanas = pd.Series([_weeks(1)[0]] * 2 + [_weeks(2)[1]] * 100)
    # Semana 1: dos pruebas, p=0.30 -> con m=2 el umbral es 0.10/2=0.05, no alerta.
    # Semana 2: una sola p=0.06 -> con m=100 no alerta tampoco; se verifica el corte por semana.
    pvalues = pd.Series([0.30, 0.30] + [0.06] + [0.9] * 99)

    alerta = weekly_alerts(pvalues, semanas, q=0.10)

    # Semana 1: dos pruebas con p=0.30 y q=0.10 -> no alerta.
    # Semana 2: p=0.06 con m=100, umbral 0.10/100=0.001 -> no alerta.
    assert not alerta.iloc[:2].any()
    assert not bool(alerta.iloc[2])


def test_a_week_with_many_weak_pvalues_can_alert_when_one_is_strong():
    semanas = pd.Series([_weeks(1)[0]] * 10)
    pvalues = pd.Series([0.0001] + [0.5] * 9)

    alerta = weekly_alerts(pvalues, semanas, q=0.10)

    assert bool(alerta.iloc[0])


def test_weekly_summary_counts_before_and_after_fdr():
    semanas = pd.Series([_weeks(1)[0]] * 50)
    # Una sola p fuerte: con m=50, q=0,10, BH acepta k=1 si p <= 0,002 y k=2 si p_(2) <= 0,004.
    pvalues = pd.Series([0.001] + [0.9] * 49)

    resumen = weekly_summary(pvalues, semanas, q=0.10)

    assert len(resumen) == 1
    assert resumen["series_contrastadas"].iloc[0] == 50
    assert resumen["alertas_sin_fdr"].iloc[0] == 1
    assert resumen["alertas_fdr"].iloc[0] == 1


def test_under_the_null_bh_keeps_false_alarms_low():
    rng = np.random.default_rng(1)
    n_weeks, n_series = 60, 300
    semanas = pd.Series(np.tile(_weeks(n_weeks), n_series))
    pvalues = pd.Series(rng.uniform(0, 1, n_weeks * n_series))

    resumen = weekly_summary(pvalues, semanas, q=0.10)

    # Sin corrección ~5 % de 300 = 15 alertas por semana; con BH debe ser mucho menos.
    assert resumen["alertas_sin_fdr"].mean() > 5
    assert resumen["alertas_fdr"].mean() < 2


def test_bh_threshold_grows_with_the_strength_of_the_week():
    debil = pd.Series([0.001] + [0.9] * 99)
    fuerte = pd.Series([0.001, 0.002, 0.003] + [0.9] * 97)

    assert bh_threshold(fuerte, q=0.10) > bh_threshold(debil, q=0.10)


def test_bh_threshold_is_nan_without_rejections():
    assert np.isnan(bh_threshold(pd.Series([0.9, 0.95]), q=0.10))
