# Price Intelligence de la canasta

[![CI](https://github.com/JulioPradenas/price-intelligence-canasta/actions/workflows/ci.yml/badge.svg)](https://github.com/JulioPradenas/price-intelligence-canasta/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/Tests-322%20passing-brightgreen)](tests)
![Status](https://img.shields.io/badge/status-complete-brightgreen)

Forecasting probabilístico de precios semanales (ODEPA) por producto × región × tipo de punto, transmisión mayorista → retail y alertas con control de falsas alarmas.

**Estado: completo (fase 12).** 1.614 series · MASE 1,647 vs 1,690 de AutoARIMA · 322 tests · CI verde · API y dashboard en vivo.

**Demo en vivo:** [Dashboard](https://price-intelligence-canasta-api.onrender.com/dashboard) · [API / documentación](https://price-intelligence-canasta-api.onrender.com/docs) · [Guía de demo](docs/guia-demo.md)

Costo: USD 0 y sin tarjeta de crédito. El warehouse es DuckDB local; solo las tablas chicas de gold se publican en el sandbox de BigQuery, y la API corre en Render free.

Plan original: [docs/implementation-plan-price-intelligence-canasta.md](docs/implementation-plan-price-intelligence-canasta.md)

## Setup

```bash
make setup          # uv sync, carpetas, .env desde .env.example
make test
make dagster        # UI en http://localhost:3000

# Opcional, para publicar gold: proyecto GCP sin facturación en GCP_PROJECT
gcloud auth application-default login
make bq-sandbox     # dataset gold con expiración de 55 días (proyecto canasta-516112, sin facturación)

# Opcional, para el resumen semanal con Gemini: GEMINI_API_KEY en .env
# Se crea en https://aistudio.google.com/app/apikey; si falta, el resumen usa una plantilla validada
```

El pipeline está versionado y corre en este Mac con `data/warehouse`, `data/interim` y `.env` locales; esos
datos y credenciales no se versionan. La API y el dashboard leen el snapshot versionado (`api_snapshot/`),
así que se pueden revisar sin correr el pipeline. Para ejecutarlo localmente: `make setup` y `make weekly`;
los targets usan `.venv/bin` para que la demo no dependa de `uv`.

## Arquitectura

```mermaid
flowchart LR
    SCHED["LaunchAgent · make weekly"] --> DAG["Dagster · weekly_refresh"]
    DAG --> SRC["ODEPA · INE · mindicador"]
    SRC --> BRONZE[("bronze DuckDB")]
    BRONZE --> DBT["dbt · silver/gold"]
    DBT --> GOLD[("fct_precio_semanal · canasta · brecha")]
    GOLD --> FCST["LightGBM global · 8 semanas + MLflow"]
    GOLD --> TRANS["ECM/NARDL · transmisión"]
    GOLD --> ALERT["Conformal + FDR · alertas"]
    GOLD --> SNAP[("api_snapshot · parquet + resumen")]
    FCST --> SNAP
    TRANS --> SNAP
    ALERT --> SNAP
    SNAP --> API["FastAPI · Render"]
    API --> DASH["Dashboard /dashboard"]
    GOLD --> BQ[("BigQuery sandbox")]
    FCST --> BQ
    TRANS --> BQ
    ALERT --> BQ
```

El batch corre en el Mac (LaunchAgent/Dagster); la API y el dashboard corren en Render y leen el
snapshot; BigQuery es una copia opcional de las tablas chicas de gold.

## Pipeline

El schedule `weekly_refresh` de Dagster corre los lunes a las 09:00 (America/Santiago) y encadena todo
el circuito: ingesta bronze (ODEPA, mindicador, INE) → `dbt build` → `gold.forecast` (entrena el champion
y registra el alias `champion` en MLflow) → `gold.transmision` → `gold.alertas` → `gold.alertas_semana`
→ `api.snapshot` → (`api.resumen` y `publish.bq_sandbox`). Encima corren los checks de frescura, drift (PSI + MASE rodante),
transmisión completa, coherencia de alertas y tamaño del snapshot.

Última corrida completa: **15-dic-2026** (partición 2026). La primera corrida manual tardó ~7,5 min por los reintentos de `mindicador`; las corridas vía LaunchAgent tardaron ~2,5–3 min. El panel quedó en la semana
**2026-12-07**. `mindicador.cl` no respondió; el asset de indicadores reutilizó las 573 filas existentes
(dólar al 2026-11-30); impacta solo el horizonte h=8. El job terminó igual. Detalle en `docs/resultados.md`.

Los pasos también se pueden correr a mano:

```bash
make dbt-build      # silver y gold con dbt
make forecast       # entrena el champion y publica gold.forecast
make transmision    # ECM asimétrico + NARDL por par
make alertas        # gold.alertas y gold.alertas_semana
make summary        # resumen semanal (Gemini si hay GEMINI_API_KEY; si no, plantilla)
make gold           # dbt-build + forecast + transmision + alertas
```

## Automatización semanal (macOS)

El LaunchAgent `com.priceintelligence.canasta.weekly` corre `weekly_refresh` todos los lunes a las 09:00
(hora local del Mac). Usa las mismas particiones que el schedule de Dagster (año en curso y, en las dos
primeras semanas de enero, también el anterior):

```bash
make install-weekly    # instala el LaunchAgent (escribe en ~/Library/LaunchAgents)
make weekly-dry-run    # muestra las particiones sin correr el job
make weekly            # ejecución manual; pasar --no-push no publica el snapshot
make uninstall-weekly  # quita el agente
```

El runner es `scripts/run_weekly_refresh.py`; usa `.venv`, `.env` y las credenciales ADC de GCP. Al
terminar, si `api_snapshot/` cambió, lo commitea y lo pushea **solo** cuando el repo está en `main`, sin
cambios locales fuera del snapshot y sin commits locales sin pushear; Render redespliega la API. Si no
se cumple esa condición, deja el snapshot local y lo registra en el log. Los logs del agente quedan en
`.dagster_home/weekly_refresh.out` y `.err`; el estado se consulta con
`launchctl print gui/$(id -u)/com.priceintelligence.canasta.weekly`.

Requiere que el Mac esté encendido y con la sesión iniciada; launchd ejecuta el trabajo al despertar si
se perdió el horario. No se usa GitHub Actions porque el pipeline necesita el warehouse DuckDB local, los
artefactos de backtesting (no versionados) y las credenciales de BigQuery. La integración se probó con
`launchctl kickstart` (exit 0, 145–192 s); el auto-push real dejó el commit `719a2e8` con el repo limpio.

## Servicios locales para la demo

```bash
make api       # API local en http://127.0.0.1:8000 (documentación en /docs)
make dagster   # UI de Dagster en http://127.0.0.1:3000
make mlflow    # UI de MLflow en http://127.0.0.1:5001 (el puerto 5000 lo usa AirPlay en macOS)
make summary   # regenera api_snapshot/resumen_semanal.json desde el snapshot
```

`make dagster` y `make mlflow` levantan servidores en primer plano; se cortan con Ctrl+C. La API local
lee el snapshot y sirve los mismos endpoints que Render, además del dashboard en `/dashboard`.

## Publicación en BigQuery (opcional)

El asset `publish/bq_sandbox` publica seis tablas chicas de gold en el dataset `gold` del sandbox de
BigQuery: `forecast`, `alertas`, `alertas_semana`, `fct_indice_canasta`, `fct_brecha_canal` y
`transmision`. Cada tabla se exporta a parquet y se sube con un load job `WRITE_TRUNCATE`; después se le
fija una expiración de 55 días (el sandbox corta a los 60). La carga total ronda 7,4 MB; se excluye
`gold.fct_precio_semanal` (28,7 MB) para cuidar la cuota gratuita de 10 GiB. La última publicación
(15-dic-2026, dentro de la corrida completa) dejó 6 tablas, 319.486 filas, 7,41 MB y expiración al
8-feb-2027.

Sin `GCP_PROJECT` el asset se omite y el job local sigue en verde. Para publicar:

```bash
gcloud auth application-default login
make bq-sandbox     # crea el dataset gold con expiración por defecto de 55 días
make dagster        # y correr weekly_refresh, o materializar publish/bq_sandbox
```

## API

API pública: <https://price-intelligence-canasta-api.onrender.com> (plan free; el primer request tras
inactividad puede tardar ~1 min). Sirve el snapshot `api_snapshot/*.parquet` (lo escribe el asset
`api/snapshot`); no consulta el warehouse ni carga modelos:

```bash
make api            # uvicorn pic.api.main:app --reload

curl "http://127.0.0.1:8000/health"
curl "http://127.0.0.1:8000/forecast?producto=tomate&region=RM&canal=supermercado"
curl "http://127.0.0.1:8000/alertas?semana=2026-12-07"
curl "http://127.0.0.1:8000/canasta?ambito=rm"
curl "http://127.0.0.1:8000/resumen"
```

Endpoints: `/health`, `/forecast`, `/alertas` (última semana por defecto), `/canasta`
(`ambito=rm|nacional`) y `/resumen`. Los filtros de producto, región y canal aceptan minúsculas, sin
acentos y alias (`region=RM`, `canal=feria`).

`/resumen` devuelve el resumen semanal generado por Gemini. Si `GEMINI_API_KEY` no está configurada o la
respuesta cita números que no están en el input, se usa una plantilla validada. El input (índice de
canasta + top-20 de alertas) queda en `api_snapshot/resumen_semanal.json`; la validación está en
`pic.summary.weekly`.

## Dashboard local

El dashboard se sirve desde la misma API, sin frontend separado ni CDN. `/` redirige a `/dashboard` y
las cuatro páginas son:

| Ruta | Contenido |
|---|---|
| `/dashboard` | índice nacional y RM (últimas 104 semanas) con banda de rango móvil de 52 semanas, KPIs y resumen semanal |
| `/dashboard/kvi` | subíndice de los 20 productos KVI, tabla de productos y KVIs en el top-20 |
| `/dashboard/brecha` | ratio supermercado/feria por región, productos sobre su p90 y mayores brechas |
| `/dashboard/alertas` | evolución semanal por tipo y tabla del top-20 |

KVI (Key Value Items) son los 20 productos clave por peso y frecuencia de compra (49,5 % del peso de
alimentos; 1.115 de 1.614 series); la canasta los usa para priorizar alertas.

El dashboard lee el snapshot (`api_snapshot/`), así que se actualiza con el mismo pipeline y redeploy que
la API. En Render queda en <https://price-intelligence-canasta-api.onrender.com/dashboard>; localmente se
abre en `http://127.0.0.1:8000/dashboard` después de `make api`.

Capturas full-page del corte 2026-12-07: [índice](docs/screenshots/dashboard-indice.png),
[KVIs](docs/screenshots/dashboard-kvi.png), [brecha](docs/screenshots/dashboard-brecha.png) y
[top-20](docs/screenshots/dashboard-alertas.png).

![Dashboard — índice](docs/screenshots/dashboard-indice.png)

El deploy usa `render.yaml` (runtime Python nativo, plan free) con un `requirements-api.txt` que instala
solo FastAPI, uvicorn, pandas y pyarrow. El servicio arranca con
`uvicorn pic.api.main:app --app-dir src --host 0.0.0.0 --port $PORT` y expone `/health` como health
check. Está desplegado y conectado a `main`; cada push redeploya. El snapshot versionado en `api_snapshot/`
viaja con el repo.

## Resultados

Corte de evaluación: **2026-11-23** (backtesting y retrospectivas). El corte vivo tras la corrida del
15-dic-2026 es **2026-12-07**. El backtest del modelo global usa 11 orígenes y 1.614 series (135.576
pronósticos); MASE menor es mejor.

| Modelo | MASE | Cobertura 80 % | Cobertura 90 % |
|---|---|---|---|
| Naive | 1,818 | 80,3 % | 90,1 % |
| SeasonalNaive | 3,517 | 79,6 % | 88,6 % |
| AutoETS | 1,712 | 79,7 % | 89,8 % |
| AutoARIMA | 1,690 | 79,8 % | 89,8 % |
| **LightGBM global** | **1,647** | **79,8 %** | **89,8 %** |

El champion tuneado queda en 1,646 vs 1,647: el tuning no cambia el resultado. Gana a AutoARIMA en
50,9 % de las series y a SeasonalNaive en 94,5 %. Detalle por horizonte y por segmento en
[docs/resultados.md](docs/resultados.md).

| Bloque | Resultado |
|---|---|
| Transmisión | 25 pares RM × 645 semanas; Engle-Granger rechaza 16/25; el ECM corrige ambos tramos en 22/25; 2 pares con asimetría válida; vida media mediana 8,0 semanas. |
| Alertas | 44.346 alertas de anomalía sin FDR → 170 con BH q=0,10 por semana; 3 tipos; top-20 semanal. |
| Tablas vivas (15-dic-2026) | 26 pares (23 corrigen ambos, 2 asimétricos); 23.498 alertas (168 anomalías) y 12.160 filas en el top-20. |

## Limitaciones y decisiones

- **La banda del índice no es un intervalo de confianza:** es el mínimo y máximo móvil de 52 semanas.
- **Pronóstico de precio, no de variación ni binario:** el modelo entrega p10/p50/p90; la variación se calcula. No simula escenarios del tipo “IPC +X % ⇒ Malaya +Y %”; el IPC se usa para ponderar la canasta.
- **La mejora es modesta:** LightGBM 1,647 vs AutoARIMA 1,690 (2,6 %); gana a AutoARIMA en 50,9 % de las series.
- **Asimetría acotada:** es válida en 2 de 25 pares (manzana de supermercado y tomate de feria); no es un fenómeno general.
- **El batch depende del Mac:** LaunchAgent/Dagster corren local; si el Mac está apagado, Render, el dashboard y BigQuery conservan el último corte. BigQuery expira a los 55 días.
- **mindicador es intermitente:** si falla, se reutilizan los datos existentes; el h=8 puede quedar sin el rezago de dólar observado y el job sigue.
- **Métricas al corte 2026-11-23:** el refresco semanal actualiza las tablas vivas, pero no recalcula notebooks ni backtests.
- **API pública sin auth y Render free:** cold start de ~1 min; no es un servicio de alta disponibilidad.

## Por qué cuesta USD 0

- DuckDB, dbt, Dagster, MLflow, LightGBM y FastAPI corren local y son open source.
- Render free aloja la API; GitHub Actions da CI gratis en un repo público.
- BigQuery sandbox no requiere facturación; solo seis tablas chicas de gold y expiración de 55 días.
- La API lee parquet versionados; no hay base de datos pagada.
- Gemini usa el free tier de AI Studio; si falta key o cuota, el resumen cae a la plantilla.
- Costo real: la Mac debe estar encendida para el batch semanal; si está apagada, la vitrina sigue con el último corte.

## Guía de demo

La lista de puntos para explicar proyecto, flujo técnico, páginas del dashboard y uso aplicado está en
[docs/guia-demo.md](docs/guia-demo.md). Recorrido corto: `make weekly` → snapshot/BigQuery/push →
Render → `/dashboard` → `/dashboard/kvi` → `/dashboard/brecha` → `/dashboard/alertas` → `/resumen` o `/docs`.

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
| 11. API, publicación y producción | S11 | completa: snapshot de 1,93 MB, API pública en Render, asset `publish/bq_sandbox` con load jobs `WRITE_TRUNCATE`, CI con `dbt parse`, y corrida completa del job `weekly_refresh` (partición 2026) exitosa el 15-dic-2026 con panel al 2026-12-07; automatización semanal con LaunchAgent de macOS instalada, probada con kickstart y con auto-push real verificado |
| 12. Capa final y preparación de entrevista | S12 | completa en el repo: resumen semanal con Gemini verificado, `/resumen` en producción, dashboard local de 4 páginas, README final y guía de demo; Notion, CV y ensayo son tareas externas al repo |

Los recuentos de las fases 9 y 10 en la tabla corresponden a la evaluación inicial (corte 2026-11-23); con el refresco del 15-dic-2026 la tabla viva de transmisión tiene 26 pares (23 corrigen ambos tramos, 2 asimétricos) y `gold.alertas` tiene 168 anomalías de precio. La corrida completa se detalla en `docs/resultados.md`.
