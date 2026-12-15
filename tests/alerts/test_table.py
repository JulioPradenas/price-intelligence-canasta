import numpy as np
import pandas as pd

from pic.alerts.table import (
    alertas_brecha,
    alertas_ecm,
    alertas_precio,
    asignar_kvi,
    asignar_peso_ipc,
    desvio_precio,
    top_semanal,
    unificar,
)


def _semanas(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq="W-MON")


# --- alertas de precio -----------------------------------------------------


def _panel(n_semanas: int = 60, serie: str = "s1") -> pd.DataFrame:
    return pd.DataFrame(
        {
            "semana_inicio": _semanas(n_semanas),
            "serie_id": serie,
            "region_id": 13,
            "region": "Región Metropolitana de Santiago",
            "producto": "Manzana|Granny Smith|Primera",
            "producto_base": "Manzana",
            "unidad": "kg",
        }
    )


def test_desvio_precio_is_relative_to_its_rolling_p90():
    rng = np.random.default_rng(0)
    estandarizado = pd.Series(rng.normal(0, 1, 120))
    panel = _panel(120)

    desvio = desvio_precio(estandarizado, panel)

    # Solo la primera semana queda NaN: el respaldo pooled cubre las que no tienen ventana propia.
    assert np.isnan(desvio.iloc[0])
    assert desvio.iloc[1:].notna().all()
    # El resto es positivo. Para N(0,1), E|x| / q90(|x|) ≈ 0,67/1,64 ≈ 0,41: la mediana ronda 0,4-0,5.
    assert (desvio.dropna() >= 0).all()
    assert 0.3 < desvio.median() < 0.7


def test_desvio_precio_sorts_by_time_even_if_the_panel_is_unordered():
    """El panel del warehouse no viene ordenado por fecha; el rolling debe ordenar antes.

    Sin eso la ventana se arma con semanas salteadas y los NaN del comienzo caen en lugares
    arbitrarios: en los datos reales 19 anomalías quedaban sin desvío.
    """
    rng = np.random.default_rng(3)
    panel = _panel(120)
    estandarizado = pd.Series(rng.normal(0, 1, 120))
    desvio_ordenado = desvio_precio(estandarizado, panel)

    permutacion = rng.permutation(120)
    panel_desordenado = panel.iloc[permutacion].reset_index(drop=True)
    estandarizado_desordenado = estandarizado.iloc[permutacion].reset_index(drop=True)
    desvio_desordenado = desvio_precio(estandarizado_desordenado, panel_desordenado)

    assert np.allclose(
        desvio_ordenado.to_numpy(), desvio_desordenado.iloc[permutacion.argsort()].to_numpy(), equal_nan=True
    )


def test_desvio_precio_falls_back_to_pooled_when_a_series_is_short():
    """Una serie con menos de 26 semanas no tiene p90 propio; el respaldo pooled evita el NaN."""
    panel = _panel(20, serie="corta")
    estandarizado = pd.Series(np.linspace(1, 2, 20))

    desvio = desvio_precio(estandarizado, panel)

    # La primera fila no tiene ninguna semana previa ni propia ni pooled; el resto sí.
    assert np.isnan(desvio.iloc[0])
    assert desvio.iloc[1:].notna().all()


def test_alertas_precio_keeps_only_the_marked_rows():
    rng = np.random.default_rng(1)
    panel = _panel(60)
    estandarizado = pd.Series(rng.normal(0, 1, 60))
    alerta = pd.Series([False] * 58 + [True, False])

    resultado = alertas_precio(panel, estandarizado, alerta)

    assert len(resultado) == 1
    assert resultado["tipo_alerta"].iloc[0] == "anomalia_precio"
    assert resultado["producto"].iloc[0] == "Manzana"
    assert resultado["direccion"].iloc[0] in {"sube", "baja"}


def test_alertas_precio_records_the_direction():
    panel = _panel(60)
    estandarizado = pd.Series([0.0] * 58 + [5.0, -5.0])
    alerta = pd.Series([False] * 58 + [True, True])

    resultado = alertas_precio(panel, estandarizado, alerta)

    assert resultado["direccion"].tolist() == ["sube", "baja"]


# --- brecha ----------------------------------------------------------------


def _brecha(n: int = 40) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "semana_inicio": _semanas(n),
            "region_id": 13,
            "region": "Región Metropolitana de Santiago",
            "producto": "Manzana|Granny Smith|Primera",
            "unidad": "kg",
            "ratio_sup_feria": np.linspace(1.0, 1.4, n),
            "ratio_p90_104s": 1.2,
            "brecha_sobre_p90": numeric_mask(n, 30),
        }
    )


def numeric_mask(n: int, true_from: int) -> list[bool]:
    return [i >= true_from for i in range(n)]


def test_alertas_brecha_keeps_only_rows_over_p90():
    brecha = _brecha()

    resultado = alertas_brecha(brecha)

    assert len(resultado) == 10
    assert set(resultado["tipo_alerta"]) == {"brecha_canal"}
    assert (resultado["desvio"] > 1).all()
    assert set(resultado["direccion"]) == {"supermercado_caro"}


def test_alertas_brecha_extracts_the_base_product():
    resultado = alertas_brecha(_brecha())

    assert resultado["producto"].iloc[0] == "Manzana"
    assert resultado["producto_detalle"].iloc[0] == "Manzana|Granny Smith|Primera"


# --- ECM -------------------------------------------------------------------


def _pairs(n: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(2)
    mayor = np.cumsum(rng.normal(0, 0.02, n)) + 5.0
    retail = 0.8 * mayor + 0.2 + np.cumsum(rng.normal(0, 0.01, n))
    return pd.DataFrame(
        {
            "ds": _semanas(n),
            "log_retail": retail,
            "log_mayor": mayor,
            "unique_id": "Manzana|kg|Supermercado",
        }
    )


def test_alertas_ecm_uses_a_causal_rolling_threshold():
    pairs = _pairs(200)

    resultado = alertas_ecm(pairs)

    assert set(resultado["tipo_alerta"]) == {"desvio_ecm"}
    assert (resultado["desvio"] > 1).all()
    assert len(resultado) > 0
    # No puede alertar en las primeras 26 semanas: no hay ventana.
    assert resultado["semana_inicio"].min() >= _semanas(200)[26]


def test_alertas_ecm_is_rm_only():
    resultado = alertas_ecm(_pairs())

    assert set(resultado["region_id"]) == {13}


def test_alertas_ecm_records_which_side_of_equilibrium():
    resultado = alertas_ecm(_pairs())

    assert set(resultado["direccion"]) <= {"retail_caro", "retail_barato"}


# --- unificación, severidad y top -----------------------------------------


def test_unificar_concatenates_and_sorts():
    a = pd.DataFrame({"semana_inicio": _semanas(2), "tipo_alerta": "b", "desvio": [1.0, 2.0]})
    b = pd.DataFrame({"semana_inicio": _semanas(2), "tipo_alerta": "a", "desvio": [0.5, 3.0]})

    resultado = unificar(a, b)

    assert len(resultado) == 4
    assert resultado.iloc[0]["tipo_alerta"] == "a"


def test_unificar_ignores_empty_frames():
    a = pd.DataFrame({"semana_inicio": _semanas(2), "tipo_alerta": "b", "desvio": [1.0, 2.0]})
    vacio = pd.DataFrame()

    resultado = unificar(a, vacio)

    assert len(resultado) == 2


def test_asignar_peso_ipc_maps_through_the_ipc_code():
    alertas = pd.DataFrame({"producto": ["Manzana", "Tomate"]})
    mapa = pd.DataFrame(
        {"producto_odepa": ["Manzana", "Tomate"], "codigo_producto_ipc": ["1.1.7.1.1", "1.1.7.1.2"]}
    )
    ponderadores = pd.DataFrame(
        {"codigo_producto": ["1.1.7.1.1", "1.1.7.1.2"], "ponderacion_pct_alimentos": [1.5, 2.5]}
    )

    resultado = asignar_peso_ipc(alertas, mapa, ponderadores)

    assert resultado["peso_ipc"].tolist() == [1.5, 2.5]


def test_severity_multiplies_desvio_weight_and_kvi():
    alertas = pd.DataFrame(
        {
            "desvio": [2.0, 2.0],
            "peso_ipc": [10.0, 10.0],
            "codigo_producto_ipc": ["a", "b"],
        }
    )
    kvi = pd.DataFrame({"codigo_producto_ipc": ["a", "b"], "es_kvi": [True, False]})

    resultado = asignar_kvi(alertas, kvi)

    # Con KVI_BOOST = 1, una KVI duplica la severidad y las no-KVI quedan en desvío × peso.
    assert resultado["severidad"].tolist() == [40.0, 20.0]
    assert resultado["es_kvi"].tolist() == [True, False]


def test_severity_does_not_zero_out_non_kvi():
    alertas = pd.DataFrame({"desvio": [2.0], "peso_ipc": [10.0], "codigo_producto_ipc": ["b"]})
    kvi = pd.DataFrame({"codigo_producto_ipc": ["b"], "es_kvi": [False]})

    resultado = asignar_kvi(alertas, kvi)

    # Multiplicar por un flag 0/1 literal habría dejado esto en cero.
    assert resultado["severidad"].iloc[0] > 0


def test_top_semanal_returns_at_most_20_per_week():
    semana = _semanas(30)
    alertas = pd.DataFrame(
        {
            "semana_inicio": list(semana) * 30,
            "desvio": np.arange(900, dtype=float),
            "peso_ipc": 1.0,
            "es_kvi": False,
        }
    )
    alertas["severidad"] = alertas["desvio"]

    top = top_semanal(alertas, n=20)

    assert len(top) == 20 * 30
    assert (top.groupby("semana_inicio").size() == 20).all()
    assert top.groupby("semana_inicio")["ranking"].max().eq(20).all()
