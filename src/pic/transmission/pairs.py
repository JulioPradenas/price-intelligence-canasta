"""Series semanales pareadas mayorista → retail para el análisis de transmisión.

Un par es un (producto, unidad base, canal) de la Región Metropolitana con precio mayorista y precio
retail en la misma semana. Solo entran pares de confianza alta o media (ADR 002) y series elegibles del
panel gold, para que ambas series cubran la misma ventana estable desde 2014-07-21.

Los modelos trabajan en logaritmo del precio: la transmisión se mide en variaciones porcentuales y el
ECM queda en elasticidades. `pairs_frame` devuelve una fila por semana y par con `log_retail` y
`log_mayor`, y `complete_grid` rellena las semanas faltantes para que ADF, KPSS y los rezagos tengan
una grilla regular.
"""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd

REGION = "Región Metropolitana de Santiago"
CHANNELS = ("Supermercado", "Feria libre")
FREQ = "W-MON"
# Ventana estable del panel (ADR 001) y mínimo del plan: 3 años de semanas con dato.
START = pd.Timestamp("2014-07-21")
MIN_WEEKS = 156

PAIRS_QUERY = """
    WITH mayorista AS (
        SELECT
            m.producto_consumidor AS producto,
            m.unidad_base,
            s.semana_inicio,
            s.precio_mayorista_base AS precio_mayor
        FROM silver.int_mayorista_semanal AS s
        INNER JOIN (
            SELECT DISTINCT producto_consumidor, unidad_base
            FROM silver.cruce_productos
            WHERE confianza IN ('alta', 'media')
        ) AS m ON m.producto_consumidor = s.producto_consumidor
        WHERE s.region = ? AND s.precio_mayorista_base > 0
    ),
    retail AS (
        SELECT
            r.producto_base AS producto,
            r.unidad_base,
            r.tipo_punto AS canal,
            CAST(r.semana_inicio AS TIMESTAMP) AS ds,
            r.precio_promedio_base AS precio_retail
        FROM gold.fct_precio_semanal AS r
        WHERE r.region = ?
            AND r.es_elegible
            AND r.tipo_punto IN ('Supermercado', 'Feria libre')
            AND r.precio_promedio_base > 0
            -- ADR 002: cruce a nivel producto base y calidad Primera. Donde el producto no distingue
            -- calidad (la columna viene nula), se conserva la serie tal como está.
            AND (r.calidad = 'Primera' OR r.calidad IS NULL)
    )
    SELECT
        r.producto,
        r.unidad_base,
        r.canal,
        r.ds,
        -- Varias variedades del mismo producto se resumen con la mediana del precio base.
        median(r.precio_retail) AS precio_retail,
        any_value(m.precio_mayor) AS precio_mayor
    FROM retail AS r
    INNER JOIN mayorista AS m
        ON m.producto = r.producto
        AND m.unidad_base = r.unidad_base
        AND m.semana_inicio = r.ds
    GROUP BY r.producto, r.unidad_base, r.canal, r.ds
    ORDER BY r.producto, r.unidad_base, r.canal, r.ds
"""


@dataclass(frozen=True)
class Pair:
    """Identidad de un par: producto, unidad base y canal retail."""

    producto: str
    unidad_base: str
    canal: str

    @property
    def unique_id(self) -> str:
        return f"{self.producto}|{self.unidad_base}|{self.canal}"

    @classmethod
    def parse(cls, unique_id: str) -> "Pair":
        producto, unidad_base, canal = unique_id.split("|")
        return cls(producto, unidad_base, canal)


def load_pairs(connection: duckdb.DuckDBPyConnection, region: str = REGION) -> pd.DataFrame:
    """Pares crudos (solo semanas con ambos precios) desde el warehouse."""
    frame = connection.execute(PAIRS_QUERY, [region, region]).df()
    frame["ds"] = pd.to_datetime(frame["ds"])
    return frame


def complete_grid(frame: pd.DataFrame) -> pd.DataFrame:
    """Reindexa cada par a la grilla semanal de su ventana e interpola los huecos de ambas series.

    Un hueco se interpola solo si es interior; las semanas sin dato al inicio o al final del par quedan
    fuera, porque extrapolar precios inflaría la cobertura donde en realidad no hay observación.
    """
    pieces = []
    for (producto, unidad_base, canal), part in frame.groupby(["producto", "unidad_base", "canal"], sort=True):
        ordered = part.sort_values("ds").set_index("ds")
        grid = pd.date_range(ordered.index.min(), ordered.index.max(), freq=FREQ)
        retail = ordered["precio_retail"].reindex(grid).interpolate(method="time")
        mayor = ordered["precio_mayor"].reindex(grid).interpolate(method="time")
        piece = pd.DataFrame({"ds": grid, "precio_retail": retail.to_numpy(), "precio_mayor": mayor.to_numpy()})
        piece["es_imputado"] = ordered["precio_retail"].reindex(grid).isna().to_numpy()
        piece["producto"] = producto
        piece["unidad_base"] = unidad_base
        piece["canal"] = canal
        pieces.append(piece)
    filled = pd.concat(pieces, ignore_index=True)
    return filled.dropna(subset=["precio_retail", "precio_mayor"]).reset_index(drop=True)


def pairs_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Añade `unique_id` y los logaritmos de ambos precios."""
    data = frame.copy()
    data["unique_id"] = (
        data["producto"] + "|" + data["unidad_base"] + "|" + data["canal"]
    )
    data["log_retail"] = np.log(data["precio_retail"].astype(float))
    data["log_mayor"] = np.log(data["precio_mayor"].astype(float))
    return data


def eligible_pairs(
    frame: pd.DataFrame,
    min_weeks: int = MIN_WEEKS,
    start: pd.Timestamp = START,
) -> list[Pair]:
    """Pares con ventana suficiente y sin huecos imputados, ordenados por nombre.

    El criterio es el del plan: al menos 3 años de semanas con dato (156) y cobertura que empiece en la
    ventana estable del ADR 001, para que todos los pares se comparen sobre el mismo período.
    """
    result = []
    for (producto, unidad_base, canal), part in frame.groupby(["producto", "unidad_base", "canal"], sort=True):
        observed = part[~part["es_imputado"]] if "es_imputado" in part.columns else part
        if len(observed) < min_weeks:
            continue
        if observed["ds"].min() > start:
            continue
        result.append(Pair(producto, unidad_base, canal))
    return result


def build_pairs(connection: duckdb.DuckDBPyConnection, region: str = REGION) -> pd.DataFrame:
    """Cadena completa: cargar, completar grilla, añadir logs y filtrar pares elegibles."""
    raw = load_pairs(connection, region)
    filled = complete_grid(raw)
    data = pairs_frame(filled)
    keep = {pair.unique_id for pair in eligible_pairs(data)}
    return data[data["unique_id"].isin(keep)].reset_index(drop=True)
