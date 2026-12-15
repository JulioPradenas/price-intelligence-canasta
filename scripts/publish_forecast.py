"""Ajusta el champion con todo el histórico, registra el alias `champion` y escribe gold.forecast.

    uv run python scripts/publish_forecast.py

p10/p50/p90 cubren las 8 semanas posteriores a la última semana observada. Los anchos son los del backtest conformal.
La lógica vive en `pic.forecasting.publish`; el asset de Dagster `gold.forecast` usa la misma.
"""

from pathlib import Path

import duckdb

from pic.forecasting.publish import publish_champion

ROOT = Path(__file__).resolve().parents[1]
INTERIM = ROOT / "data" / "interim"


def main() -> None:
    connection = duckdb.connect(str(ROOT / "data" / "warehouse" / "pic.duckdb"))
    try:
        forecast = publish_champion(connection, INTERIM)
        rows = connection.execute("SELECT count(*), count(DISTINCT unique_id) FROM gold.forecast").fetchone()
    finally:
        connection.close()
    print(f"gold.forecast: {rows[0]} filas, {rows[1]} series, corte {forecast['cutoff'].iloc[0].date()}")
    print(forecast.groupby("h")[["p10", "p50", "p90"]].median().round(1).to_string())


if __name__ == "__main__":
    main()
