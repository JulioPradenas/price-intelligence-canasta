"""Las tres alertas semanales en una tabla única, con `tipo_alerta`.

Tipos:

- `anomalia_precio`: el movimiento semanal de una serie es atípico frente a su propia historia. Sale
  del p-value conformal pasado por Benjamini-Hochberg (`pic.alerts.conformal` y `pic.alerts.fdr`).
- `brecha_canal`: el precio de supermercado está sobre el p90 rodante de su ratio contra la feria
  libre. Se reutiliza `gold.fct_brecha_canal`, cuya ventana ya es causal (728 días hacia atrás).
- `desvio_ecm`: el retail se aparta del equilibrio de largo plazo con el mayorista más de lo normal
  para ese par. Usa el spread del ECM (`pic.transmission.ecm`) y un p90 rodante causal.

Cada fila lleva un **`desvio`** en unidades de su propia referencia, para que las tres escalas sean
comparables al rankear:

| Tipo | desvío |
|---|---|
| anomalia_precio | \\|residuo estandarizado\\| (mediana móvil de \\|Δlog\\| = 1) |
| brecha_canal | ratio_sup_feria / ratio_p90_104s |
| desvio_ecm | \\|ect\\| / p90 rodante de \\|ect\\| |

En los tres casos el valor supera 1 cuando hay alerta de brecha o ECM; en la anomalía de precio el
umbral lo fija el FDR y el desvío es la magnitud estandarizada.
"""

import numpy as np
import pandas as pd

from pic.transmission.ecm import cointegrating_relation

ALERT_TYPES = ("anomalia_precio", "brecha_canal", "desvio_ecm")
ECM_WINDOW = 104
ECM_MIN_SEMANAS = 26
REGION_RM = 13

# El flag KVI entra como multiplicador, no como filtro: 1 + KVI_BOOST si es KVI, 1 si no.
# Multiplicar por un 0/1 literal pondría en cero a las series no-KVI (31 % del panel) y las sacaría
# siempre del top-20.
KVI_BOOST = 1.0


def desvio_precio(estandarizado: pd.Series, panel: pd.DataFrame, window: int = ECM_WINDOW) -> pd.Series:
    """Desvío en unidades del p90 rodante de |estandarizado|, comparable con brecha y ECM.

    El estandarizado crudo es heterogéneo entre series (unas son mucho más volátiles que otras), así que
    rankear con él deja la severidad a merced de la volatilidad. Dividir por el p90 rodante causal lo
    deja en "veces el umbral típico", igual que los otros dos tipos de alerta.

    El rolling exige filas consecutivas en el tiempo dentro de cada serie. El panel que llega del
    warehouse NO está ordenado por fecha, así que se ordena antes: sin eso la ventana se arma con semanas
    salteadas y los NaN del comienzo caen en lugares arbitrarios (15 alertas quedaban sin desvío).
    El resultado se devuelve alineado con `estandarizado`.
    """
    frame = pd.DataFrame(
        {
            "valor": estandarizado.abs().to_numpy(),
            "serie_id": panel["serie_id"].to_numpy(),
            "semana_inicio": panel["semana_inicio"].to_numpy(),
        },
        index=estandarizado.index,
    )
    ordenado = frame.sort_values(["serie_id", "semana_inicio"])
    umbral = ordenado.groupby("serie_id", sort=False)["valor"].transform(
        lambda s: s.rolling(window, min_periods=ECM_MIN_SEMANAS).quantile(0.90).shift(1)
    )

    # Respaldo para series con menos de 26 semanas propias: el p90 pooled de las semanas anteriores.
    # Se calcula sobre una serie semanal (mediana de |z| de todas las series cada semana) y con shift(1)
    # para seguir siendo causal. Sin esto, 19 anomalías quedaban sin severidad y no entraban al ranking.
    pooled = (
        ordenado.groupby("semana_inicio")["valor"]
        .median()
        .sort_index()
        .expanding()
        .quantile(0.90)
        .shift(1)
    )
    umbral = umbral.fillna(ordenado["semana_inicio"].map(pooled))
    desvio = (ordenado["valor"] / umbral).replace([np.inf, -np.inf], np.nan)
    return desvio.reindex(estandarizado.index)


def alertas_precio(
    panel: pd.DataFrame,
    estandarizado: pd.Series,
    alerta: pd.Series,
) -> pd.DataFrame:
    """Subconjunto del panel marcado por BH, con desvío normalizado por su p90 rodante."""
    frame = panel.copy()
    frame["estandarizado"] = estandarizado.to_numpy()
    frame["alerta"] = alerta.to_numpy()
    frame["desvio"] = desvio_precio(estandarizado, panel).to_numpy()
    marcadas = frame[frame["alerta"]].copy()
    return pd.DataFrame(
        {
            "semana_inicio": marcadas["semana_inicio"].to_numpy(),
            "tipo_alerta": "anomalia_precio",
            "entidad_id": marcadas["serie_id"].to_numpy(),
            "region_id": marcadas["region_id"].to_numpy(),
            "region": marcadas["region"].to_numpy(),
            "producto": marcadas["producto_base"].to_numpy(),
            "producto_detalle": marcadas["producto"].to_numpy(),
            "unidad": marcadas["unidad"].to_numpy(),
            "desvio": marcadas["desvio"].to_numpy(),
            "direccion": np.where(marcadas["estandarizado"].to_numpy() >= 0, "sube", "baja"),
        }
    )


def alertas_brecha(brecha: pd.DataFrame) -> pd.DataFrame:
    """Filas de `gold.fct_brecha_canal` con `brecha_sobre_p90`."""
    marcadas = brecha[brecha["brecha_sobre_p90"]].copy()
    producto = marcadas["producto"].astype(str)
    return pd.DataFrame(
        {
            "semana_inicio": marcadas["semana_inicio"].to_numpy(),
            "tipo_alerta": "brecha_canal",
            "entidad_id": (producto + "|" + marcadas["unidad"].astype(str)).to_numpy(),
            "region_id": marcadas["region_id"].to_numpy(),
            "region": marcadas["region"].to_numpy(),
            "producto": producto.str.split("|").str[0].to_numpy(),
            "producto_detalle": producto.to_numpy(),
            "unidad": marcadas["unidad"].to_numpy(),
            "desvio": (marcadas["ratio_sup_feria"] / marcadas["ratio_p90_104s"]).to_numpy(),
            "direccion": "supermercado_caro",
        }
    )


def _rolling_p90_abs(ect: pd.Series, window: int = ECM_WINDOW, min_semanas: int = ECM_MIN_SEMANAS) -> pd.Series:
    """p90 rodante causal de |ect|: solo semanas anteriores, nunca la actual."""
    return ect.abs().rolling(window, min_periods=min_semanas).quantile(0.90).shift(1)


def alertas_ecm(pairs: pd.DataFrame) -> pd.DataFrame:
    """Desvío del equilibrio de largo plazo por par, con umbral p90 rodante causal."""
    partes = []
    for unique_id, group in pairs.groupby("unique_id", sort=True):
        grupo = group.sort_values("ds").reset_index(drop=True)
        alpha, beta = cointegrating_relation(grupo["log_retail"], grupo["log_mayor"])
        ect = grupo["log_retail"] - (alpha + beta * grupo["log_mayor"])
        umbral = _rolling_p90_abs(ect)
        desvio = ect.abs() / umbral
        producto, unidad_base, canal = str(unique_id).split("|")
        marcadas = desvio > 1.0
        partes.append(
            pd.DataFrame(
                {
                    "semana_inicio": grupo["ds"].to_numpy()[marcadas.to_numpy()],
                    "tipo_alerta": "desvio_ecm",
                    "entidad_id": str(unique_id),
                    "region_id": REGION_RM,
                    "region": "Región Metropolitana de Santiago",
                    "producto": producto,
                    "producto_detalle": f"{producto}|{unidad_base}|{canal}",
                    "unidad": unidad_base,
                    "desvio": desvio.to_numpy()[marcadas.to_numpy()],
                    "direccion": np.where(
                        ect.to_numpy()[marcadas.to_numpy()] >= 0, "retail_caro", "retail_barato"
                    ),
                }
            )
        )
    if not partes:
        return pd.DataFrame()
    return pd.concat(partes, ignore_index=True)


def unificar(*frames: pd.DataFrame) -> pd.DataFrame:
    """Concatena las alertas y ordena por semana, tipo y desvío."""
    unido = pd.concat([f for f in frames if len(f)], ignore_index=True)
    return unido.sort_values(["semana_inicio", "tipo_alerta", "desvio"]).reset_index(drop=True)


def asignar_peso_ipc(alertas: pd.DataFrame, mapa: pd.DataFrame, ponderadores: pd.DataFrame) -> pd.DataFrame:
    """Agrega `peso_ipc`: ponderación del producto en la división de alimentos, vía `mapa_odepa_ipc`."""
    resultado = alertas.merge(
        mapa[["producto_odepa", "codigo_producto_ipc"]],
        left_on="producto",
        right_on="producto_odepa",
        how="left",
    ).drop(columns=["producto_odepa"])
    resultado = resultado.merge(
        ponderadores[["codigo_producto", "ponderacion_pct_alimentos"]],
        left_on="codigo_producto_ipc",
        right_on="codigo_producto",
        how="left",
    ).drop(columns=["codigo_producto"])
    return resultado.rename(columns={"ponderacion_pct_alimentos": "peso_ipc"})


def asignar_kvi(alertas: pd.DataFrame, kvi: pd.DataFrame) -> pd.DataFrame:
    """Agrega `es_kvi` y `severidad`."""
    resultado = alertas.merge(
        kvi[["codigo_producto_ipc", "es_kvi"]],
        left_on="codigo_producto_ipc",
        right_on="codigo_producto_ipc",
        how="left",
    )
    resultado["es_kvi"] = resultado["es_kvi"].eq(True)
    resultado["peso_ipc"] = resultado["peso_ipc"].fillna(0.0)
    resultado["severidad"] = (
        resultado["desvio"] * resultado["peso_ipc"] * (1.0 + KVI_BOOST * resultado["es_kvi"].astype(float))
    )
    return resultado


def top_semanal(alertas: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    """Las `n` alertas de mayor severidad de cada semana, con su ranking."""
    con_rank = alertas.copy()
    con_rank["ranking"] = con_rank.groupby("semana_inicio")["severidad"].rank(
        method="first", ascending=False
    )
    top = con_rank[con_rank["ranking"] <= n].sort_values(["semana_inicio", "ranking"]).reset_index(drop=True)
    top["ranking"] = top["ranking"].astype(int)
    return top
