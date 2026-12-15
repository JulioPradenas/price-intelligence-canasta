"""Genera notebooks/04_alertas_retro.ipynb (script de apoyo, no forma parte del pipeline)."""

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
# 04 - Alertas: control de falsas alarmas y evaluación retrospectiva

Fase 10. Responde: **¿se puede emitir un top-20 semanal de alertas sin ahogarse en falsas alarmas, y
detecta eventos reales?**

`gold.alertas` junta tres tipos de alerta:

| `tipo_alerta` | Qué detecta | Cómo se dispara |
|---|---|---|
| `anomalia_precio` | movimiento semanal atípico de una serie | p-value conformal + Benjamini-Hochberg (q = 0,10) |
| `brecha_canal` | supermercado caro frente a la feria | ratio super/feria sobre su p90 rodante de 104 semanas |
| `desvio_ecm` | retail apartado del equilibrio con el mayorista | \\|ect\\| sobre su p90 rodante de 104 semanas |

Todos los umbrales son causales: usan solo semanas anteriores.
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

pd.set_option("display.width", 200, "display.max_columns", 40, "display.max_rows", 100)
sns.set_theme(style="whitegrid")

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
con = duckdb.connect(str(ROOT / "data" / "warehouse" / "pic.duckdb"), read_only=True)
alertas = con.execute("SELECT * FROM gold.alertas").df()
semana = con.execute("SELECT * FROM gold.alertas_semana").df()
print(f"alertas: {len(alertas):,}   semanas con alguna alerta: {alertas['semana_inicio'].nunique()}")
print(alertas["tipo_alerta"].value_counts().to_string())
"""
)

md(
    """
## 1. Antes y después de controlar falsas alarmas

El p-value conformal se computa por serie y se compara contra la pooled de las 52 semanas anteriores.
Sin corrección por multiplicidad, cada semana se contrastan ~1.400 series a la vez y con p < 0,05 se
esperan decenas de alertas aunque no pase nada. Con Benjamini-Hochberg a q = 0,10 por semana, la tasa
de falsos descubrimientos queda acotada.
"""
)

code(
    """
from pic.alerts.conformal import conformal_pvalues, estandarizar, residual_estacional
from pic.alerts.fdr import weekly_summary

panel = con.execute(
    '''
    SELECT serie_id, semana_inicio, log_precio FROM gold.fct_precio_semanal
    WHERE es_elegible AND log_precio IS NOT NULL
    '''
).df()
estandarizado = estandarizar(residual_estacional(panel), panel["serie_id"], panel["semana_inicio"])
pvalues = conformal_pvalues(estandarizado, panel["semana_inicio"])
resumen = weekly_summary(pvalues, panel["semana_inicio"], q=0.10)

print(f"alertas sin FDR: {int(resumen['alertas_sin_fdr'].sum()):,}")
print(f"alertas con FDR: {int(resumen['alertas_fdr'].sum()):,}")
print(f"promedio por semana: sin FDR {resumen['alertas_sin_fdr'].mean():.1f}  con FDR {resumen['alertas_fdr'].mean():.2f}")
print(f"semanas con al menos 1 alerta FDR: {int((resumen['alertas_fdr'] > 0).sum())} de {len(resumen)}")
resumen.sort_values("alertas_fdr", ascending=False).head(8).to_string(index=False)
"""
)

code(
    """
fig, ax = plt.subplots(figsize=(11, 4))
ax.bar(resumen["semana"], resumen["alertas_sin_fdr"], color="#c0392b", alpha=0.6, label="sin FDR (p < 0,05)")
ax.bar(resumen["semana"], resumen["alertas_fdr"], color="#1a5276", label="con FDR (BH, q = 0,10)")
ax.set_ylabel("alertas por semana")
ax.set_title("Alertas de anomalía de precio antes y después de Benjamini-Hochberg")
ax.legend()
plt.tight_layout()
plt.show()
"""
)

md(
    """
El resultado del control es contundente: de ~69 alertas semanales se pasa a ~0,26. Esa caída es el
precio de controlar la multiplicidad sobre 1.400 series, y es lo que hace usable el top-20.
"""
)

md(
    """
## 2. Qué tipos de alerta conviven en la tabla

La anomalía de precio es la más rara: el FDR la deja en ~0,3 alertas por semana. La brecha de canal es la
más numerosa (~34 por semana) y la que domina el top-20. El desvío del ECM aporta ~3 por semana.
"""
)

code(
    """
por_tipo = alertas["tipo_alerta"].value_counts().to_frame("alertas")
por_tipo["por_semana"] = (por_tipo["alertas"] / alertas["semana_inicio"].nunique()).round(1)
por_tipo
"""
)

code(
    """
composicion = semana.groupby(["semana_inicio", "tipo_alerta"]).size().unstack(fill_value=0)
print("Top-20 por tipo (promedio de alertas por semana):")
print(composicion.mean().round(2).to_string())
composicion.tail(5)
"""
)

md(
    """
## 3. Evaluación retrospectiva

### 3.1 Eventos de alza real

Se toman tres semanas donde la tabla registró varias anomalías del mismo producto y se contrasta contra
el precio crudo (la alerta debe corresponder a un salto real, no a un artefacto del estimador).
"""
)

code(
    """
eventos = [
    ("Arvejas verdes partidas", "2018-05-28"),
    ("Huevo blanco - Primera", "2020-03-23"),
    ("Lentejas 6mm", "2026-03-23"),
]
filas = []
for producto, fecha in eventos:
    detalle = con.execute(
        f'''
        SELECT a.entidad_id AS serie_id, a.region, a.desvio,
               p.precio_promedio_base AS precio_actual,
               p2.precio_promedio_base AS precio_prev
        FROM gold.alertas a
        JOIN gold.fct_precio_semanal p
          ON p.serie_id = a.entidad_id AND p.semana_inicio = a.semana_inicio
        LEFT JOIN gold.fct_precio_semanal p2
          ON p2.serie_id = a.entidad_id AND p2.semana_inicio = a.semana_inicio - INTERVAL 7 DAY
        WHERE a.tipo_alerta = 'anomalia_precio'
          AND a.producto = '{producto}'
          AND a.semana_inicio = DATE '{fecha}'
        '''
    ).df()
    detalle["var_pct"] = (100 * (detalle["precio_actual"] / detalle["precio_prev"] - 1)).round(1)
    detalle["evento"] = f"{producto} {fecha}"
    filas.append(detalle[["evento", "region", "precio_prev", "precio_actual", "var_pct", "desvio"]])
pd.concat(filas, ignore_index=True).to_string(index=False)
"""
)

md(
    """
Los tres eventos son alzas reales de precio: las anomalías no son ruido del estimador. Los saltos van de
15 % a 40 % en una semana.

### 3.2 Estacionalidad: cuidado con la lectura
"""
)

code(
    """
anomalias = alertas[alertas["tipo_alerta"] == "anomalia_precio"].copy()
anomalias["iso"] = anomalias["semana_inicio"].dt.isocalendar().week.astype(int)

fiestas = anomalias["iso"].isin([36, 37, 38])
print(f"anomalías en semanas ISO 36-38 (Fiestas Patrias): {int(fiestas.sum())} de {len(anomalias)}")
print(f"esperado si fueran uniformes: {len(anomalias) * 3 / 52:.1f}")
print()
print("semanas ISO con más anomalías:")
print(anomalias["iso"].value_counts().head(8).to_string())
"""
)

md(
    """
**No hay concentración en Fiestas Patrias** (2 anomalías contra ~9,8 esperadas si la distribución fuera
uniforme). La razón es que el residuo estacional resta la mediana del Δlog de cada semana ISO, así que
el alza predecible de esa semana deja de ser una anomalía. Es lo que se quiere de un detector de
anomalías: lo esperado no alerta. La contracara es que estos datos tienen un patrón estacional semanal
débil; en la mediana de Δlog por semana ISO las semanas 36-38 dan 0,0 igual que el global.
"""
)

md(
    """
## 4. Tasa de alertas

La tasa semanal es el control operativo. Se reporta por tipo: cuántas semanas de las 644 tienen al menos
una alerta y cuántas filas entran al top-20.
"""
)

code(
    """
semanas_totales = alertas["semana_inicio"].nunique()
tasa = (
    alertas.groupby("tipo_alerta")["semana_inicio"]
    .nunique()
    .div(semanas_totales)
    .round(2)
    .to_frame("fraccion_semanas_con_alerta")
)
tasa["alertas_por_semana"] = (
    alertas.groupby("tipo_alerta")["semana_inicio"].count().div(semanas_totales).round(2)
)
print(f"top-20 por semana: {len(semana):,} filas en {semana['semana_inicio'].nunique()} semanas")
tasa
"""
)

md(
    """
## 5. Conclusión y límites

El control de falsas alarmas baja las alertas de anomalía de 44.346 a 170 en todo el histórico (un factor
de ~260; 68,9 a 0,26 alertas por semana). Las tres alertas son causales y la anomalía de precio detecta
alzas reales.

Tres cautelas:

1. **Las tres alertas no tienen la misma naturaleza.** Solo la anomalía de precio pasa por un test de
   multiplicidad. La brecha de canal y el desvío del ECM son reglas p90 rodantes, sin FDR.
2. **El top-20 lo domina la brecha de canal** por volumen, no por severidad. Si se busca un top con
   mezcla de tipos, hay que estratificar o ponderar.
3. **La estacionalidad juega en contra de la lectura ingenua.** Que las Fiestas Patrias no concentren
   alertas no significa que no haya alza estacional: significa que el residuo la descuenta. Un detector
   que alertara todos los septiembres sería inútil.
"""
)

nb["cells"] = cells
destino = Path(__file__).resolve().parents[1] / "notebooks" / "04_alertas_retro.ipynb"
nbf.write(nb, str(destino))
print(f"notebook escrito: {len(cells)} celdas -> {destino}")
