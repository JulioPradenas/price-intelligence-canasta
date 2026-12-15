"""Modelos de respuesta de la API."""

from datetime import date

from pydantic import BaseModel


class ForecastPoint(BaseModel):
    ds: date
    h: int
    p10: float
    p50: float
    p90: float


class ForecastSeries(BaseModel):
    unique_id: str
    producto_base: str
    producto_detalle: str | None = None
    variedad: str | None = None
    calidad: str | None = None
    grupo: str | None = None
    unidad: str
    unidad_base: str
    puntos: list[ForecastPoint]


class ForecastResponse(BaseModel):
    producto: str
    region: str
    canal: str
    corte: date
    n_series: int
    series: list[ForecastSeries]


class AlertaSemana(BaseModel):
    ranking: int
    tipo_alerta: str
    producto: str
    producto_detalle: str
    region: str
    unidad: str
    desvio: float
    direccion: str
    peso_ipc: float
    es_kvi: bool
    severidad: float


class AlertasResponse(BaseModel):
    semana: date
    n: int
    alertas: list[AlertaSemana]


class CanastaSemana(BaseModel):
    semana_inicio: date
    indice: float
    n_productos: int
    cobertura_peso_alimentos: float


class CanastaProducto(BaseModel):
    codigo_producto_ipc: str
    glosa_producto: str
    n_series: int
    precio_relativo: float
    peso_ipc: float
    peso: float
    contribucion: float


class CanastaResponse(BaseModel):
    ambito: str
    ultima_semana: date
    indice: float
    n_productos: int
    cobertura_peso_alimentos: float
    historico: list[CanastaSemana]
    productos: list[CanastaProducto]


class HealthResponse(BaseModel):
    status: str
    corte_pronostico: date | None
    ultima_semana_alertas: date | None
    ultima_semana_canasta: date | None
    filas_pronostico: int
    filas_alertas_semana: int
    filas_canasta: int


class ResumenResponse(BaseModel):
    semana_inicio: date
    texto: str
    fuente: str
    validado: bool
    numeros_invalidos: list[str] = []
    motivo: str | None = None
