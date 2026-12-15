# Price Intelligence de la canasta

[![CI](https://github.com/JulioPradenas/price-intelligence-canasta/actions/workflows/ci.yml/badge.svg)](https://github.com/JulioPradenas/price-intelligence-canasta/actions/workflows/ci.yml)

Forecasting probabilístico de precios semanales (ODEPA) por producto × región × tipo de punto, transmisión mayorista → retail y alertas con control de falsas alarmas.

Costo: USD 0 y sin tarjeta de crédito. El warehouse es DuckDB local; solo las tablas chicas de gold se publican en el sandbox de BigQuery para Looker Studio, y la API corre en Render free.

Plan: [docs/implementation-plan-price-intelligence-canasta.md](docs/implementation-plan-price-intelligence-canasta.md)

## Setup

```bash
make setup          # uv sync, carpetas, .env desde .env.example
make test
make dagster        # UI en http://localhost:3000

# Opcional, para publicar gold: proyecto GCP sin facturación en GCP_PROJECT
gcloud auth application-default login
make bq-sandbox     # dataset gold con expiración de 55 días (proyecto canasta-516112, sin facturación)
```

## Pipeline

El schedule `weekly_refresh` de Dagster corre los lunes a las 09:00 (America/Santiago) y encadena todo
el circuito: ingesta bronze (ODEPA, mindicador, INE) → `dbt build` → `gold.forecast` (entrena el champion
y registra el alias `champion` en MLflow) → `gold.transmision` → `gold.alertas` → `gold.alertas_semana`.
Encima corren los checks de frescura, drift (PSI + MASE rodante), transmisión completa y coherencia de
alertas.

Los pasos también se pueden correr a mano:

```bash
make dbt-build      # silver y gold con dbt
make forecast       # entrena el champion y publica gold.forecast
make transmision    # ECM asimétrico + NARDL por par
make alertas        # gold.alertas y gold.alertas_semana
make gold           # dbt-build + forecast + transmision + alertas
```

## API

La API sirve el snapshot `api_snapshot/*.parquet` (lo escribe el asset `api/snapshot`). No consulta el
warehouse ni carga modelos:

```bash
uv run uvicorn pic.api.main:app --reload

curl "http://127.0.0.1:8000/health"
curl "http://127.0.0.1:8000/forecast?producto=tomate&region=RM&canal=supermercado"
curl "http://127.0.0.1:8000/alertas?semana=2026-11-23"
curl "http://127.0.0.1:8000/canasta?ambito=rm"
```

Endpoints: `/health`, `/forecast`, `/alertas` (última semana por defecto), `/canasta`
(`ambito=rm|nacional`). Los filtros de producto, región y canal aceptan minúsculas, sin acentos y alias
(`region=RM`, `canal=feria`).

## Estado

| Fase | Semana | Estado |
|---|---|---|
| 1. Ingesta ODEPA consumidor | S1 | completa (bronze con 19 años, 4,18 M filas; EDA en `notebooks/01_eda_consumidor.ipynb`) |
| 2. Fuentes complementarias y cobertura | S2 | completa (mayorista, ISUP, indicadores, ponderadores IPC; ventana desde 2014-07-21, ver `docs/adr/001-ventana-entrenamiento.md`) |
| 3. Cruce consumidor ↔ mayorista | S3 | completa (187 pares en 40 productos, ver `docs/adr/002-cruce-productos.md`) |
| 4. dbt silver | S4 | completa (staging, series semanales, mayorista por unidad base, calendario y tests de calidad; `make dbt-build`) |
| 5. dbt gold | S5 | completa (panel de 1.614 series, índice de canasta, brecha de canales, 20 KVI y job semanal `weekly_refresh` con freshness checks; resultados en `docs/resultados.md`) |
| 6. Baselines y backtesting | S6 | completa (backtest rolling-origin 12x8, Naive, SeasonalNaive, AutoETS, AutoARIMA, métricas probabilísticas y MLflow; vara a superar: MASE 1,69) |
| 7. Modelo global LightGBM | S7 | completa (champion: LightGBM global, MASE 1,646 contra 1,690 de AutoARIMA, gana a SeasonalNaive en 94,5 % de las series, cobertura 80/90 % calibrada con conformal pooled; el tuning Optuna no aportó, ver `docs/adr/003-champion-modelo-global.md`) |
| 8. Reconciliación, TimesFM, registro y drift | S8 | completa (índice estable reconciliado con MinT-shrink; TimesFM 2.5 descartado en 200 KVI, MASE 1,450 vs 1,418 del champion; `gold.forecast` con p10/p50/p90 y alias MLflow `champion`; check de drift PSI(dy) + MASE rodante) |
| 9. Transmisión mayorista → retail | S9 | completa (25 pares RM × 645 semanas; ADF/KPSS, Engle-Granger rechaza 16/25; ECM asimétrico con HAC: 22/25 corrigen ambos tramos, 2 cohetes y plumas, vida media mediana 8,0 semanas; NARDL con multiplicadores dinámicos; `gold.transmision`, `notebooks/03_transmision.ipynb`) |
| 10. Alertas con control de falsas alarmas | S10 | completa (p-values conformales con calibración pooled y BH q=0,10 por semana: 44.346 → 170 alertas de anomalía; tres tipos en `gold.alertas` y top-20 en `gold.alertas_semana`; `notebooks/04_alertas_retro.ipynb`) |
