"""Benchmark acotado de TimesFM 2.5 sobre ~200 series KVI (Fase 8, día 3).

    uv run --with 'timesfm[torch]' python scripts/bench_timesfm.py

Timebox de una sesión. No se agrega timesfm a las dependencias del proyecto: si no corre en CPU
local o el MASE no mejora al champion, se documenta el descarte en docs/resultados.md.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import duckdb
import numpy as np
import pandas as pd

from pic.forecasting.backtest import HORIZON
from pic.forecasting.metrics import evaluate
from pic.forecasting.reconcile import origin_cutoffs

ROOT = Path(__file__).resolve().parents[1]
INTERIM = ROOT / "data" / "interim"
N_SERIES = 200
CONTEXT = 256
MODEL = "TimesFM"


def kvi_series(n: int = N_SERIES) -> list[str]:
    connection = duckdb.connect(str(ROOT / "data/warehouse/pic.duckdb"), read_only=True)
    try:
        frame = connection.execute(
            """
            SELECT p.serie_id AS unique_id
            FROM gold.fct_precio_semanal AS p
            INNER JOIN silver.mapa_odepa_ipc AS mapa
                ON p.grupo = mapa.grupo_odepa AND p.producto_base = mapa.producto_odepa
            INNER JOIN silver.kvi AS kvi ON mapa.codigo_producto_ipc = kvi.codigo_producto_ipc
            WHERE p.es_elegible AND kvi.es_kvi
            GROUP BY 1
            ORDER BY any_value(kvi.ranking), unique_id
            LIMIT ?
            """,
            [n],
        ).df()
    finally:
        connection.close()
    return frame["unique_id"].tolist()


def load_model():
    import timesfm
    from timesfm import ForecastConfig

    model = timesfm.TimesFM_2p5_200M_torch.from_pretrained("google/timesfm-2.5-200m-pytorch", torch_compile=False)
    model.compile(
        ForecastConfig(
            max_context=CONTEXT,
            max_horizon=128,
            normalize_inputs=True,
            per_core_batch_size=32,
            use_continuous_quantile_head=True,
            force_flip_invariance=True,
            infer_is_positive=True,
            fix_quantile_crossing=True,
        )
    )
    return model


def forecast_origin(model, histories: list[np.ndarray], cutoff: pd.Timestamp, horizon: int = HORIZON) -> np.ndarray:
    points, _ = model.forecast(horizon=horizon, inputs=histories)
    return points[:, :horizon]


def main() -> None:
    panel = pd.read_parquet(INTERIM / "panel_nixtla.parquet")
    ids = kvi_series()
    subset = panel[panel["unique_id"].isin(ids)].copy()
    cutoffs = origin_cutoffs(subset["ds"])
    print(f"series KVI: {len(ids)}  orígenes: {len(cutoffs)}  contexto: {CONTEXT}")

    started = time.time()
    model = load_model()
    load_minutes = (time.time() - started) / 60
    print(f"modelo cargado en {load_minutes:.1f} min", flush=True)

    histories = {
        unique_id: group.sort_values("ds").set_index("ds")["y"].astype(float)
        for unique_id, group in subset.groupby("unique_id", sort=False)
    }
    pieces = []
    infer_started = time.time()
    for index, cutoff in enumerate(cutoffs, start=1):
        inputs = []
        for unique_id in ids:
            history = histories[unique_id]
            context = history[history.index <= cutoff].to_numpy()
            if len(context) < 8:
                context = np.pad(context, (8 - len(context), 0), constant_values=context[0] if len(context) else 0.0)
            inputs.append(context[-CONTEXT:])
        points = forecast_origin(model, inputs, cutoff)
        future = pd.date_range(pd.Timestamp(cutoff) + pd.Timedelta(days=7), periods=HORIZON, freq="7D")
        for series_index, unique_id in enumerate(ids):
            for step, ds in enumerate(future):
                pieces.append((unique_id, ds, cutoff, float(points[series_index, step])))
        print(f"origen {index}/{len(cutoffs)} {cutoff.date()}", flush=True)
    forecasts = pd.DataFrame(pieces, columns=["unique_id", "ds", "cutoff", MODEL])
    observed = subset[["unique_id", "ds", "y"]]
    forecasts = forecasts.merge(observed, on=["unique_id", "ds"], how="left")
    minutes = (time.time() - infer_started) / 60

    metrics = evaluate(forecasts, subset, [MODEL], levels=())
    metrics.to_csv(INTERIM / "timesfm_metricas.csv", index=False)
    forecasts.to_parquet(INTERIM / "timesfm_cv.parquet", index=False)
    overall = metrics.loc[metrics["h"] == "todos", "mase"].iloc[0]
    print(f"MASE TimesFM: {overall:.3f}  minutos inferencia: {minutes:.1f}  carga: {load_minutes:.1f}")
    print(metrics.filter(regex="^(modelo|h|mase)").round(3).to_string(index=False))


if __name__ == "__main__":
    main()
