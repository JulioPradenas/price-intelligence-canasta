# Guía de demo — puntos para mencionar

No es un guion para leer; es una lista de ideas y datos para explicar el proyecto, el pipeline,
cada página del dashboard y el uso que se le puede dar.

## 1. En una frase

- Forecasting semanal de precios de alimentos en Chile, por producto × región × canal.
- Convierte datos públicos en una lectura simple: cuánto cuesta la canasta, qué pasó con los productos clave, dónde hay brechas entre canales y qué alertas mirar.
- El pronóstico es probabilístico y a 8 semanas: precio esperado (`p50`) y rango (`p10`–`p90`).
- No es un predictor binario de “sube/baja” ni un simulador causal del tipo “IPC +X % ⇒ producto +Y %”.

## 2. Datos

- **ODEPA:** precios al consumidor y mayoristas de frutas y hortalizas.
- **INE:** Índice de Ventas de Supermercados (ISUP).
- **mindicador:** dólar observado, UF e IPC.
- **Ventana de modelamiento:** 2014-07-21 a 2026-12-07; 1.614 series elegibles; 9 regiones; 112 productos base.
- **KVI** (Key Value Items): 20 productos clave por peso y frecuencia de compra (49,5 % del peso de alimentos; 1.115 de 1.614 series). En la canasta representan ~87 % del peso.
- Warehouse local: DuckDB; transformación con dbt.

## 3. Flujo técnico

- **Automatización:** LaunchAgent de macOS los lunes 09:00; manual con `make weekly`; el schedule de Dagster define el mismo recorrido.
- **Ingesta:** ODEPA, INE y mindicador a bronze.
- **dbt:** silver (series semanales, calendario, cruces) y gold (panel, índice de canasta, brecha de canales, mapa KVI).
- **Forecast:** LightGBM global; 8 semanas; lags de precio, calendario, precio mayorista y dólar rezagados 8 semanas, región y canal; registro en MLflow con alias `champion`.
- **Transmisión:** ECM asimétrico y NARDL para 25 pares mayorista → retail en la RM; Engle-Granger, ADF/KPSS, asimetría y vida media.
- **Alertas:** p-values conformales con calibración pooled + BH q=0,10 por semana; tres tipos (`anomalia_precio`, `brecha_canal`, `desvio_ecm`); top-20 por severidad.
- **Snapshot:** seis parquet + `resumen_semanal.json` en `api_snapshot/`.
- **API:** FastAPI en Render lee solo el snapshot; `/forecast`, `/alertas`, `/canasta`, `/resumen`, `/health` y `/dashboard`.
- **Publicación:** el asset `publish/bq_sandbox` sube seis tablas chicas a BigQuery con `WRITE_TRUNCATE` y expiración de 55 días.
- **Cierre del ciclo:** el runner pushea el snapshot si el repo está limpio; Render redeploya; el dashboard y la API quedan actualizados.

## 4. Dashboard, página por página

### `/dashboard` — Índice de la canasta

- **Qué se ve:** índice nacional y RM, variación semanal, cobertura, banda y resumen semanal.
- **Cómo se calcula:** suma ponderada de `precio_relativo` por producto IPC; base 2023 = 100; pesos IPC renormalizados por semana y ámbito.
- **Banda:** mínimo y máximo móvil de 52 semanas; es una referencia descriptiva, no un intervalo de confianza.
- **Resumen de la semana:** tarjeta con borde verde; badge `Gemini`; texto generado por Gemini y validado contra el input.
- **Qué mencionar:** el índice muestra el nivel general; la banda da contexto histórico; el resumen traduce los números a lenguaje natural.

### `/dashboard/kvi` — Productos clave

- **Qué se ve:** subíndice KVI nacional y RM, peso KVI en la canasta, KVIs en el top-20 y tabla de los 20 productos.
- **Cómo se calcula:** se toman solo los productos marcados KVI y se renormalizan sus pesos de canasta; el subíndice es `sum(contribución) / sum(peso)`.
- **Tabla:** ranking KVI, código IPC, índice nacional, índice RM, variación semanal y peso.
- **Qué mencionar:** KVI = productos clave, no “KBI”; sirve para vigilar lo que más pesa en el gasto y priorizar alertas.

### `/dashboard/brecha` — Supermercado vs feria

- **Qué se ve:** selector de región, ratio supermercado/feria mediano, porcentaje de productos sobre su p90 y tabla de mayores brechas.
- **Cómo se calcula:** `ratio_sup_feria = precio_supermercado / precio_feria`; el p90 de cada producto se calcula con 104 semanas previas; `brecha_sobre_p90` marca los casos anómalos.
- **Gráficos:** ratio mediano y umbral p90 (izquierda); porcentaje de productos sobre p90 (derecha).
- **Qué mencionar:** una brecha alta no siempre es alerta; se compara contra el p90 histórico del mismo producto.

### `/dashboard/alertas` — Top-20 de la semana

- **Qué se ve:** KPIs por tipo, evolución semanal y tabla del top-20 con severidad, desvío, región, unidad y KVI.
- **Cómo se calcula:** severidad = desvío normalizado × peso IPC × (1 + KVI_BOOST); los KVI duplican su severidad.
- **Tipos:** anomalía de precio (conformal + FDR), brecha de canal (ratio sobre p90) y desvío ECM (error de equilibrio sobre p90).
- **Qué mencionar:** el top-20 está dominado por brecha de canal por volumen, no necesariamente por severidad; el ranking se lee por severidad.

### Tarjeta de resumen (Gemini)

- **Qué se ve:** tarjeta “Resumen de la semana” en `/dashboard`, con badge `Gemini`.
- **De dónde sale:** asset `api/resumen` dentro del pipeline; no se llama a Gemini en cada request.
- **Validación:** todos los números del texto deben existir en el input (índice + top-20); si Gemini falla o inventa un número, se usa la plantilla.
- **Lectura:** badge `Gemini` = generado por el modelo; badge `Plantilla` = fallback determinista.

## 5. Uso aplicado (para el consumidor)

- **Pregunta de canasta:** ¿cómo viene el nivel general de precios de alimentos? → índice, variación y banda.
- **Pregunta de productos clave:** ¿qué productos conviene vigilar? → página KVI y KVIs en el top-20.
- **Pregunta de canal:** ¿está más caro en supermercado que en feria? → página de brecha y tabla por región.
- **Pregunta de alertas:** ¿qué pasó esta semana que merezca atención? → top-20 y resumen semanal.
- **Pregunta de pronóstico:** ¿cuánto podría costar un producto en 8 semanas? → `GET /forecast` con producto, región y canal (por ejemplo, Malaya en RM y supermercado); la variación se lee contra el precio actual.
- **Límite honesto:** no simula “IPC +X % ⇒ Malaya +Y %”; el IPC se usa para ponderar la canasta y el modelo no lo usa como variable causal.

## 6. Números para citar

- **Modelo:** MASE 1.647 (LightGBM global) vs 1.690 (AutoARIMA); cobertura 79,8 % y 89,8 % para 80/90; gana a AutoARIMA en 50,9 % de las series; el tuning no mejora (1.646 vs 1.647).
- **Transmisión:** 25 pares RM × 645 semanas; Engle-Granger rechaza 16/25; ECM 22/25 corrigen ambos tramos; 2 asimétricos válidos; vida media mediana 8,0 semanas.
- **Alertas:** 44.346 anomalías sin FDR → 170 con BH q=0,10 por semana; tres tipos; top-20 por severidad.
- **Corte vivo 2026-12-07:** 26 pares (23 corrigen ambos, 2 asimétricos), 23.498 alertas (168 anomalías), 12.160 filas en el top-20.
- **Operación:** snapshot de 1,93 MB; API + dashboard con pico de 164 MB; 322 tests; CI con `dbt parse`.
- **Evaluación:** las métricas de backtesting y retrospectivas son al corte 2026-11-23; el refresco del 15-dic-2026 actualizó las tablas vivas, no los notebooks.

## 7. Límites y preguntas difíciles

- La banda del índice es un rango móvil, no un intervalo de confianza.
- El forecast es de precio con incertidumbre, no una clasificación de sube/baja y no un modelo causal de IPC.
- La mejora sobre AutoARIMA es chica; no conviene venderla como un salto.
- La asimetría de transmisión es sólida en 2 de 25 pares; no es un fenómeno general.
- El batch corre en el Mac: si está apagado, la API y el dashboard siguen con el último corte; BigQuery expira a los 55 días.
- `mindicador.cl` es intermitente; si falla, se reutilizan los datos existentes y el h=8 puede quedar sin el rezago de dólar observado.
- La API es pública, sin autenticación, y Render free puede tardar ~1 min en despertar.
- No hay una tarjeta de pronóstico por producto en el dashboard; el pronóstico puntual está en `/forecast`.

## 8. Recorrido sugerido

- [ ] Abrir `/dashboard`; señalar KPIs, tarjeta de resumen con badge `Gemini` y los dos gráficos con banda.
- [ ] Pasar a `/dashboard/kvi`; definir KVI y mostrar la tabla y el subíndice.
- [ ] Pasar a `/dashboard/brecha`; cambiar la región y mostrar ratio, p90 y tabla.
- [ ] Pasar a `/dashboard/alertas`; mostrar el top-20 y la evolución por tipo.
- [ ] Abrir `/resumen` o `/docs`; mostrar que la API expone el resumen y los datos.
- [ ] Opcional: mostrar `make dagster` (lineage y checks) y `make mlflow` (champion).
- [ ] Cerrar con el flujo automático: `make weekly` → snapshot/BigQuery → push → Render; y con la sección de costo cero y límites.
