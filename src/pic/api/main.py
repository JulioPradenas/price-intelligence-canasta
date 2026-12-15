"""API pública sobre el snapshot parquet de gold.

`/health`, `/forecast?producto=&region=&canal=`, `/alertas?semana=`, `/canasta` y `/resumen`.
Lee solo `api_snapshot/`: no consulta el warehouse ni carga modelos, para caber en el free tier.
"""

import json
import os
import re
import unicodedata
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse

from pic.api.dashboard import render_dashboard
from pic.api.schemas import (
    AlertaSemana,
    AlertasResponse,
    CanastaProducto,
    CanastaResponse,
    CanastaSemana,
    ForecastPoint,
    ForecastResponse,
    ForecastSeries,
    HealthResponse,
    ResumenResponse,
)

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SNAPSHOT_DIR = ROOT / "api_snapshot"
REGION_ALIASES = {
    "rm": "region metropolitana de santiago",
    "region metropolitana": "region metropolitana de santiago",
    "metropolitana": "region metropolitana de santiago",
}
CANAL_ALIASES = {
    "feria": "feria libre",
    "super": "supermercado",
}
DATE_COLUMNS = {"ds", "cutoff", "semana_inicio"}


def _normalize(text: object) -> str:
    """Minúsculas, sin acentos y con espacios colapsados para comparar consultas."""
    value = unicodedata.normalize("NFKD", str(text))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", value).strip().casefold()


def _match_value(query: str, candidates: list[str], aliases: dict[str, str]) -> str | None:
    """Resuelve una consulta contra los valores disponibles, aceptando alias y prefijo de región."""
    normalized = _normalize(query)
    normalized = aliases.get(normalized, normalized)
    by_normalized = {_normalize(candidate): candidate for candidate in candidates}
    if normalized in by_normalized:
        return by_normalized[normalized]
    for candidate in candidates:
        name = _normalize(candidate)
        for prefix in ("region de ", "region del ", "region la "):
            if name.startswith(prefix) and name[len(prefix) :] == normalized:
                return candidate
    return None


@lru_cache(maxsize=4)
def _load(directory: str) -> dict[str, pd.DataFrame]:
    path = Path(directory)
    frames = {
        name: pd.read_parquet(path / f"{name}.parquet")
        for name in ("forecast", "alertas_semana", "canasta", "kvi", "brecha_semanal", "brecha_ultima")
    }
    for frame in frames.values():
        for column in DATE_COLUMNS & set(frame.columns):
            frame[column] = pd.to_datetime(frame[column]).dt.date
    return frames


def _text(value: object) -> str | None:
    if value is None or pd.isna(value):
        return None
    return str(value)


def create_app(snapshot_dir: str | Path | None = None) -> FastAPI:
    directory = Path(snapshot_dir) if snapshot_dir is not None else Path(
        os.environ.get("API_SNAPSHOT_DIR", DEFAULT_SNAPSHOT_DIR)
    )
    app = FastAPI(
        title="Price Intelligence de la canasta",
        version="0.1.0",
        description="Pronóstico, alertas y índice de precios de alimentos en Chile, con dashboard en /dashboard.",
    )

    def data() -> dict[str, pd.DataFrame]:
        try:
            return _load(str(directory))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail="snapshot parquet no disponible") from exc

    def summary_payload() -> dict | None:
        path = directory / "resumen_semanal.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/dashboard")

    def dashboard_page(page: str, region: str | None = None) -> HTMLResponse:
        try:
            return HTMLResponse(render_dashboard(page, data(), summary=summary_payload(), region=region))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard_indice() -> HTMLResponse:
        return dashboard_page("indice")

    @app.get("/dashboard/kvi", response_class=HTMLResponse)
    def dashboard_kvi() -> HTMLResponse:
        return dashboard_page("kvi")

    @app.get("/dashboard/brecha", response_class=HTMLResponse)
    def dashboard_brecha(
        region: Annotated[str | None, Query(description="Región a mostrar")] = None,
    ) -> HTMLResponse:
        return dashboard_page("brecha", region)

    @app.get("/dashboard/alertas", response_class=HTMLResponse)
    def dashboard_alertas() -> HTMLResponse:
        return dashboard_page("alertas")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        frames = data()
        forecast = frames["forecast"]
        alertas = frames["alertas_semana"]
        canasta = frames["canasta"]
        return HealthResponse(
            status="ok",
            corte_pronostico=max(forecast["cutoff"]) if len(forecast) else None,
            ultima_semana_alertas=max(alertas["semana_inicio"]) if len(alertas) else None,
            ultima_semana_canasta=max(canasta["semana_inicio"]) if len(canasta) else None,
            filas_pronostico=len(forecast),
            filas_alertas_semana=len(alertas),
            filas_canasta=len(canasta),
        )

    @app.get("/forecast", response_model=ForecastResponse)
    def forecast(
        producto: Annotated[str, Query(description="Producto base, p. ej. Tomate")],
        region: Annotated[str, Query(description="Nombre de la región o RM")],
        canal: Annotated[str, Query(description="Tipo de punto: Supermercado, Feria libre, ...")],
    ) -> ForecastResponse:
        forecast_frame = data()["forecast"]
        product = _match_value(producto, sorted(forecast_frame["producto_base"].dropna().unique()), {})
        if product is None:
            raise HTTPException(status_code=404, detail=f"producto '{producto}' no encontrado")
        region_value = _match_value(region, sorted(forecast_frame["region"].dropna().unique()), REGION_ALIASES)
        if region_value is None:
            raise HTTPException(status_code=404, detail=f"región '{region}' no encontrada")
        canal_value = _match_value(canal, sorted(forecast_frame["tipo_punto"].dropna().unique()), CANAL_ALIASES)
        if canal_value is None:
            raise HTTPException(status_code=404, detail=f"canal '{canal}' no encontrado")

        subset = forecast_frame[
            (forecast_frame["producto_base"] == product)
            & (forecast_frame["region"] == region_value)
            & (forecast_frame["tipo_punto"] == canal_value)
        ]
        if subset.empty:
            raise HTTPException(
                status_code=404,
                detail=f"sin pronóstico para producto '{product}'. región '{region_value}', canal '{canal_value}'",
            )

        series: list[ForecastSeries] = []
        for unique_id, group in subset.sort_values(["variedad", "calidad", "unidad_base", "h"]).groupby("unique_id", sort=True):
            row = group.iloc[0]
            points = [
                ForecastPoint(ds=point.ds, h=int(point.h), p10=float(point.p10), p50=float(point.p50), p90=float(point.p90))
                for point in group.sort_values("h").itertuples()
            ]
            series.append(
                ForecastSeries(
                    unique_id=str(unique_id),
                    producto_base=_text(row["producto_base"]) or product,
                    producto_detalle=_text(row["producto_detalle"]),
                    variedad=_text(row["variedad"]),
                    calidad=_text(row["calidad"]),
                    grupo=_text(row["grupo"]),
                    unidad=_text(row["unidad"]) or "",
                    unidad_base=_text(row["unidad_base"]) or "",
                    puntos=points,
                )
            )
        return ForecastResponse(
            producto=product,
            region=region_value,
            canal=canal_value,
            corte=max(subset["cutoff"]),
            n_series=len(series),
            series=series,
        )

    @app.get("/alertas", response_model=AlertasResponse)
    def alertas(
        semana: Annotated[date | None, Query(description="Lunes de la semana ISO; por defecto la última")] = None,
    ) -> AlertasResponse:
        alert_frame = data()["alertas_semana"]
        target = semana if semana is not None else (max(alert_frame["semana_inicio"]) if len(alert_frame) else None)
        if target is None:
            raise HTTPException(status_code=404, detail="sin alertas en el snapshot")
        subset = alert_frame[alert_frame["semana_inicio"] == target].sort_values("ranking")
        rows = [
            AlertaSemana(
                ranking=int(row.ranking),
                tipo_alerta=str(row.tipo_alerta),
                producto=str(row.producto),
                producto_detalle=str(row.producto_detalle),
                region=str(row.region),
                unidad=str(row.unidad),
                desvio=float(row.desvio),
                direccion=str(row.direccion),
                peso_ipc=float(row.peso_ipc),
                es_kvi=bool(row.es_kvi),
                severidad=float(row.severidad),
            )
            for row in subset.itertuples()
        ]
        return AlertasResponse(semana=target, n=len(rows), alertas=rows)

    @app.get("/resumen", response_model=ResumenResponse)
    def resumen() -> ResumenResponse:
        path = directory / "resumen_semanal.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="sin resumen semanal en el snapshot") from exc
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=503, detail="resumen semanal inválido") from exc
        return ResumenResponse(
            semana_inicio=payload["semana_inicio"],
            texto=payload["texto"],
            fuente=payload["fuente"],
            validado=bool(payload["validado"]),
            numeros_invalidos=payload.get("numeros_invalidos", []),
            motivo=payload.get("motivo"),
        )

    @app.get("/canasta", response_model=CanastaResponse)
    def canasta(
        ambito: Annotated[Literal["rm", "nacional"], Query()] = "nacional",
        semanas: Annotated[int, Query(ge=1, le=700)] = 104,
    ) -> CanastaResponse:
        frame = data()["canasta"]
        subset = frame[frame["ambito"] == ambito]
        if subset.empty:
            raise HTTPException(status_code=404, detail=f"sin índice para ámbito '{ambito}'")
        weekly = (
            subset.groupby("semana_inicio", as_index=False)
            .agg(
                indice=("indice", "first"),
                n_productos=("n_productos", "first"),
                cobertura_peso_alimentos=("cobertura_peso_alimentos", "first"),
            )
            .sort_values("semana_inicio")
        )
        latest = weekly.iloc[-1]
        latest_week = latest["semana_inicio"]
        products = subset[subset["semana_inicio"] == latest_week].sort_values("contribucion", ascending=False)
        return CanastaResponse(
            ambito=ambito,
            ultima_semana=latest_week,
            indice=float(latest["indice"]),
            n_productos=int(latest["n_productos"]),
            cobertura_peso_alimentos=float(latest["cobertura_peso_alimentos"]),
            historico=[
                CanastaSemana(
                    semana_inicio=row.semana_inicio,
                    indice=float(row.indice),
                    n_productos=int(row.n_productos),
                    cobertura_peso_alimentos=float(row.cobertura_peso_alimentos),
                )
                for row in weekly.tail(semanas).itertuples()
            ],
            productos=[
                CanastaProducto(
                    codigo_producto_ipc=str(row.codigo_producto_ipc),
                    glosa_producto=str(row.glosa_producto),
                    n_series=int(row.n_series),
                    precio_relativo=float(row.precio_relativo),
                    peso_ipc=float(row.peso_ipc),
                    peso=float(row.peso),
                    contribucion=float(row.contribucion),
                )
                for row in products.itertuples()
            ],
        )

    return app


app = create_app()
