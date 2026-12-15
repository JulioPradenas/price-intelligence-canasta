# Resultados

Cifras reproducibles con `make dbt-build` sobre el warehouse local. El corte vivo tras la corrida completa del 15-dic-2026 es la semana del **2026-12-07**. Las métricas de backtesting y las evaluaciones retrospectivas de las fases 6 a 10 se calcularon con el corte 2026-11-23 y no se recalcularon en el refresco semanal; los recuentos vivos están en la sección "Corrida completa del weekly_refresh".

## Panel de modelamiento (Fase 5, día 1)

`gold.fct_precio_semanal`: una fila por semana x región x tipo de punto x producto x unidad, desde 2014-07-21 (ADR 001).

| Medida | Valor |
|---|---|
| Filas | 1.347.097 |
| Series totales en la ventana | 6.723 |
| **Series elegibles** (`es_elegible`) | **1.614** (895.442 filas) |
| Criterio | al menos 156 semanas observadas y menos de 10 % de huecos en las últimas 156 semanas |
| Regiones y productos base de las elegibles | 9 regiones, 112 productos base |

Series elegibles por tipo de punto: Supermercado 761, Feria libre 345, Carnicería 287, Supermercado en Línea 80, Mercado Minorista 66, Panadería 43, Mercado Mayorista 32.

Series elegibles por grupo: Carne bovina 409, Hortalizas 404, Abarrotes y otros 231, Carne de Cerdo - Ave - Cordero 170, Lácteos - Huevos - Margarinas 157, Frutas 155, Pan 88.
Las frutas son las más afectadas por el criterio: 155 de 3.268 series (la fruta es estacional y tiene huecos largos).

Por unidad base: 1.237 en kg, 337 en unidades y 40 en litros.

El test `fct_precio_semanal_universo_1614` falla si el universo deja de coincidir con el del ADR 001.

**Corrección del 29-nov-2026.** Entre fines de 2022 y 2023 ODEPA escribió los nombres de producto con espacios alrededor de `|` (`Tomate | Larga vida | Primera`). Eso partía cada serie de frutas y hortalizas en dos y las dejaba sin datos en 2023, el año base, por lo que ninguna entraba al índice. `stg_odepa_consumidor` ahora colapsa esos espacios. El universo pasó de 1.576 a 1.614 series y los huecos de calidad de 555 a 291.

## Índice de canasta (Fase 5, día 2)

`gold.fct_indice_canasta`: base 2023 = 100, nacional y Región Metropolitana, semanal desde 2014-07-21.
Índice = Σ w_i · (precio de la serie / promedio 2023 de la serie), con w_i el ponderador IPC base 2023 del producto, renormalizado a 1 entre los productos con dato esa semana.
Se usan las series elegibles al por menor mapeadas a un producto IPC con al menos 26 semanas en 2023.

| Medida | Valor |
|---|---|
| Productos IPC con serie por semana | 25 a 31 de los 36 mapeados |
| Peso de la división de alimentos cubierto | 51 a 57 % |
| Promedio anual del índice nacional | 2014: 58,0; 2019: 64,2; 2022: 90,6; 2023: 100,0; 2025: 108,2; 2026: 111,9 |

El test `fct_indice_canasta_suma_contribuciones` verifica que Σ contribuciones = índice (tolerancia 1e-6) y que los pesos suman 1 en cada semana y ámbito.

**Correlación con el IPC** (`scripts/corr_indice_ipc.py`). mindicador solo entrega el IPC **general** (no el subíndice de alimentos) y termina en diciembre de 2025, así que la comparación es con el IPC general, 126 meses:

| Frecuencia | Correlación |
|---|---|
| Variación mensual | 0,58 |
| Variación interanual | 0,87 |
| Variación mensual desde 2022 | 0,70 |
| Variación interanual desde 2022 | 0,97 |

El índice sube más que el IPC general (interanual medio 6,2 % frente a 4,6 %), lo esperable para una canasta solo de alimentos en un período de alza de precios de alimentos. Para comparar con el IPC de alimentos hay que cargar el subíndice del INE, que no está en bronze.

## Brecha entre canales (Fase 5, día 3)

`gold.fct_brecha_canal`: ratio precio supermercado / feria libre por producto y región (misma serie de producto y unidad en ambos canales), semanal desde 2014-07-21.

| Medida | Valor |
|---|---|
| Filas | 232.821 (2.235 combinaciones región x producto x unidad) |
| Filas con percentiles (al menos 26 semanas previas) | 172.911 |
| Ratio mediano supermercado / feria | 1,47 |
| Semanas con ratio sobre su propio p90 rodante | 12,3 % de las filas con percentiles |

`ratio_p50_104s` y `ratio_p90_104s` se calculan con una ventana de 728 días que termina el día anterior a la semana evaluada. El test `fct_brecha_canal_sin_leakage` recalcula los percentiles de una muestra de filas solo con semanas previas y exige coincidencia.

## KVIs (Fase 5, día 4)

`kvi.csv` (`silver.kvi`, generado con `scripts/build_kvi_seed.py`): 29 productos IPC con serie en el índice, ordenados por puntaje = ponderación IPC (% de la división de alimentos) x factor de frecuencia de compra (alta 1,0; media 0,6; baja 0,3). Los 20 primeros son los KVI (`es_kvi`).

| Medida | Valor |
|---|---|
| KVI | 20 de 29 candidatos |
| Peso IPC de los KVI | 49,5 % de la división de alimentos |
| Series del panel de los KVI | 1.099 de 1.614 |
| Frecuencia alta | pan, vacuno, pollo, huevos, palta, papa, leche líquida, tomate, plátano, lechuga, limón, manzana, zanahoria |
| Frecuencia media | quesos, cerdo, yogur, aceite, pastas, arroz, mantequilla |

Supuestos y límites:
- Las fuentes del proyecto no traen una encuesta de compras, así que la **frecuencia es un supuesto** por producto, con motivo escrito en el seed (`motivo`). Cambiarla es editar el diccionario del script y regenerar.
- Se excluyen "verduras de estación" y "frutas de estación": son categorías agregadas del IPC, sin un precio comparable.
- Quedan fuera por puntaje: azúcar, legumbres, pimiento, leche en polvo, harina, margarina, pavo, endulzantes y zapallo italiano.
- El benchmark de TimesFM (Fase 6) usa una muestra de ~200 de las 1.099 series KVI.

## Job semanal (Fase 5, día 5)

`weekly_refresh` (`src/pic/orchestration/jobs.py`): recarga bronze (ODEPA consumidor y mayorista, indicadores, ISUP) y corre `dbt build` completo (6 seeds, 2 staging, 5 silver, 3 gold, 71 tests). Excluye solo `ckan_ping`.
El `schedule` corre los lunes a las 09:00 (America/Santiago) sobre la partición del año en curso, y en las dos primeras semanas de enero también el año anterior.

| Check de frescura | Máximo rezago | Severidad |
|---|---|---|
| `bronze/odepa_consumidor`: `max(Fecha inicio)` | 21 días | WARN |
| `bronze/odepa_mayorista`: `max(Fecha)` | 14 días | WARN |
| `gold/fct_precio_semanal`: `max(semana_inicio)` | 21 días | WARN |

Verificación: `weekly_refresh.execute_in_process(partition_key="2026")` contra el warehouse real terminó en verde, con los tres checks de frescura aprobados y los dos warnings de calidad conocidos (huecos y saltos de series).
La carga desde cero es un backfill de las 19 particiones (2008 a 2026) de los assets bronze desde la UI de Dagster (`make dagster`), seguido del job; el job semanal solo refresca el año en curso.

El `dbt build` dentro de Dagster pasa el warehouse como ruta absoluta (`WAREHOUSE_PATH`), porque dbt corre con el directorio del proyecto como cwd.

## Panel Nixtla (Fase 6, día 1)

`scripts/build_panel_nixtla.py` extrae las series elegibles a `data/interim/panel_nixtla.parquet` (`unique_id`, `ds`, `y`, `es_imputado`) y los atributos de cada serie a `series_meta.parquet`. Ambos archivos son locales (`data/interim/` está en .gitignore).

| Medida | Valor |
|---|---|
| Forma | 924.391 filas x 4 columnas |
| Series | 1.614, de 2014-07-21 a 2026-11-23 |
| Tipos | `unique_id` object, `ds` datetime64, `y` float64, `es_imputado` bool |
| Nulos | 0 |
| Semanas imputadas | 3,46 % (interpolación lineal para tener una grilla semanal completa) |
| Precios <= 0 | 0 |

Las métricas de la Fase 6 se calculan solo sobre semanas observadas (`es_imputado = false`).

## Baselines y backtesting (Fase 6, días 2 a 5)

Marco: `pic.forecasting.backtest` (statsforecast `cross_validation`), 12 orígenes, h = 8 semanas, paso de 4, sobre las 1.614 series elegibles. Los 12 cutoffs van del 2025-11-24 al 2026-09-28 (cada 28 días), con 154.944 pronósticos por modelo (1.614 series x 12 orígenes x 8 semanas). El test `test_training_data_never_goes_past_the_cutoff` comprueba que ningún dato de entrenamiento supera el cutoff, y `assert_no_leakage` corre sobre cada backtest real.
Las métricas usan solo semanas observadas (`es_imputado = false`). Escala del MASE: media del |diferencia a 1 semana| de cada serie con datos hasta su cutoff.

Todo el universo, promedio sobre los 8 horizontes:

| Modelo | MASE | CRPS aprox. (CLP) | Pinball mediana (CLP) | Cobertura 80 % | Cobertura 90 % |
|---|---|---|---|---|---|
| Naive | 1,82 | 144,1 | 122,0 | 87,6 % | 92,7 % |
| SeasonalNaive (52) | 3,51 | 241,2 | 247,3 | 79,5 % | 88,4 % |
| AutoETS | 1,71 | 116,8 | 110,0 | 82,7 % | 89,8 % |
| **AutoARIMA** | **1,69** | **115,4** | **107,9** | 75,7 % | 84,1 % |

MASE por horizonte:

| h | Naive | SeasonalNaive | AutoETS | AutoARIMA |
|---|---|---|---|---|
| 1 | 1,32 | 3,49 | 1,24 | 1,23 |
| 2 | 1,51 | 3,54 | 1,43 | 1,42 |
| 4 | 1,76 | 3,53 | 1,65 | 1,64 |
| 8 | 2,18 | 3,52 | 2,06 | 2,02 |

Lectura:
- **La vara a superar es AutoARIMA (MASE 1,69)**, solo 7 % mejor que Naive. Los baselines no estacionales ganan por poco; el modelo global de la Fase 7 tiene que mejorar esto con calendario y relación entre series.
- **SeasonalNaive es el peor (3,5, plano en el horizonte)**: repetir el precio de hace 52 semanas ignora la inflación del año. No se usa como referencia.
- **Calibración:** los intervalos de AutoETS (82,7 % y 89,8 %) están cerca de lo nominal. Los de AutoARIMA quedan cortos (75,7 % vs 80 % y 84,1 % vs 90 %) y los de Naive demasiado anchos. Se corrige con conformal en las fases siguientes.
- CRPS aproximado = 2 x promedio del pinball sobre los cuantiles 0,05; 0,1; 0,5; 0,9; 0,95. Los pinball están en CLP sin escalar, así que pesan más las series de precio alto; el MASE es la métrica comparable entre series.

Límites: AutoETS y AutoARIMA se corrieron sin estacionalidad (`season_length=1`). Con periodo 52, AutoETS tarda ~45 min y AutoARIMA no termina en CPU local. Los 12 orígenes cubren solo el último año (nov-2025 a nov-2026): una sola Navidad, un solo septiembre y un solo verano, así que la comparación entre modelos en fechas especiales descansa en un año.

Reproducción: `uv run python scripts/build_panel_nixtla.py && uv run python scripts/run_baselines.py && uv run python scripts/evaluate_baselines.py`. La corrida de baselines tarda ~15 min con 8 núcleos, con 1 hilo de BLAS por proceso (sin eso satura la máquina y tarda más de una hora). MLflow: `uv run mlflow ui --backend-store-uri sqlite:///mlflow.db`, experimento `baselines`, 4 runs comparables.

## Modelo global LightGBM (Fase 7, días 1 a 3)

**Features** (`pic.forecasting.features`, `scripts/build_model_frame.py`): target = log(precio), diferenciado a 1 semana; lags 1, 2, 4 y 52; medias móviles de 4 y 13 semanas; mes y semana del año; calendario (días feriados, fiestas patrias, Navidad, Año Nuevo, Semana Santa); `region_id`, `tipo_punto`, `grupo`, `producto_base` y `unidad_base` como categóricas; precio mayorista nacional (solo 398 series de frutas y hortalizas, 24 % de las filas) y dólar, ambos en log.
**Sin leakage por construcción:** el mayorista y el dólar entran rezagados 8 semanas, igual al horizonte máximo, así que en cualquier origen el valor que usa el modelo ya estaba publicado. Tres tests lo cubren: el desplazamiento de las covariables, que el pronóstico no cambia al alterar el target posterior al cutoff, y `assert_no_leakage` sobre el backtest real.

**Backtest con los mismos 12 orígenes** (1,6 min): MASE **1,644** frente a 1,688 de AutoARIMA (2,6 % mejor) y 1,823 de Naive (9,8 %).

**Intervalos.** `PredictionIntervals` de mlforecast con 3 ventanas quedó muy corto: cobertura 65,7 % (nivel 80) y 70,7 % (nivel 90). Calibra por serie con 3 puntos, así que el cuantil es poco más que el máximo de 3 errores. Lo reemplacé por conformal split propio (`pic.forecasting.conformal`): el score es |log(y / yhat)|, la calibración se agrupa por horizonte entre todas las series, y cada origen usa solo residuales de orígenes anteriores con precio objetivo ya conocido (`ds <= cutoff`). El test lo comprueba alterando el target futuro.
El primer origen no tiene con qué calibrarse y queda fuera; los 5 modelos se comparan sobre los mismos 11 orígenes restantes (135.576 pronósticos):

| Modelo | MASE | CRPS aprox. (CLP) | Cobertura 80 % | Cobertura 90 % |
|---|---|---|---|---|
| Naive | 1,818 | 146,6 | 80,3 % | 90,1 % |
| SeasonalNaive | 3,517 | 242,9 | 79,6 % | 88,6 % |
| AutoETS | 1,712 | 131,4 | 79,7 % | 89,8 % |
| AutoARIMA | 1,690 | 129,1 | 79,8 % | 89,8 % |
| **LightGBM global** | **1,647** | **125,6** | 79,8 % | 89,8 % |

La cobertura queda dentro de ±3 pp del nominal en todos. El conformal pooled corrige también los intervalos de AutoARIMA (de 75,7 % a 79,8 % en el nivel 80).
Límite: la mejora del global sobre AutoARIMA es chica (2,6 % en MASE, 2,7 % en CRPS). El tuning y el análisis por segmento (días 4 y 5) siguen más abajo.


## Modelo global LightGBM (Fase 7, días 4 y 5)

**Tuning (día 4).** Optuna, 30 trials (20 min) sobre ventanas previas al backtest final, truncadas en 2025-11-24, así que ningún trial ve los orígenes de evaluación. Espacio: `num_leaves`, `learning_rate`, `n_estimators`, `min_child_samples`, `subsample`, `colsample_bytree`, `reg_lambda`. En las ventanas de tuning el mejor trial baja el MASE de 1,568 a 1,554 (0,9 %). Parámetros en `data/interim/best_params.json`, corrida en MLflow (`scripts/tune_global.py`).
**La mejora no se traslada al backtest final:** con los 12 orígenes, MASE 1,642 tuneado contra 1,644 por defecto; con los 11 orígenes con intervalo, 1,646 contra 1,647, y el mismo CRPS (125,58 contra 125,59). Diferencia dentro del ruido: el tuning no aporta, y se reporta así. El modelo por defecto ya estaba cerca del óptimo de este espacio.

**Comparación por segmento (día 5)** (`scripts/compare_segments.py`, 11 orígenes, 135.576 pronósticos, MASE medio por serie):

| % de series donde LightGBM gana a | Naive | SeasonalNaive | AutoETS | AutoARIMA |
|---|---|---|---|---|
| Todas (1.614) | 78,0 % | **94,5 %** | 58,2 % | 50,9 % |

| Grupo | Series | LightGBM | AutoARIMA | % series que gana a AutoARIMA |
|---|---|---|---|---|
| Frutas | 152 | **1,511** | 1,812 | 82,2 % |
| Lácteos, huevos, margarinas | 157 | **2,100** | 2,247 | 65,0 % |
| Hortalizas | 406 | **1,760** | 1,812 | 53,9 % |
| Carne de cerdo, ave, cordero | 170 | **1,388** | 1,399 | 50,0 % |
| Carne bovina | 410 | 1,420 | **1,410** | 39,3 % |
| Pan | 88 | 1,450 | **1,417** | 35,2 % |
| Abarrotes y otros | 231 | 1,888 | **1,833** | 42,4 % |

- **Por horizonte** el global parte empatado en h = 1 (1,247 contra 1,248) y la ventaja crece: en h = 8 es 1,936 contra 2,049 (5,5 % mejor).
- **Por canal** gana en feria libre (1,860 contra 2,057), mercado minorista (2,462 contra 2,677) y carnicería; pierde en mercado mayorista (3,732 contra 3,563) y queda empatado en supermercado y panadería.
- **Dónde está la ganancia:** frutas, donde el precio mayorista rezagado y el calendario aportan información que una serie sola no tiene. En grupos de precio estable (pan, abarrotes, carne bovina) AutoARIMA es igual o ligeramente mejor.

**Criterio de champion** (`docs/adr/003-champion-modelo-global.md`): LightGBM global con parámetros tuneados.

## Reconciliación del índice (Fase 8, días 1 y 2)

Se reconcilian **contribuciones** `100 · w_i · precio_relativo` (canasta → clase IPC → producto), no los precios. El grupo IPC de alimentos es un solo nodo, así que el nivel intermedio es la clase (pan/cereales, carnes, lácteos, aceites, frutas, hortalizas, azúcar).

Canasta estable: 23 productos con dato las 644 semanas (2014-07-21 a 2026-11-23), peso IPC 48,8 % de la división de alimentos, renormalizado a 1. Se interpola el lunes faltante 2022-05-02 para la grilla W-MON. El índice estable correlaciona 0,999 con el publicado (MAE ~0,6 puntos). Código: `pic.forecasting.reconcile`, `scripts/reconcile_index.py`.

Backtest de 12 orígenes, h = 8, mismo marco que los precios. LightGBM sobre las ~62 series de la jerarquía (2 ámbitos × (1 + 7 clases + 23 productos)). Coherencia BottomUp y MinT-shrink: brecha 0.

| Ámbito | Directo | BottomUp | MinT-shrink | Naive |
|---|---|---|---|---|
| Nacional | **1,860** | 2,129 | 1,892 | 2,434 |
| RM | 2,351 | **2,127** | 2,341 | 2,526 |
| Ambos | **2,105** | 2,128 | 2,116 | 2,480 |

| h | Directo | BottomUp | MinT-shrink | Naive |
|---|---|---|---|---|
| 1 | 1,317 | **1,305** | 1,349 | 1,387 |
| 4 | 2,178 | 2,181 | **2,119** | 2,426 |
| 8 | 3,251 | 3,443 | **3,232** | 3,692 |

Lectura: el directo ya es coherente a nivel canasta en promedio nacional; MinT-shrink empata o mejora un poco en horizontes largos y BottomUp ayuda en RM. Ninguno degrada el índice respecto de Naive. Se conserva MinT-shrink como método de producción para el índice reconciliado.

## TimesFM (Fase 8, día 3)

Benchmark acotado a **200 series KVI**, 12 orígenes, h = 8, TimesFM 2.5 200M en CPU (`scripts/bench_timesfm.py`). Dependencia opcional: `uv run --with 'timesfm[torch]'`. Carga del checkpoint ~0,6 min; inferencia de los 12 orígenes ~0,6 min. No se agrega a `pyproject.toml`.

Sobre las mismas 200 series y los 11 orígenes del conformal:

| Modelo | MASE |
|---|---|
| AutoARIMA | **1,397** |
| LightGBM (champion) | 1,418 |
| TimesFM 2.5 | 1,450 |
| Naive | 1,575 |

TimesFM gana a LightGBM en el 52 % de las series y a AutoARIMA en el 40,5 %. Mejora a Naive (1,450 contra 1,596 en los 12 orígenes) pero no supera al champion ni al mejor baseline. **Se descarta para producción** (encaja con el orden de recorte del plan). El script y `data/interim/timesfm_metricas.csv` quedan como evidencia del timebox.

## Pronóstico productivo y drift (Fase 8, días 4 y 5)

`scripts/publish_forecast.py` ajusta el champion con todo el histórico, registra el Booster en MLflow (`precio_canasta`, alias `champion`) y escribe `gold.forecast` con p10/p50/p90 a 8 semanas. Anchos: cuantiles conformal del backtest por horizonte. Corte 2026-12-07: 12.912 filas (1.614 series × 8). El asset Dagster `gold/forecast` entrena el champion dentro de `weekly_refresh` (ya no carga un parquet).

Drift (`pic.forecasting.drift`, check `forecast_sin_drift`): PSI de la primera diferencia del log precio entre la ventana reciente de 12 semanas y la adyacente anterior, umbral 0,25; MASE del último origen vs backtest, umbral 1,25×. Con el panel actual: PSI(dy) = 0,013, MASE rodante 1,829 contra 1,642 del backtest → check en verde. No se usa PSI sobre niveles de precio o dólar: la inflación y el FX lo disparan siempre.

## Transmisión mayorista → retail (Fase 9, días 1 a 3)

> Evaluación al corte 2026-11-23. Con el refresco del 15-dic-2026, `gold.transmision` tiene 26 pares (23 corrigen ambos tramos, 2 asimétricos); ver "Corrida completa del weekly_refresh".

`pic.transmission.pairs` arma los pares semanales. Un par es producto × unidad base × canal (`Supermercado` o `Feria libre`) en la Región Metropolitana, con precio mayorista y retail en la misma semana. Solo entran series elegibles del panel gold con calidad `Primera` (o sin calidad declarada) y variedades resumidas por la mediana; el cruce mayorista es el de confianza alta y media del ADR 002.

| Medida | Valor |
|---|---|
| Pares | 25 (12 supermercado, 13 feria libre) |
| Semanas por par | 645, del 2014-07-21 al 2026-11-23 |
| Semanas imputadas | 276 de 16.125 (1,7 %) |
| Mínimo del plan | 10 pares con ≥ 3 años |

Día 2 (`pic.transmission.unit_root`): ADF con constante y KPSS con nivel, ambos sobre log precio. Los niveles salen I(1) en los 50 casos (25 pares × 2 canales) y las primeras diferencias I(0) en los 50. El spread `log_retail - log_mayor` sale I(0) en 11 pares y I(1) en 14.

Día 3 (`pic.transmission.cointegration`): Engle-Granger rechaza la no cointegración en 16 de 25 pares (p < 0,05) y Johansen en los 25. Los 16 que pasan ambas pruebas son los que entran al ECM del día 4.

**Advertencia sobre la lectura de Johansen.** Que rechace en el 100 % de los pares y que en 19 de 25 el rango estimado sea 2 (es decir, "ambas series estacionarias") no es evidencia de una cointegración más fuerte, sino de que la lectura clásica I(1)+cointegración no describe bien estos datos. El ratio de varianza (desvío del nivel sobre el de su primera diferencia) lo muestra: con 645 semanas un paseo aleatorio puro daría cerca de √(645/3) ≈ 14,7, y los niveles observados dan mediana 3,2 (rango 1,9 a 9,6). El spread da mediana 1,57. Las series son muy persistentes pero **revierten a la media**, así que el spread revierte en buena medida por construcción y la cointegración no aporta como discriminador entre pares.

Consecuencia para el día 4: el ECM se estima igual, porque mide velocidad y asimetría de ajuste, no solo la existencia de un vector. Pero la vida media que salga del ECT se reporta como la de un ajuste ya conocido, y los pares se comparan entre sí por asimetría, no por "ser o no cointegrados".

## ECM asimétrico y "cohetes y plumas" (Fase 9, día 4)

`pic.transmission.ecm` estima, para cada par, la relación estática de largo plazo `log_retail = a + b·log_mayor` y luego el ECM con el error de equilibrio partido por signo: `ect_arriba = max(ect, 0)` (el retail está caro) y `ect_abajo = min(ect, 0)` (el retail está barato). Errores HAC de Newey-West con 52 rezagos, rezagos de las diferencias elegidos por AIC entre 1 y 4. El test de Wald contrasta igualdad de los dos coeficientes.

La lectura de la asimetría tiene una trampa que conviene dejar escrita: con el ECT partido, **el signo del coeficiente no indica la dirección del precio**. La velocidad con que el retail baja es |b_arriba| y la velocidad con que sube es |b_abajo|. "Cohetes y plumas" es que suba más rápido de lo que baja, o sea |b_abajo| > |b_arriba|.

Antes de interpretar la asimetría se exige que los dos tramos corrijan hacia el equilibrio (ambos coeficientes negativos). Un `b_arriba` positivo significa que el retail sigue subiendo cuando ya está caro: eso es divergencia, no transmisión, y la relación estática no describe un equilibrio estable para ese par.

| Resultado | Pares |
|---|---|
| Corrigen ambos tramos | 22 de 25 |
| Asimétricos con Wald p < 0,05 (entre los que corrigen) | 2 |
| Cohetes y plumas | 2 |
| Plumas y cohetes | 0 |
| Vida media mediana del ajuste | 8,0 semanas |

Los dos pares asimétricos válidos son **Manzana/kg/Supermercado** (p = 0,003; sube en 5,2 semanas, baja en 17,5) y **Tomate/kg/Feria libre** (p = 0,010; sube en 1,9 semanas, baja en 11,5). En ambos el retail responde mucho más rápido a un alza mayorista que a una baja: el patrón clásico de cohetes y plumas.

Tres pares más dan Wald significativo (Tomate/kg/Supermercado, Pepino ensalada/unidad/Feria libre, Coliflor/unidad/Supermercado) pero **no** se cuentan: tienen `b_arriba` positivo y por lo tanto no corrigen en el tramo en que el retail está caro.

El resultado es casi insensible al ancho de banda HAC: con 4, 8, 12, 25 y 52 rezagos se mantienen los mismos 2 asimétricos, y solo al llevar la banda a 104 semanas (dos años) aparece un tercero. Los 5 pares con p < 0,05 en todas las bandas son los mismos en cualquier caso. También es estable al número de rezagos del ECM (1 a 6).

Queda un límite honesto: con 25 pares, 2 asimétricos significativos no permiten decir que la asimetría sea un fenómeno general del retail de frutas y hortalizas en la RM. Lo que sí se puede afirmar es que existe en manzana de supermercado y en tomate de feria, y que en los pares restantes la evidencia no alcanza para rechazar simetría.

## NARDL y multiplicadores dinámicos (Fase 9, día 5)

`pic.transmission.nardl` estima un NARDL de Shin, Yu y Greenwood-Nimmo escrito a mano. En vez de partir
el error de equilibrio por signo, parte **el shock** del mayorista en sumas parciales acumuladas:
`mayor_pos` acumula los cambios positivos y `mayor_neg` los negativos. Con eso se estima

    Δretail_t = c + ρ·retail_{t-1} + θ⁺·mayor_pos_{t-1} + θ⁻·mayor_neg_{t-1}
                  + Σφ_i·Δretail_{t-i} + Σ(ω_j⁺·Δpos_{t-j} + ω_j⁻·Δneg_{t-j}) + ε_t

y se reportan los multiplicadores dinámicos acumulados: cuánto se mueve el retail en h semanas ante un
alza permanente del mayorista, y cuánto ante una baja. El valor de largo plazo es **θ/(−ρ)**, no el
último punto de la trayectoria: con ρ = −0,05 el ajuste es tan lento que a 24 semanas la trayectoria aún
va 45 % por debajo del valor final, y en algunos pares lo sobre-pasa al principio. La tabla trae ambos
(`mult_lp_*` analítico y `mult_24_*` truncado) para que la diferencia quede a la vista.

**El Wald de largo plazo no sirve como veredicto en este diseño.** Las sumas parciales están
correlacionadas en −0,99, así que θ⁺ y θ⁻ se estiman con correlación de 0,99994 y el error estándar de su
diferencia queda ~70 veces por debajo de los errores estándar individuales. El test declara significativa
cualquier diferencia de cuarto decimal: en tomate de feria libre θ⁺ = 0,3164 y θ⁻ = 0,3137 (0,9 % de
diferencia) da p = 0,0000. Por eso el campo `asimetrico_largo_plazo` se conserva solo para trazabilidad y
el veredicto que se usa es `asimetrico_con_umbral`, que exige además que la diferencia relativa entre
multiplicadores supere el 10 %.

| Veredicto | Pares |
|---|---|
| Wald crudo p < 0,05 | 20 de 25 |
| Wald + umbral económico del 10 % | 2 de 25 |
| Diferencia mediana entre θ⁺ y θ⁻ | 0,0013 |

Los dos pares con asimetría de nivel son **Coliflor/unidad/Supermercado** (multiplicador de largo plazo
0,166 en alzas vs 0,144 en bajas, 13,5 % de diferencia) y **Espinaca/kg/Supermercado** (0,164 vs 0,144,
12,3 %). Ambos son de supermercado y con ρ ≈ −0,05, o sea ajuste lentísimo.

### Los dos modelos no coinciden, y está bien

El ECM marca como asimétricos en **velocidad** a manzana de supermercado y tomate de feria libre; el
NARDL marca como asimétricos en **nivel** a coliflor y espinaca de supermercado. No es una contradicción:
son dimensiones distintas. Manzana y tomate son cohetes y plumas clásicos, suben rápido y bajan lento
**llegando al mismo nivel** (en el NARDL su diferencia relativa es 2,3 % y 0,9 %). Coliflor y espinaca
llegan a niveles distintos con velocidad parecida.

Cada modelo tiene su propia advertencia, y conviene no aplicar la de uno al otro: el veredicto del ECM
exige que los dos tramos corrijan (si no, hay divergencia), y el del NARDL exige superar el umbral
económico (si no, el Wald está midiendo colinealidad).

### Producto

`scripts/build_transmision.py` junta ambos modelos en `gold.transmision`: 25 filas, una por par, con los
coeficientes y vidas medias del ECM y los multiplicadores y la asimetría relativa del NARDL. Incluye
`corrige_ambos_tramos` para filtrar los pares donde la asimetría del ECM no es interpretable.
`notebooks/03_transmision.ipynb` recorre los resultados con el gráfico de velocidad por tramo y los
multiplicadores dinámicos de los dos pares asimétricos más un simétrico de contraste.

Un bug que vale la pena registrar: la primera versión del multiplicador dividía la suma de los ω por
(1 − Σφ) e ignoraba θ, lo que daba 0,21 donde correspondía 0,83. La derivación ECM→ARDL y una
simulación del escalón con los coeficientes estimados lo detectaron; hoy el test compara la recursión
contra esa simulación independiente.

## Alertas con control de falsas alarmas (Fase 10)

> La evaluación de esta sección (p-values, FDR y retrospectiva) es al corte 2026-11-23. Con el refresco del 15-dic-2026, `gold.alertas` tiene 168 anomalías de precio y `gold.alertas_semana` 12.160 filas en 623 semanas; ver "Corrida completa del weekly_refresh".

`pic.alerts.conformal` computa un p-value conformal por serie y semana, comparando la perturbación
estandarizada contra la pooled de las 52 semanas anteriores. La perturbación es el Δlog del precio
descontada la mediana de su semana ISO, para que las alzas estacionales predecibles no alerten. La
escala es la mediana móvil de |Δlog| por serie, con piso de 0,002 (0,2 % semanal): 21 series tienen más
de la mitad de sus semanas sin cambio y sin piso el denominador colapsaba a cero (el desvío llegaba a
3860).

**El p-value por serie no alcanza para un test de multiplicidad sobre 1.614 series.** Con ventana de 104
semanas el p-value más chico posible es 1/105 = 0,0095, mientras que Benjamini-Hochberg a q = 0,10 exige
que el menor p-value sea ≤ 0,10/1614 = 6,2e-5, 150 veces menor. Por eso la calibración es pooled: la
misma semana reúne las perturbaciones de todas las series, con resolución ~1e-5. Bajo H0 simulada los
p-values son uniformes (test KS p > 0,05).

El control por Benjamini-Hochberg a q = 0,10 **por semana** (no sobre todo el histórico, porque la
pregunta operativa es "¿qué es anómalo esta semana?") reduce las alertas de anomalía:

| | Alertas | Por semana |
|---|---|---|
| Sin FDR (p < 0,05) | 44.346 | 68,9 |
| Con FDR (BH, q = 0,10) | 170 | 0,26 |

Semanas con al menos una alerta: 69 de 644. El umbral efectivo de BH varía por semana (0,0002 a 0,0009),
porque depende de cuánta señal haya; la tabla semanal lo reporta junto al conteo.

`gold.alertas` junta los tres tipos con `tipo_alerta`, todos con umbrales causales:

| `tipo_alerta` | Detector | Alertas |
|---|---|---|
| `anomalia_precio` | p-value conformal + BH | 170 |
| `brecha_canal` | ratio super/feria > p90 rodante 104s (de `gold.fct_brecha_canal`) | 21.308 |
| `desvio_ecm` | \|ect\| > p90 rodante 104s del par | 1.871 |

Las tres escalas se normalizaron a "veces su umbral": el desvío de la anomalía es |z|/p90(|z|) y no el z
crudo, porque el z crudo tiene mediana 1317 y habría dejado la severidad a merced de un solo tipo. La
severidad es `desvío × peso_ipc × (1 + KVI_BOOST)` con `KVI_BOOST = 1`: un KVI (20 productos, 49,5 % del
peso de alimentos, 1.115 de 1.614 series) duplica su severidad, pero multiplicar por un flag 0/1 literal
habría puesto en cero a las series no-KVI.

`gold.alertas_semana` es el top-20 por severidad de cada semana: 12.111 filas en 621 semanas. El
promedio de alertas por top-20 es 17,0 de brecha de canal, 2,3 de desvío ECM y 0,2 de anomalía de precio:
**lo domina la brecha de canal por volumen, no por severidad.** Si se busca un top con mezcla de tipos hay
que estratificar o ponderar.

Evaluación retrospectiva (`04_alertas_retro.ipynb`): las tres semanas revisadas con varias anomalías son
alzas reales de precio, no ruido del estimador — arvejas verdes partidas +28,9 % y +40 % (2018-05-28),
huevo blanco primera +27,2 % (2020-03-23), lentejas 6mm +21,7 % (2026-03-23). El residuo estacional
descuenta el patrón de Fiestas Patrias, así que esas semanas no concentran alertas (2 contra 9,8
esperadas si fuera uniforme), que es el comportamiento deseado de un detector.

## Circuito de producción (Fase 11, días de producción)

Todos los pasos de gold corren encadenados en el job `weekly_refresh` de Dagster, programado los lunes
09:00 (America/Santiago):

ingesta bronze (ODEPA, mindicador, INE) → `dbt build` → `gold.forecast` (entrena el champion y registra
el alias `champion` en MLflow) → `gold.transmision` → `gold.alertas` → `gold.alertas_semana` →
`api.snapshot` → (`api.resumen` y `publish.bq_sandbox`).

Los assets nuevos (`transmision_table`, `alertas_table`, `alertas_semana_table`) leen las tablas de dbt y
escriben las tres tablas de gold; se agregaron checks `transmision_completa` (≥ 10 pares, todos con beta
de largo plazo) y `alertas_coherentes` (tres tipos y ≤ 20 filas por semana). `gold.forecast` pasó de ser
un cargador de parquet a entrenar el champion dentro del job: la lógica compartida vive en
`pic.forecasting.publish`, `pic.transmission.production` y `pic.alerts.production`, y los scripts
(`make forecast`, `make transmision`, `make alertas`, `make gold`) las llaman. El fit toma ~26 s, así
que es viable semanalmente.

Los pasos manuales quedan en el Makefile (`make gold` = dbt-build + forecast + transmision + alertas).

## API y snapshot (Fase 11, días 1-2)

`pic.publish.snapshot` exporta tres parquet a `api_snapshot/`: `forecast.parquet` (gold.forecast unido a la
metadata de serie: región, canal, producto base, variedad, calidad y unidad), `alertas_semana.parquet` y
`canasta.parquet`. El snapshot pesa **1,93 MB** de parquet (límite del plan: 50 MB): forecast 0,50 MB, alertas 0,33 MB,
canasta 0,94 MB, brecha semanal 0,13 MB, brecha última 0,02 MB y KVI 5 KB, más `resumen_semanal.json` (7,9 KB). El asset `api/snapshot` lo escribe con deps sobre las tres tablas de gold y entra al
`weekly_refresh`; el check `api_snapshot_bajo_limite` verifica que estén los tres archivos y el tamaño.

La API (`pic.api.main`, FastAPI) solo lee ese snapshot: no consulta DuckDB ni carga modelos. Endpoints:

| Endpoint | Respuesta |
|---|---|
| `GET /health` | estado, corte del pronóstico, última semana de alertas e índice, conteos |
| `GET /forecast?producto=&region=&canal=` | todas las series que matchean (variedad/calidad), con p10/p50/p90 y h=1..8 |
| `GET /alertas?semana=` | top-20 de la semana; por defecto la última |
| `GET /canasta?ambito=rm\|nacional&semanas=` | índice, cobertura y desglose por producto de la última semana |
| `GET /resumen` | resumen semanal (Gemini o plantilla validada) |
| `GET /dashboard` | dashboard HTML: índice con banda, KPIs y resumen semanal |
| `GET /dashboard/kvi` | subíndice KVI y tabla de los 20 productos |
| `GET /dashboard/brecha` | brecha super/feria por región y mayores brechas |
| `GET /dashboard/alertas` | evolución por tipo y top-20 de la semana |

Los filtros aceptan minúsculas, sin acentos y alias (`region=RM`, `canal=feria`). Un producto inexistente,
una región/canal desconocida o una combinación sin pronóstico devuelven 404. Pico de memoria medido con
el snapshot real: **158 MB** (límite del plan: 400 MB para el free tier). El `api_snapshot/` se versiona
en el repo para desplegar la API junto con los datos.


## Publicación en BigQuery y CI (Fase 11, días 3-5)

`pic.publish.bq_sandbox` publica seis tablas al dataset `gold` del sandbox: `forecast` (0,37 MB),
`alertas` (0,53 MB), `alertas_semana` (0,28 MB), `fct_indice_canasta` (0,80 MB), `fct_brecha_canal`
(5,43 MB) y `transmision` (0,01 MB); **7,41 MB en total**. Se excluye `gold.fct_precio_semanal` (28,7 MB)
para no gastar la cuota de por vida del sandbox en la tabla de series individuales. Cada tabla se exporta
a parquet local y se sube con un load job `WRITE_TRUNCATE`; el límite por carga es 50 MB y el asset lo
verifica antes de subir. Después de cada carga se fija `expires = ahora + 55 días` en la tabla.

El asset `publish/bq_sandbox` depende de las tablas de gold que publica y de `api.snapshot`, así que corre
al final del `weekly_refresh`. Si `GCP_PROJECT` no está definido el asset se omite (metadata
`status=omitido`) para que el pipeline local siga funcionando; con proyecto configurado usa las
credenciales por defecto de Google (`gcloud auth application-default login`). La lógica se probó con un
cliente falso de BigQuery (load jobs, `WRITE_TRUNCATE`, expiración y límite de tamaño) y luego contra el
sandbox real. La última publicación, dentro de la corrida completa del 15-dic-2026, dejó **6 tablas,
319.486 filas y 7.412.250 bytes de parquet** (7,41 MB), con expiración al **8-feb-2027** (55 días) y
conteos en BigQuery iguales a DuckDB. Las columnas de fecha se castean a `DATE` al exportar
(`_export_query`): BigQuery cargaba los `TIMESTAMP_NS` de `gold.forecast` y `gold.alertas*` como
`INTEGER`; tras el arreglo, `ds`/`cutoff` y `semana_inicio` quedaron como `DATE` en las seis tablas.

Render: `render.yaml` usa el runtime Python nativo, plan free, build
`pip install -r requirements-api.txt` (solo FastAPI, uvicorn, pandas y pyarrow) y start
`uvicorn pic.api.main:app --app-dir src --host 0.0.0.0 --port $PORT`, con `/health` como health check.
El servicio quedó desplegado en <https://price-intelligence-canasta-api.onrender.com> y verificado el
15-dic-2026 con el servicio despierto. Tras el redeploy del snapshot del corte 2026-12-07: `/health` 200
(12.912 pronósticos, 12.160 alertas semanales, 37.306 filas de canasta),
`/forecast?producto=tomate&region=RM&canal=supermercado` 200 con 2 series, producto inexistente 404,
`/alertas` top-20, `/canasta?ambito=rm` con 31 productos y `/resumen` 200 con `fuente=plantilla` y
`validado=true`. El CI suma
`dbt parse --project-dir dbt/pic_dbt --profiles-dir dbt/pic_dbt` después de ruff y pytest.

## Corrida completa del weekly_refresh (15-dic-2026)

Ejecuté el job `weekly_refresh` completo con la partición 2026 (el mismo recorrido del schedule) en
450 s. Resultado: éxito. El panel quedó en la semana **2026-12-07** (646 semanas) y el corte del
pronóstico pasó de 2026-11-23 a 2026-12-07.

- **Bronze:** ODEPA consumidor 310.489 filas para 2026 (máx. 2026-12-07), mayorista 179.158
  (máx. 2026-12-11), ISUP 104 series (octubre 2026).
- **Indicadores:** `mindicador.cl` no respondió (timeout en 3 intentos de 20 s). El asset reutilizó las
  573 filas existentes del año 2026 (dólar hasta 2026-11-30, UF hasta 2026-12-09) y lo dejó en metadata
  `status=sin_actualizar`. Por eso el horizonte h=8 (1.614 series) no tiene el rezago de dólar
  observado para la semana 2026-12-07 y mlforecast emitió un warning; el resto del circuito siguió.
- **dbt build:** 80 nodos, 78 PASS, 2 WARN (huecos y saltos de series), 0 ERROR.
- **gold:** panel 1.347.097 filas (1.614 series elegibles); forecast 12.912 filas / 1.614 series / corte
  2026-12-07; alertas 23.498 (168 anomalías, 21.376 brecha, 1.954 desvío ECM; 623 semanas);
  alertas_semana 12.160 filas (623 semanas, máximo 20); transmisión 26 pares (23 corrigen ambos tramos,
  2 asimétricos); índice de canasta 37.306 filas (última semana 2026-12-07; nacional 114,16, RM 112,45).
- **Snapshot:** 1.933.043 bytes de parquet (1,93 MB, seis archivos): forecast 0,50 MB, alertas 0,33 MB,
  canasta 0,94 MB, brecha semanal 0,13 MB, brecha última 0,02 MB y KVI 5 KB, más `resumen_semanal.json`
  (7,9 KB).
- **BigQuery:** 6 tablas, 319.486 filas, 7.412.250 bytes; expiración 8-feb-2027. Conteos BQ = DuckDB;
  columnas de fecha verificadas como `DATE`.
- **Checks:** `forecast_sin_drift`, `transmision_completa`, `alertas_coherentes`,
  `api_snapshot_bajo_limite` y los de frescura pasaron. `forecast_al_dia` había quedado colgado de
  `gold.fct_precio_semanal` y corría antes de regenerar el forecast; lo moví a `gold.forecast` y ahora
  pasa (panel y cutoff 2026-12-07).
- **CI:** verde con `dbt parse`. El push del snapshot nuevo dispara el redeploy de Render.

## Automatización semanal (cierre de la Fase 11)

El LaunchAgent `com.priceintelligence.canasta.weekly` quedó instalado en el Mac y corre
`scripts/run_weekly_refresh.py` los lunes a las 09:00 (hora local). El runner ejecuta las particiones
del año (y del anterior en las dos primeras semanas de enero), y si `api_snapshot/` cambió lo commitea y
lo pushea solo cuando el repo está en `main`, sin cambios locales fuera del snapshot y sin commits
locales sin pushear. Se probó con `launchctl kickstart` tres veces: 192 s (auto-push omitido por cambios
locales), 169 s (`snapshot: sin_cambios`) y 145,3 s con auto-push real (commit `719a2e8`), siempre con
exit 0. Los logs quedan en `.dagster_home/weekly_refresh.out` y `.err`; se instala con
`make install-weekly` y se quita con `make uninstall-weekly`.

`mindicador.cl` sigue siendo una dependencia frágil; el fallback evita tumbar el job, pero si la fuente
sigue caída el dólar queda cada vez más rezagado.


## Resumen semanal con Gemini (Fase 12, día 2)

`pic.summary.input` arma el input desde el snapshot: la semana, el índice de canasta nacional y de la
RM (índice, productos y cobertura) y el top-20 de alertas. Los valores se redondean a dos decimales (la
cobertura también se expone como porcentaje) para que el texto y el input usen exactamente los mismos
números. El input queda guardado dentro de `api_snapshot/resumen_semanal.json` junto al resumen.

`pic.summary.weekly` define el prompt: español, 3 a 5 oraciones, solo hechos del JSON, sin calcular ni
redondear, sin información externa ni markdown. La validación posterior (`validate_summary`) extrae todos
los números del texto, normaliza coma/punto con `Decimal` y exige que cada uno aparezca en el input
(keys, strings y valores). Si Gemini no está disponible, devuelve un texto vacío o cita un número que no
está en el input, se usa una plantilla determinista que también pasa la validación. El resultado incluye
`fuente` (`gemini` o `plantilla`), `validado`, `numeros_invalidos` y `motivo`.

El asset `api/resumen` depende de `api/snapshot`, está incluido en `weekly_refresh` y escribe el JSON;
también se puede correr a mano con `make summary` (`scripts/weekly_summary.py`). `GET /resumen` lo sirve.
La key se crea en Google AI Studio (<https://aistudio.google.com/app/apikey>) y se pega en `.env` como
`GEMINI_API_KEY`. El modelo se puede cambiar con `GEMINI_MODEL` (por defecto `gemini-3.5-flash-lite`).
El 15-dic-2026 se generó con Gemini real (`fuente=gemini`, `validado=true`); `GET /resumen` sirve ese texto.
Sin key, el asset cae a la plantilla y el pipeline sigue.

Ejemplo generado con Gemini el 15-dic-2026:

> Para la semana que inicia el 2026-12-07, el índice nacional de precios de alimentos registró un valor de
> 114.16 con 31 productos y una cobertura del 56.72 por ciento, mientras que el índice de la Región
> Metropolitana se situó en 112.45 con la misma cantidad de productos y cobertura. Entre las principales
> alertas del top-20 se destaca una anomalía de precio en la Malaya ubicada en la Región de Los Lagos, con
> un desvío de 3.39 y una severidad de 65.24. Asimismo, se detectaron brechas de canal con supermercados
> más caros para el Huevo color grande (primera) en la Región Metropolitana de Santiago con un desvío de
> 1.08 y para la Palta en la Región de Los Lagos con un desvío de 1.09.


## Dashboard local (Fase 12, día 1)

Se optó por un dashboard local servido por la API (opción B) en lugar de construir las páginas en Looker
Studio; las tablas de BigQuery siguen publicadas por si se quiere conectar Looker más adelante. El
dashboard no usa CDN ni un frontend separado: el servidor arma el HTML y los SVG.

| Ruta | Qué muestra |
|---|---|
| `/dashboard` | índice nacional y RM de las últimas 104 semanas con una banda de mínimo/máximo móvil de 52 semanas, KPIs y el resumen semanal |
| `/dashboard/kvi` | subíndice de los 20 productos KVI (pesos renormalizados), tabla de productos y KVIs en el top-20 |
| `/dashboard/brecha` | selector de región, ratio supermercado/feria mediano, productos sobre su p90 y tabla de mayores brechas |
| `/dashboard/alertas` | KPIs, evolución semanal por tipo (52 semanas) y top-20 de la última semana |

La banda del índice es descriptiva (rango móvil de 52 semanas), no un intervalo de confianza. El
dashboard lee seis parquet del snapshot más `resumen_semanal.json`; no consulta DuckDB. La API más el
dashboard midieron **164 MB** de pico de memoria. `/` redirige a `/dashboard`. En Render las rutas quedan
bajo <https://price-intelligence-canasta-api.onrender.com/dashboard>. Capturas full-page del corte
2026-12-07 en `docs/screenshots/`.
