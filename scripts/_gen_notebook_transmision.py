"""Genera notebooks/03_transmision.ipynb (script de apoyo, no forma parte del pipeline)."""

from pathlib import Path

import nbformat as nbf

nb = nbf.v4.new_notebook()
nb.metadata = {
    "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
    "language_info": {
        "codemirror_mode": {"name": "ipython", "version": 3},
        "file_extension": ".py",
        "mimetype": "text/x-python",
        "name": "python",
        "nbconvert_exporter": "python",
        "pygments_lexer": "ipython3",
        "version": "3.12.13",
    },
}

cells = []


def md(text: str) -> None:
    cells.append(nbf.v4.new_markdown_cell(text.strip()))


def code(text: str) -> None:
    cells.append(nbf.v4.new_code_cell(text.strip()))


md(
    """
# 03 - Transmisión de precios del mayorista al consumidor

Fase 9, días 2-5. Responde: **¿cuánto, con qué velocidad y con qué simetría se traspasa un cambio de
precio del mayorista al consumidor?** Sobre los 25 pares producto × unidad × canal de la Región
Metropolitana, con 645 semanas entre 2014-07-21 y 2026-11-23.

Se usan dos modelos que miden dimensiones **distintas**, y por eso no coinciden:

| Modelo | Qué mide | Dónde está la asimetría |
|---|---|---|
| ECM asimétrico (día 4) | Velocidad de corrección del error de equilibrio | En las semanas que tarda en volver |
| NARDL (día 5) | Elasticidad de largo plazo | En el nivel al que finalmente llega |

Un producto puede subir rápido y bajar lento **llegando al mismo nivel**: eso es «cohetes y plumas» en
sentido estricto. Y puede llegar a niveles distintos según la dirección, con velocidad parecida. Son
fenómenos separables, y este notebook los muestra por separado.
"""
)

code(
    """
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from pic.transmission.nardl import nardl
from pic.transmission.pairs import build_pairs

pd.set_option("display.width", 200, "display.max_columns", 40, "display.max_rows", 100)
sns.set_theme(style="whitegrid")

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
con = duckdb.connect(str(ROOT / "data/warehouse/pic.duckdb"), read_only=True)
data = build_pairs(con)
tabla = con.execute("SELECT * FROM gold.transmision").df()
print(f"pares: {len(tabla)}   semanas por par: {sorted(data.groupby('unique_id').size().unique())}")
"""
)

md(
    """
## 1. El resultado en una tabla

`gold.transmision` tiene una fila por par, con las columnas del ECM y las del NARDL conviviendo.
"""
)

code(
    """
validos = tabla[tabla["corrige_ambos_tramos"]]
# La cointegración no está en gold.transmision: se recalcula para no confundir "tiene beta estimada"
# (25 pares, siempre hay una regresión) con "rechaza la no cointegración" (16).
from pic.transmission.cointegration import cointegration_table

coint = cointegration_table(data)
resumen = pd.Series({
    "pares": len(tabla),
    "rechazan no cointegración (Engle-Granger)": int(coint["eg_rechaza"].sum()),
    "rechazan (Johansen, contaminado por rango 2)": int(coint["johansen_rechaza"].sum()),
    "  ... Johansen con rango 2 (ambas estacionarias)": int((coint["rango"] == 2).sum()),
    "corrigen ambos tramos (ECM)": int(tabla["corrige_ambos_tramos"].sum()),
    "vida media mediana de esos pares (semanas)": round(float(validos["vida_media"].median()), 1),
    "asimétricos en velocidad, Wald crudo (ECM)": int(tabla["asimetrico"].sum()),
    "  ... de los cuales válidos (corrigen ambos)": int((tabla["asimetrico"] & tabla["corrige_ambos_tramos"]).sum()),
    "cohetes y plumas, Wald crudo (ECM)": int(tabla["cohetes_y_plumas"].sum()),
    "  ... de los cuales válidos (corrigen ambos)": int((tabla["cohetes_y_plumas"] & tabla["corrige_ambos_tramos"]).sum()),
    "plumas y cohetes (ECM)": int((tabla["direccion"] == "baja mas rapido (plumas y cohetes)").sum()),
    "asimétricos en nivel (NARDL, Wald + 10 %)": int(tabla["asimetrico_con_umbral"].sum()),
})
resumen.to_frame("valor")
"""
)

md(
    """
El conteo tiene dos niveles y conviene no mezclarlos. El Wald del ECM rechaza la simetría en **5** pares,
pero tres de ellos tienen el coeficiente de subida **positivo**, lo que significa divergencia y no
transmisión: `Tomate|kg|Supermercado` (p = 0,0002), `Pepino ensalada|unidad|Feria libre` (p = 0,0081) y
`Coliflor|unidad|Supermercado` (p = 0,0363). Quedan **2 válidos**: `Manzana|kg|Supermercado` y
`Tomate|kg|Feria libre`. En ambos la velocidad de subida es muy superior a la de bajada (5,2 vs 17,5
semanas, y 1,9 vs 11,5 semanas).

El **NARDL** marca otros 2 pares distintos: `Coliflor|unidad|Supermercado` y `Espinaca|kg|Supermercado`,
con un multiplicador de largo plazo 12-13 % mayor para las alzas que para las bajas.

Que los dos modelos no coincidan era esperable, porque miden dimensiones distintas. Manzana y tomate son
cohetes y plumas **clásicos**: llegan al mismo nivel de largo plazo, pero suben rápido y bajan lento.
Coliflor y espinaca llegan a niveles distintos con velocidad parecida. Confundir ambas cosas es el error
habitual al leer estos modelos.
"""
)

md(
    """
## 2. Cohetes y plumas: misma meta, distinta velocidad

La vida media dice cuántas semanas tarda en cerrarse la mitad de una desviación. Para los dos pares que
el ECM marca como asimétricos, la brecha entre subir y bajar es de 3 a 6 veces.
"""
)

code(
    """
# El eje se recorta a 60 semanas y las barras que lo superan se marcan con un punto y su valor.
LIMITE = 60.0
velocidad = tabla[tabla["corrige_ambos_tramos"]].sort_values("vida_media")
fig, ax = plt.subplots(figsize=(9, 8))
y = np.arange(len(velocidad))
for offset, columna, color, etiqueta in (
    (-0.2, "vida_media_sube", "#c0392b", "sube"),
    (0.2, "vida_media_baja", "#2980b9", "baja"),
):
    valores = velocidad[columna].clip(upper=LIMITE)
    ax.barh(y + offset, valores, height=0.4, color=color, label=etiqueta)
    for posicion, valor_real in zip(y, velocidad[columna]):
        if valor_real > LIMITE:
            ax.plot(LIMITE + 1.5, posicion + offset, marker=">", color=color, markersize=7, clip_on=False)
            ax.annotate(
                f"{valor_real:.0f}" if np.isfinite(valor_real) else "no converge",
                (LIMITE + 2.5, posicion + offset),
                fontsize=6.5,
                va="center",
                color=color,
            )
ax.set_yticks(y)
ax.set_yticklabels(velocidad["unique_id"], fontsize=8)
ax.axvline(velocidad["vida_media"].median(), color="grey", ls="--", lw=1, label="mediana")
ax.set_xlim(0, LIMITE + 22)
ax.set_xlabel("semanas para cerrar la mitad de la desviación (eje cortado en 60; flecha = valor real)")
ax.set_title("Velocidad de ajuste por tramo: ECM asimétrico")
ax.legend(loc="lower right")
plt.tight_layout()
plt.show()
"""
)

md(
    """
## 3. Asimetría de largo plazo: el multiplicador del NARDL

El multiplicador acumulado m_h responde: si el mayorista sube 1 % de forma permanente, ¿cuánto sube el
consumidor al cabo de h semanas? El NARDL separa la respuesta a alzas (rojo) de la respuesta a bajas
(azul). La asíntota es θ/(−ρ), el valor de largo plazo.

Se grafican los dos pares con asimetría de nivel sobre el umbral del 10 % y, como contraste, un par
simétrico.
"""
)

code(
    """
destacados = [
    ("Coliflor|unidad|Supermercado", "asimétrico: 13,5 % más en alzas"),
    ("Espinaca|kg|Supermercado", "asimétrico: 12,3 % más en alzas"),
    ("Lechuga|unidad|Feria libre", "simétrico"),
]
fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
for ax, (uid, nota) in zip(axes, destacados):
    r = nardl(data[data["unique_id"] == uid], horizon=40)
    m = r.tabla_multiplicadores(horizon=40)
    ax.plot(m["h"], m["multiplicador_pos"], color="#c0392b", lw=2, label="alza del mayorista")
    ax.plot(m["h"], m["multiplicador_neg"], color="#2980b9", lw=2, label="baja del mayorista")
    ax.axhline(r.multiplicador_pos_largo_plazo, color="#c0392b", ls=":", lw=1)
    ax.axhline(r.multiplicador_neg_largo_plazo, color="#2980b9", ls=":", lw=1)
    ax.set_title(f"{uid}\\n{nota}", fontsize=9)
    ax.set_xlabel("semanas")
    ax.set_ylabel("multiplicador acumulado")
    ax.legend(fontsize=7)
plt.suptitle("Multiplicadores dinámicos: nivel de largo plazo por dirección", y=1.02)
plt.tight_layout()
plt.show()
"""
)

code(
    """
tabla.loc[
    tabla["unique_id"].isin([d[0] for d in destacados]),
    ["unique_id", "rho", "mult_lp_pos", "mult_lp_neg", "mult_24_pos", "asimetria_relativa",
     "asimetrico_con_umbral"],
].assign(asimetria_pct=lambda d: (100 * d["asimetria_relativa"]).round(1)).to_string(index=False)
"""
)

md(
    """
## 4. Una advertencia sobre el test de asimetría del NARDL

El Wald de largo plazo del NARDL **no sirve como veredicto** en este diseño, y conviene verlo en los
datos. Las sumas parciales de las alzas y las bajas están correlacionadas en −0,99, así que θ⁺ y θ⁻ se
estiman con correlación de 0,9999. El error estándar de su diferencia queda unas 70 veces por debajo de
los errores estándar individuales, y el test declara «significativo» cualquier diferencia de cuarto
decimal.

Los coeficientes de abajo lo muestran: para tomate de feria libre difieren en 0,0028 sobre 0,3164, es
decir un 0,9 %, con p = 0,0000.
"""
)

code(
    """
comparacion = tabla[["unique_id", "theta_pos", "theta_neg", "asimetria_relativa", "p_wald_largo_plazo"]].copy()
comparacion["diferencia_abs"] = (comparacion["theta_pos"] - comparacion["theta_neg"]).abs()
comparacion["p_wald_solo"] = comparacion["p_wald_largo_plazo"] < 0.05
comparacion["con_umbral_10pct"] = tabla["asimetrico_con_umbral"]

print(f"El Wald solo marca {int(comparacion['p_wald_solo'].sum())} de {len(comparacion)} pares como asimétricos.")
print(f"Con el umbral económico del 10 % quedan {int(comparacion['con_umbral_10pct'].sum())}.")
print(f"Diferencia mediana entre θ⁺ y θ⁻: {comparacion['diferencia_abs'].median():.4f}")
comparacion.sort_values("asimetria_relativa", key=abs, ascending=False).head(6).to_string(index=False)
"""
)

md(
    """
Por eso `gold.transmision` trae dos veredictos: `asimetrico` (el Wald del NARDL, para trazabilidad) y
`asimetrico_con_umbral`, que exige además que la diferencia relativa entre multiplicadores supere el
10 %. Solo el segundo se usa para concluir.
"""
)

md(
    """
## 5. Qué no se puede afirmar

Tres cautelas que conviene tener presentes antes de usar estos números:

1. **La cointegración es débil.** Engle-Granger rechaza en 16 de 25 pares, pero Johansen rechaza en 25
   de 25 por un motivo que no es cointegración fuerte: en 19 pares devuelve rango 2, o sea «ambas series
   estacionarias». El ratio de varianza lo explica: los niveles tienen mediana 3,2 cuando un paseo
   aleatorio puro con 645 semanas daría ≈ 14,7. Las series son muy persistentes pero revierten, y por eso
   el spread revierte en buena medida por construcción.

2. **Los supermercados corrigen muy lento.** La mitad de los pares de supermercado tiene vida media
   sobre 20 semanas y varios superan las 60. Con 24 semanas de horizonte la trayectoria todavía no
   alcanzó el largo plazo, y por eso se reporta el valor analítico θ/(−ρ) y no el último punto.

3. **Solo 2 pares por modelo pasan los filtros.** Sobre 25 pares es un resultado delgado: describe la
   RM en 12 años, no una regularidad universal.
"""
)

code(
    """
consulta = (
    "SELECT unique_id, "
    "round(vida_media, 1) AS vida_media_semanas, "
    "round(beta_largo_plazo, 3) AS elasticidad_lp "
    "FROM gold.transmision "
    "WHERE corrige_ambos_tramos "
    "ORDER BY vida_media DESC "
    "LIMIT 8"
)
con.execute(consulta).df().to_string(index=False)
"""
)

md(
    """
## 6. Conclusión

El traspaso del mayorista al consumidor en la RM es **mayormente simétrico y lento**. De 25 pares, 22
corrigen ambos tramos, con una vida media mediana de 8,0 semanas entre esos 22 (9,0 si se incluyen los
tres divergentes).

Las excepciones son pocas pero nítidas, y son de dos tipos que no hay que mezclar:

- **Velocidad (cohetes y plumas):** manzana y tomate de feria libre. Suben en 5 y 2 semanas lo que
  tardan 17 y 11 en bajar, y llegan al mismo nivel. Es el patrón clásico de asimetría de ajuste.
- **Nivel:** coliflor y espinaca de supermercado, con 12-13 % más de traspaso en las alzas. La
  diferencia es pequeña en términos absolutos (0,02 sobre 0,16) y se detecta solo con el umbral
  económico, porque el Wald de este diseño no distingue señal de ruido.

Tres pares tienen el coeficiente de subida positivo, lo que implica divergencia y no transmisión
(`Tomate|kg|Supermercado`, `Pepino ensalada|unidad|Feria libre`, `Coliflor|unidad|Supermercado`). Su
Wald es significativo y aun así no se cuentan como asimetría: por eso existe `corrige_ambos_tramos`.
"""
)

nb["cells"] = cells
destino = Path(__file__).resolve().parents[1] / "notebooks" / "03_transmision.ipynb"
nbf.write(nb, str(destino))
print(f"notebook escrito: {len(cells)} celdas -> {destino}")
