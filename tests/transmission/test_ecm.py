import numpy as np
import pandas as pd
import pytest

from pic.transmission.ecm import (
    cointegrating_relation,
    ec_model,
    ecm_table,
    half_life,
    select_lags,
    split_ect,
    summarize,
)


def _weekly(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2014-07-21", periods=n, freq="W-MON")


def _symmetric_pair(n: int = 600, seed: int = 1) -> pd.DataFrame:
    """El retail corrige el spread con la misma velocidad en ambos tramos."""
    rng = np.random.default_rng(seed)
    mayor = np.cumsum(rng.normal(0, 0.05, n))
    retail = np.zeros(n)
    retail[0] = mayor[0] + 0.2
    for t in range(1, n):
        spread = retail[t - 1] - mayor[t - 1]
        retail[t] = mayor[t] + 0.7 * spread + rng.normal(0, 0.05)
    return pd.DataFrame(
        {"unique_id": "par|kg|Feria libre", "ds": _weekly(n), "log_retail": retail, "log_mayor": mayor}
    )


def _asymmetric_pair(n: int = 600, seed: int = 2, rapido_arriba: bool = False) -> pd.DataFrame:
    """Un tramo corrige rápido y el otro lento: asimetría inyectada a mano.

    Con `rapido_arriba`, el retail baja rápido cuando está caro (spread > 0) y sube lento cuando está
    barato. El ruido debe ser apreciable: con series casi deterministas el Wald no tiene potencia,
    porque el ECT queda sin varianza propia.
    """
    rng = np.random.default_rng(seed)
    mayor = np.cumsum(rng.normal(0, 0.05, n))
    retail = np.zeros(n)
    retail[0] = mayor[0]
    for t in range(1, n):
        spread = retail[t - 1] - mayor[t - 1]
        # spread > 0: el retail está caro y debería bajar. spread < 0: debería subir.
        if spread > 0:
            velocidad = 0.5 if rapido_arriba else 0.1
        else:
            velocidad = 0.1 if rapido_arriba else 0.5
        retail[t] = mayor[t] + (1 - velocidad) * spread + rng.normal(0, 0.05)
    return pd.DataFrame(
        {"unique_id": "par|kg|Feria libre", "ds": _weekly(n), "log_retail": retail, "log_mayor": mayor}
    )


# --- relación de largo plazo y partición ----------------------------------


def test_cointegrating_relation_recovers_the_slope():
    rng = np.random.default_rng(3)
    mayor = np.cumsum(rng.normal(0, 0.05, 300))
    retail = 0.5 + 1.4 * mayor + rng.normal(0, 0.01, 300)

    alpha, beta = cointegrating_relation(pd.Series(retail), pd.Series(mayor))

    assert alpha == pytest.approx(0.5, abs=0.05)
    assert beta == pytest.approx(1.4, abs=0.05)


def test_split_ect_keeps_positive_and_negative_tramos_separate():
    spread = pd.Series([-2.0, -0.5, 0.0, 0.5, 2.0])

    arriba, abajo = split_ect(spread)

    assert arriba.tolist() == [0.0, 0.0, 0.0, 0.5, 2.0]
    assert abajo.tolist() == [-2.0, -0.5, 0.0, 0.0, 0.0]
    # Los dos tramos nunca son positivos a la vez y su suma reconstruye el spread.
    assert ((arriba > 0) & (abajo < 0)).sum() == 0
    assert np.allclose(arriba + abajo, spread)


# --- vida media -----------------------------------------------------------


def test_half_life_matches_the_geometric_decay():
    # Con beta = -0.5 el desvío se reduce a la mitad cada semana.
    assert half_life(-0.5) == pytest.approx(1.0)
    # beta = -0.3 => phi = 0.7 => ln(0.5)/ln(0.7)
    assert half_life(-0.3) == pytest.approx(np.log(0.5) / np.log(0.7))


def test_half_life_is_infinite_without_correction():
    assert half_life(0.0) == float("inf")
    assert half_life(0.1) == float("inf")
    # Sobre-corrección: phi negativo, no hay decaimiento monótono.
    assert half_life(-1.5) == float("inf")


# --- estimación -----------------------------------------------------------


def test_ec_model_detects_symmetric_adjustment():
    result = ec_model(_symmetric_pair())

    assert not result.asimetrico
    assert result.direccion == "simetrico"
    assert result.b_arriba < 0
    assert result.b_abajo < 0
    assert result.corrige_ambos_tramos


def test_ec_model_detects_rockets_and_feathers():
    # El retail baja rápido cuando está caro y sube lento cuando está barato: plumas y cohetes.
    result = ec_model(_asymmetric_pair(rapido_arriba=True), lags=1)

    assert result.asimetrico
    assert abs(result.b_arriba) > abs(result.b_abajo)
    assert not result.cohetes_y_plumas
    assert "baja mas rapido" in result.direccion
    # Bajar rápido = vida media de la bajada corta.
    assert result.vida_media_baja < result.vida_media_sube


def test_ec_model_detects_the_mirror_asymmetry():
    result = ec_model(_asymmetric_pair(rapido_arriba=False), lags=1)

    assert result.asimetrico
    assert result.cohetes_y_plumas
    assert "sube mas rapido" in result.direccion
    assert result.vida_media_sube < result.vida_media_baja


def test_ec_model_reports_diagnostics_for_the_result_table():
    result = ec_model(_symmetric_pair(), lags=2)

    assert result.n > 300
    assert 0 <= result.r2 <= 1
    assert 0 <= result.lb_pvalue <= 1
    row = result.as_row()
    assert row["unique_id"] == "par|kg|Feria libre"
    assert set(row) >= {"b_arriba", "b_abajo", "p_wald", "vida_media_sube", "vida_media_baja"}


def test_ec_model_accepts_an_explicit_lag_order():
    data = _symmetric_pair()

    assert ec_model(data, lags=3).lags == 3
    assert ec_model(data, lags=1).lags == 1


def test_select_lags_returns_a_value_within_the_allowed_range():
    chosen = select_lags(_symmetric_pair(), max_lags=4)

    assert 1 <= chosen <= 4


def test_ec_model_flags_a_positive_ect_coefficient_as_no_correction():
    # Un par que diverge: el retail se aleja del mayorista en vez de volver al equilibrio.
    # El factor 1.01 evita el desbordamiento que tendría un crecimiento multiplicativo puro.
    rng = np.random.default_rng(9)
    n = 600
    mayor = np.cumsum(rng.normal(0, 0.05, n))
    retail = np.zeros(n)
    retail[0] = mayor[0]
    for t in range(1, n):
        spread = retail[t - 1] - mayor[t - 1]
        retail[t] = mayor[t] + 1.01 * spread + rng.normal(0, 0.05)
    data = pd.DataFrame(
        {"unique_id": "diverge|kg|Feria libre", "ds": _weekly(n), "log_retail": retail, "log_mayor": mayor}
    )

    result = ec_model(data, lags=1)

    assert not result.corrige_ambos_tramos


def test_ec_model_rejects_a_series_with_non_finite_values():
    # Una serie que explota produce NaN en la covarianza HAC; el error debe apuntar a la causa.
    data = _symmetric_pair()
    data.loc[data.index[-1], "log_retail"] = np.inf

    with pytest.raises(ValueError, match="no finitos"):
        ec_model(data, lags=1)


# --- tabla y resumen ------------------------------------------------------


def test_ecm_table_is_one_row_per_pair_sorted_by_asymmetry():
    symmetric = _symmetric_pair(seed=4)
    asymmetric = _asymmetric_pair(seed=1, rapido_arriba=False)
    asymmetric["unique_id"] = "asimetrico|kg|Feria libre"
    data = pd.concat([symmetric, asymmetric], ignore_index=True)

    table = ecm_table(data, lags=1)

    assert len(table) == 2
    assert table["unique_id"].iloc[0] == "asimetrico|kg|Feria libre"
    assert table["asimetrico"].iloc[0]


def test_summarize_only_counts_asymmetry_where_both_tramos_correct():
    table = pd.DataFrame(
        {
            "asimetrico": [True, True, False],
            "corrige_ambos_tramos": [True, False, True],
            "cohetes_y_plumas": [True, True, False],
            "vida_media": [4.0, 9.0, 6.0],
        }
    )

    summary = summarize(table)

    # El par que no corrige no cuenta como asimétrico válido.
    assert summary["corrigen_ambos_tramos"] == 2
    assert summary["asimetricos"] == 1
    assert summary["cohetes_y_plumas"] == 1
    assert summary["vida_media_mediana"] == pytest.approx(5.0)
