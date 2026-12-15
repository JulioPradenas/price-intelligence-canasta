"""Backtest de la reconciliación del índice de canasta estable.

    uv run python scripts/reconcile_index.py

Compara, sobre los mismos 12 orígenes, el pronóstico directo del índice contra BottomUp y MinT-shrink.
Escribe data/interim/reconcile_metricas.csv y reconcile_cv.parquet.
"""

import time
from pathlib import Path

import duckdb
import pandas as pd

from pic.forecasting.reconcile import (
    METHODS,
    build_hierarchy,
    forecast_origin,
    index_metrics,
    load_stable_contributions,
    max_aggregation_gap,
    origin_cutoffs,
)

ROOT = Path(__file__).resolve().parents[1]
INTERIM = ROOT / "data" / "interim"


def main() -> None:
    connection = duckdb.connect(str(ROOT / "data/warehouse/pic.duckdb"), read_only=True)
    try:
        bottom = load_stable_contributions(connection)
        published = connection.execute(
            """
            SELECT ambito, CAST(semana_inicio AS TIMESTAMP) AS ds, any_value(indice) AS indice
            FROM gold.fct_indice_canasta GROUP BY 1, 2
            """
        ).df()
    finally:
        connection.close()
    bottom["ds"] = pd.to_datetime(bottom["ds"])
    published["ds"] = pd.to_datetime(published["ds"])

    y_df, s_df, tags = build_hierarchy(bottom)
    gap = max_aggregation_gap(y_df, s_df)
    if gap >= 1e-6:
        raise SystemExit(f"la suma de las hojas no recupera el índice (brecha {gap})")
    products = bottom.groupby("ambito")["producto"].nunique()
    weight = bottom.drop_duplicates(["ambito", "producto"]).groupby("ambito")["peso"].sum()
    stable_index = bottom.groupby(["ambito", "ds"], as_index=False)["y"].sum().merge(published, on=["ambito", "ds"])
    correlation = {ambito: group["y"].corr(group["indice"]) for ambito, group in stable_index.groupby("ambito")}

    started = time.time()
    pieces = []
    cutoffs = origin_cutoffs(y_df["ds"])
    for index, cutoff in enumerate(cutoffs, start=1):
        pieces.append(forecast_origin(y_df, s_df, tags, cutoff))
        print(f"origen {index}/{len(cutoffs)} {cutoff.date()}", flush=True)
    forecasts = pd.concat(pieces, ignore_index=True)
    minutes = (time.time() - started) / 60
    history = y_df.set_index(["unique_id", "ds"])["y"]
    tops = forecasts["unique_id"].isin(tags["ambito"])
    forecasts.loc[tops, "Naive"] = [
        history.loc[(series, cutoff)]
        for series, cutoff in zip(forecasts.loc[tops, "unique_id"], forecasts.loc[tops, "cutoff"], strict=True)
    ]
    metrics = index_metrics(forecasts, y_df, tags, models=(*METHODS, "Naive"))
    forecasts.to_parquet(INTERIM / "reconcile_cv.parquet", index=False)
    metrics.to_csv(INTERIM / "reconcile_metricas.csv", index=False)

    print(f"productos estables: {products.to_dict()}")
    print(f"peso IPC renormalizado (suma 1): {weight.round(3).to_dict()}")
    print("correlación índice estable vs publicado:", {ambito: round(float(value), 3) for ambito, value in correlation.items()})
    print(f"brecha de agregación: {gap:.2e}  orígenes: {forecasts['cutoff'].nunique()}  minutos: {minutes:.1f}")
    shown = metrics[metrics["h"] == "todos"].assign(mase=lambda frame: frame["mase"].round(3))
    print(shown.pivot(index="ambito", columns="modelo", values="mase").to_string())
    by_horizon = metrics[(metrics["ambito"] == "todos") & (metrics["h"] != "todos")]
    print(by_horizon.pivot(index="h", columns="modelo", values="mase").round(3).to_string())


if __name__ == "__main__":
    main()
