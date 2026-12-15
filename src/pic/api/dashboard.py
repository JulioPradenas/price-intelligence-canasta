"""Dashboard HTML de la API: índice, KVI, brecha y top-20 de alertas.

Se genera en el servidor con SVG inline para no depender de CDN ni de un frontend separado. Lee las
mismas tablas del snapshot que el resto de la API y el resumen semanal de `resumen_semanal.json`.
"""

from __future__ import annotations

import html
import math
from collections.abc import Callable
from datetime import date
from typing import Any

import pandas as pd

PAGES = {
    "indice": ("Índice de la canasta", "/dashboard"),
    "kvi": ("KVIs", "/dashboard/kvi"),
    "brecha": ("Brecha por canal", "/dashboard/brecha"),
    "alertas": ("Top-20 alertas", "/dashboard/alertas"),
}
DEFAULT_REGION = "Región Metropolitana de Santiago"
TYPE_META = {
    "anomalia_precio": ("Anomalía de precio", "type-anomalia"),
    "brecha_canal": ("Brecha de canal", "type-brecha"),
    "desvio_ecm": ("Desvío ECM", "type-ecm"),
}
TYPE_COLORS = {
    "anomalia_precio": "#d1495b",
    "brecha_canal": "#2a6f97",
    "desvio_ecm": "#2a9d8f",
}
DIRECTION_LABELS = {
    "sube": "Sube",
    "baja": "Baja",
    "supermercado_caro": "Supermercado caro",
    "feria_cara": "Feria cara",
}
INDEX_COLOR = "#1f6f8b"
KVI_COLOR = "#2a9d8f"
BREACH_COLOR = "#d97b29"

CSS = """
:root { --ink:#17232f; --muted:#607080; --line:#dce4ec; --bg:#f3f6f9; --card:#ffffff; --brand:#0b4f6c; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; }
.wrap { max-width:1220px; margin:0 auto; }
header.top { background:linear-gradient(120deg,#083b52,#0e6a7d); color:#fff; padding:20px 28px 0; }
.topline { display:flex; justify-content:space-between; align-items:flex-start; gap:20px; }
.brand { font-size:22px; font-weight:750; letter-spacing:-.02em; }
.meta { opacity:.82; font-size:13px; margin-top:4px; }
.api-link { color:#d9f0f5; text-decoration:none; font-size:13px; white-space:nowrap; }
nav.tabs { display:flex; gap:4px; flex-wrap:wrap; margin-top:16px; }
nav.tabs a { color:#d7edf3; text-decoration:none; padding:9px 13px; border-radius:7px 7px 0 0; font-size:14px; }
nav.tabs a.active { background:#f3f6f9; color:#0b4f6c; font-weight:650; }
main { padding:22px 28px 40px; }
.page-head { margin-bottom:16px; }
h1 { margin:0 0 4px; font-size:25px; letter-spacing:-.02em; }
h2 { margin:0; font-size:17px; }
h3 { margin:0 0 4px; font-size:14px; }
.sub { color:var(--muted); font-size:12px; line-height:1.4; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:13px; margin-bottom:16px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:15px 16px;
        box-shadow:0 1px 2px rgba(15,40,60,.04); }
.kpi .label { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.07em; font-weight:650; }
.kpi .value { font-size:25px; font-weight:750; margin-top:5px; letter-spacing:-.02em; }
.kpi .hint { color:var(--muted); font-size:12px; margin-top:4px; }
.grid2 { display:grid; grid-template-columns:1fr 1fr; gap:14px; margin-bottom:16px; }
.section-head { display:flex; justify-content:space-between; align-items:baseline; gap:12px; margin-bottom:9px; }
.chart-wrap svg { width:100%; height:auto; display:block; }
.chart .axis-label { fill:#607080; font-size:11px; }
.chart .grid { stroke:#e4ebf1; stroke-width:1; }
.axis-line { stroke:#c8d3dd; stroke-width:1; }
.legend { display:flex; gap:14px; flex-wrap:wrap; color:var(--muted); font-size:12px; margin-top:8px; }
.swatch { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:5px; vertical-align:middle; }
.swatch.band { background:#9dc8d8; opacity:.7; }
table { width:100%; border-collapse:collapse; font-size:13px; }
th { text-align:left; color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.04em;
     padding:8px 6px; border-bottom:1px solid var(--line); white-space:nowrap; }
td { padding:8px 6px; border-bottom:1px solid #edf1f5; vertical-align:top; }
tr:last-child td { border-bottom:none; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.pill { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:650; white-space:nowrap; }
.pill.kvi { background:#e7f6ef; color:#0d7450; }
.pill.type-anomalia { background:#fdecec; color:#a61b29; }
.pill.type-brecha { background:#e6f0f7; color:#225f88; }
.pill.type-ecm { background:#e7f5f1; color:#1d7c6c; }
.pill.plantilla { background:#eef2f6; color:#4b5b6b; }
.pill.gemini { background:#e8f0ff; color:#2f5da8; }
.pill.flag { background:#fff2dd; color:#a15c00; }
.summary-card { border-left:4px solid #2a9d8f; margin-bottom:16px; }
.summary-card p { margin:8px 0 0; line-height:1.55; font-size:14px; }
.note { color:var(--muted); font-size:12px; line-height:1.5; margin-top:10px; }
.filter { display:flex; align-items:center; gap:8px; margin-bottom:14px; font-size:13px; color:var(--muted); }
.filter select { font:inherit; padding:5px 8px; border:1px solid var(--line); border-radius:6px; background:#fff; color:var(--ink); }
.filter button { font:inherit; padding:5px 12px; border:0; border-radius:6px; background:var(--brand); color:#fff; cursor:pointer; }
footer { color:var(--muted); font-size:12px; padding:0 28px 28px; }
@media (max-width:840px) { .grid2 { grid-template-columns:1fr; } header.top, main { padding-left:18px; padding-right:18px; } }
"""


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _fmt(value: object, decimals: int = 1) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _e(value)
    if not math.isfinite(number):
        return "—"
    text = f"{number:,.{decimals}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_int(value: object) -> str:
    if value is None:
        return "—"
    try:
        return f"{round(float(value)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "—"


def _fmt_pct(value: object, decimals: int = 1) -> str:
    if value is None:
        return "—"
    try:
        return _fmt(float(value) * 100, decimals) + " %"
    except (TypeError, ValueError):
        return "—"


def _fmt_change(value: object) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    sign = "+" if number > 0 else ""
    return f"{sign}{_fmt(number, 1)} %"


def _fmt_clp(value: object) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    return f"${round(number):,}".replace(",", ".")


def _type_badge(kind: object) -> str:
    label, css = TYPE_META.get(str(kind), (str(kind), ""))
    return f'<span class="pill {css}">{_e(label)}</span>'


def _kvi_badge(value: object) -> str:
    return '<span class="pill kvi">KVI</span>' if bool(value) else ""


def _latest_week(frames: dict[str, pd.DataFrame]) -> date | None:
    weeks = []
    for name in ("canasta", "alertas_semana", "brecha_semanal"):
        frame = frames.get(name)
        if frame is not None and len(frame) and "semana_inicio" in frame:
            weeks.extend(week for week in frame["semana_inicio"].dropna().tolist())
    return max(weeks) if weeks else None


def _clean(values: list[object]) -> list[float | None]:
    cleaned: list[float | None] = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError):
            cleaned.append(None)
        else:
            cleaned.append(number if math.isfinite(number) else None)
    return cleaned


def _line_chart(
    dates: list[date],
    series: list[dict[str, Any]],
    *,
    band: dict[str, Any] | None = None,
    y_formatter: Callable[[float], str] | None = None,
    width: int = 760,
    height: int = 300,
    zero_floor: bool = False,
) -> str:
    n = len(dates)
    if n == 0:
        return '<p class="sub">Sin datos para graficar.</p>'
    formatter = y_formatter or (lambda value: _fmt(value, 1))
    cleaned_series = [{**item, "values": _clean(list(item["values"]))} for item in series]
    cleaned_band = None
    if band:
        cleaned_band = {**band, "low": _clean(list(band["low"])), "high": _clean(list(band["high"]))}
    values: list[float] = []
    for item in cleaned_series:
        values.extend(value for value in item["values"] if value is not None)
    if cleaned_band:
        values.extend(value for value in cleaned_band["low"] + cleaned_band["high"] if value is not None)
    if not values:
        return '<p class="sub">Sin datos para graficar.</p>'
    ymin, ymax = min(values), max(values)
    span = ymax - ymin
    pad = span * 0.08 if span else max(abs(ymax) * 0.02, 1.0)
    ymin -= pad
    ymax += pad
    if zero_floor:
        ymin = max(ymin, 0.0)
    left, right, top, bottom = 58, 18, 18, 34
    plot_w, plot_h = width - left - right, height - top - bottom
    xs = [left + plot_w / 2 if n == 1 else left + plot_w * i / (n - 1) for i in range(n)]

    def y_position(value: float) -> float:
        return top + (ymax - value) / (ymax - ymin) * plot_h

    parts = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Gráfico de líneas">']
    if cleaned_band:
        high = [(x, y_position(y)) for x, y in zip(xs, cleaned_band["high"], strict=True) if y is not None]
        low = [(x, y_position(y)) for x, y in zip(xs, cleaned_band["low"], strict=True) if y is not None]
        if len(high) >= 2 and len(low) >= 2:
            points = " ".join(f"{x:.1f},{y:.1f}" for x, y in high + list(reversed(low)))
            parts.append(f'<polygon points="{points}" fill="{cleaned_band["color"]}" fill-opacity="0.16"/>')
    for i in range(5):
        value = ymin + (ymax - ymin) * i / 4
        y = y_position(value)
        parts.append(f'<line class="grid" x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}"/>')
        parts.append(f'<text class="axis-label" x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{_e(formatter(value))}</text>')
    parts.append(f'<line class="axis-line" x1="{left}" y1="{height - bottom}" x2="{width - right}" y2="{height - bottom}"/>')
    if n == 1:
        tick_indices = [0]
    else:
        tick_indices = sorted({0, n // 4, n // 2, 3 * n // 4, n - 1})
    for idx in tick_indices:
        anchor = "start" if idx == 0 else "end" if idx == n - 1 else "middle"
        label = dates[idx].strftime("%Y-%m")
        parts.append(f'<text class="axis-label" x="{xs[idx]:.1f}" y="{height - 12}" text-anchor="{anchor}">{label}</text>')
    for item in cleaned_series:
        points = [(x, y_position(value)) for x, value in zip(xs, item["values"], strict=True) if value is not None]
        if not points:
            continue
        dash = ' stroke-dasharray="5 4"' if item.get("dashed") else ""
        coordinates = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        if len(points) == 1:
            parts.append(f'<circle cx="{points[0][0]:.1f}" cy="{points[0][1]:.1f}" r="3.5" fill="{item["color"]}"/>')
        else:
            parts.append(
                f'<polyline points="{coordinates}" fill="none" stroke="{item["color"]}" stroke-width="2.4" '
                f'stroke-linecap="round" stroke-linejoin="round"{dash}/>'
            )
        last_x, last_y = points[-1]
        parts.append(f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="3.2" fill="{item["color"]}"/>')
    parts.append("</svg>")
    return "".join(parts)


def _legend(series: list[dict[str, Any]], band_label: str | None = None) -> str:
    items = []
    for item in series:
        items.append(f'<span><span class="swatch" style="background:{item["color"]}"></span>{_e(item["name"])}</span>')
    if band_label:
        items.append(f'<span><span class="swatch band"></span>{_e(band_label)}</span>')
    return '<div class="legend">' + "".join(items) + "</div>"


def _chart_card(title: str, subtitle: str, svg: str, legend: str = "") -> str:
    return (
        f'<section class="card"><div class="section-head"><div><h2>{_e(title)}</h2>'
        f'<div class="sub">{_e(subtitle)}</div></div></div><div class="chart-wrap">{svg}</div>{legend}</section>'
    )


def _kpis(items: list[tuple[str, str, str]]) -> str:
    cards = "".join(
        f'<div class="card kpi"><div class="label">{_e(label)}</div><div class="value">{_e(value)}</div>'
        f'<div class="hint">{_e(hint)}</div></div>'
        for label, value, hint in items
    )
    return f'<div class="cards">{cards}</div>'


def _table(headers: list[str], rows: list[list[str]], empty: str = "Sin datos.") -> str:
    if not rows:
        return f'<p class="sub">{_e(empty)}</p>'
    head = "".join(f"<th>{_e(header)}</th>" for header in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _summary_card(summary: dict[str, Any] | None) -> str:
    if not summary or not summary.get("texto"):
        return ""
    source = str(summary.get("fuente") or "plantilla")
    source_label = "Gemini" if source == "gemini" else "Plantilla"
    source_css = "gemini" if source == "gemini" else "plantilla"
    valid = "validado" if summary.get("validado") else "sin validar"
    return (
        '<section class="card summary-card"><div class="section-head"><div><h2>Resumen de la semana</h2>'
        f'<div class="sub">{_e(valid)} contra el input del snapshot</div></div>'
        f'<span class="pill {source_css}">{_e(source_label)}</span></div>'
        f'<p>{_e(summary["texto"])}</p></section>'
    )


def _shell(page: str, content: str, latest_week: date | None, page_subtitle: str) -> str:
    title, _ = PAGES[page]
    nav_items = []
    for key, (label, href) in PAGES.items():
        active = " active" if key == page else ""
        nav_items.append(f'<a class="{active.strip()}" href="{href}">{_e(label)}</a>')
    nav = "".join(nav_items)
    week = f"Semana del {latest_week.strftime('%d-%m-%Y')}" if latest_week else "Sin semana"
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)} · Price Intelligence de la Canasta</title>
<style>{CSS}</style>
</head>
<body>
<header class="top"><div class="wrap">
<div class="topline"><div><div class="brand">Price Intelligence de la Canasta</div>
<div class="meta">{_e(week)}</div></div><a class="api-link" href="/docs">API docs ↗</a></div>
<nav class="tabs">{nav}</nav>
</div></header>
<main class="wrap">
<div class="page-head"><h1>{_e(title)}</h1><div class="sub">{_e(page_subtitle)}</div></div>
{content}
</main>
<footer class="wrap">Snapshot local de <code>gold</code> · índice base 2023=100 · datos al
{_e(latest_week.strftime('%d-%m-%Y') if latest_week else 'sin fecha')}</footer>
</body>
</html>"""


def _page_indice(frames: dict[str, pd.DataFrame], summary: dict[str, Any] | None) -> str:
    canasta = frames["canasta"]
    weekly = (
        canasta.groupby(["ambito", "semana_inicio"], as_index=False)
        .agg(indice=("indice", "first"), n_productos=("n_productos", "first"), cobertura=("cobertura_peso_alimentos", "first"))
        .sort_values("semana_inicio")
    )
    latest = weekly.sort_values("semana_inicio").groupby("ambito").tail(1).set_index("ambito")
    national = latest.loc["nacional"] if "nacional" in latest.index else None
    rm = latest.loc["rm"] if "rm" in latest.index else None
    if national is None:
        return '<p class="sub">Sin índice nacional en el snapshot.</p>'

    def change(ambito: str, back: int) -> float | None:
        series = weekly[weekly["ambito"] == ambito].sort_values("semana_inicio")
        if len(series) <= back:
            return None
        previous = float(series.iloc[-1 - back]["indice"])
        return (float(series.iloc[-1]["indice"]) / previous - 1) * 100 if previous else None

    kpis = _kpis(
        [
            ("Índice nacional", _fmt(national["indice"], 2), "Base 2023 = 100"),
            ("Índice RM", _fmt(rm["indice"], 2) if rm is not None else "—", "Región Metropolitana"),
            ("Variación semanal", _fmt_change(change("nacional", 1)), "Nacional"),
            ("Cobertura", _fmt_pct(national["cobertura"]), f"{_fmt_int(national['n_productos'])} productos"),
        ]
    )
    charts = []
    for ambito, title, color in (
        ("nacional", "Índice nacional", INDEX_COLOR),
        ("rm", "Índice Región Metropolitana", "#5b8e7d"),
    ):
        series = weekly[weekly["ambito"] == ambito].sort_values("semana_inicio").copy()
        if series.empty:
            continue
        series["band_low"] = series["indice"].rolling(52, min_periods=1).min()
        series["band_high"] = series["indice"].rolling(52, min_periods=1).max()
        series = series.tail(104)
        chart = _line_chart(
            list(series["semana_inicio"]),
            [{"name": "Índice", "values": series["indice"].tolist(), "color": color}],
            band={"low": series["band_low"].tolist(), "high": series["band_high"].tolist(), "color": color},
        )
        legend = _legend([{"name": "Índice", "color": color}], band_label="Rango móvil 52 semanas")
        charts.append(_chart_card(title, "Últimas 104 semanas", chart, legend))
    grid = f'<div class="grid2">{"".join(charts)}</div>'
    note = (
        '<div class="card"><p class="note">La banda es el mínimo y máximo móvil de las últimas 52 semanas; '
        "es una referencia descriptiva, no un intervalo de confianza. La cobertura es el porcentaje del peso de "
        "la división de alimentos que representan los productos con dato en la semana.</p></div>"
    )
    return kpis + _summary_card(summary) + grid + note


def _page_kvi(frames: dict[str, pd.DataFrame]) -> str:
    canasta = frames["canasta"]
    kvi = frames["kvi"].sort_values("ranking")
    codes = set(kvi["codigo_producto_ipc"])
    subset = canasta[canasta["codigo_producto_ipc"].isin(codes)].copy()
    if subset.empty:
        return '<p class="sub">Sin productos KVI en el snapshot.</p>'
    weekly = subset.groupby(["ambito", "semana_inicio"], as_index=False).agg(
        contribucion=("contribucion", "sum"), peso=("peso", "sum")
    )
    weekly["indice"] = weekly["contribucion"] / weekly["peso"]
    weekly = weekly.sort_values("semana_inicio")
    latest_by_ambito = weekly.groupby("ambito").tail(1).set_index("ambito")
    latest_nacional = latest_by_ambito.loc["nacional"] if "nacional" in latest_by_ambito.index else None
    latest_rm = latest_by_ambito.loc["rm"] if "rm" in latest_by_ambito.index else None
    latest_week = max(canasta["semana_inicio"])
    alerts = frames.get("alertas_semana")
    kvi_alerts = 0
    if alerts is not None and len(alerts):
        latest_alerts = alerts[alerts["semana_inicio"] == latest_week]
        kvi_alerts = int(latest_alerts["es_kvi"].sum()) if "es_kvi" in latest_alerts else 0
    kpis = _kpis(
        [
            ("Subíndice KVI nacional", _fmt(latest_nacional["indice"], 2) if latest_nacional is not None else "—", "20 productos KVI"),
            ("Subíndice KVI RM", _fmt(latest_rm["indice"], 2) if latest_rm is not None else "—", "Región Metropolitana"),
            ("Peso KVI en canasta", _fmt_pct(latest_nacional["peso"]) if latest_nacional is not None else "—", "Peso renormalizado"),
            ("KVIs en top-20", _fmt_int(kvi_alerts), "Alertas de la última semana"),
        ]
    )
    chart = ""
    pivot = weekly.pivot(index="semana_inicio", columns="ambito", values="indice").sort_index().tail(104)
    if not pivot.empty:
        chart_series = []
        for ambito, label, color in (("nacional", "Nacional", KVI_COLOR), ("rm", "RM", "#2a6f97")):
            if ambito in pivot.columns:
                chart_series.append({"name": label, "values": pivot[ambito].tolist(), "color": color})
        chart = _chart_card(
            "Índice KVI",
            "Últimas 104 semanas · pesos renormalizados a los 20 productos KVI",
            _line_chart(list(pivot.index), chart_series),
            _legend(chart_series),
        )
    weeks = sorted(canasta["semana_inicio"].unique())
    previous_week = weeks[-2] if len(weeks) > 1 else None
    latest_nacional_products = canasta[(canasta["semana_inicio"] == latest_week) & (canasta["ambito"] == "nacional")]
    latest_rm_products = canasta[(canasta["semana_inicio"] == latest_week) & (canasta["ambito"] == "rm")]
    previous_nacional_products = (
        canasta[(canasta["semana_inicio"] == previous_week) & (canasta["ambito"] == "nacional")]
        if previous_week
        else canasta.iloc[0:0]
    )
    table = kvi[["ranking", "codigo_producto_ipc", "glosa_producto"]].copy()
    table = table.merge(
        latest_nacional_products[["codigo_producto_ipc", "precio_relativo", "peso"]].rename(
            columns={"precio_relativo": "precio_nac", "peso": "peso"}
        ),
        on="codigo_producto_ipc", how="left"
    )
    table = table.merge(
        latest_rm_products[["codigo_producto_ipc", "precio_relativo"]].rename(columns={"precio_relativo": "precio_rm"}),
        on="codigo_producto_ipc", how="left"
    )
    table = table.merge(
        previous_nacional_products[["codigo_producto_ipc", "precio_relativo"]].rename(columns={"precio_relativo": "precio_prev"}),
        on="codigo_producto_ipc", how="left"
    )
    table["variacion"] = (table["precio_nac"] / table["precio_prev"] - 1) * 100
    rows = []
    for row in table.sort_values("ranking").itertuples():
        rows.append(
            [
                _fmt_int(row.ranking),
                _e(row.glosa_producto),
                _e(row.codigo_producto_ipc),
                _fmt(row.precio_nac * 100, 1),
                _fmt(row.precio_rm * 100, 1),
                _fmt_change(row.variacion),
                _fmt_pct(row.peso),
            ]
        )
    table_html = _table(
        ["#", "Producto KVI", "Código IPC", "Índice nac.", "Índice RM", "Var. semanal", "Peso"],
        rows,
    )
    note = (
        '<div class="card"><p class="note">El subíndice KVI usa solo los productos marcados como KVI y renormaliza '
        "sus pesos de la canasta. Los índices están en base 2023=100. Peso = participación del producto en el peso "
        "total de la canasta de ese ámbito.</p></div>"
    )
    table_section = (
        '<section class="card"><div class="section-head"><div><h2>Productos KVI · última semana</h2>'
        f'<div class="sub">{_e(latest_week.strftime("%d-%m-%Y"))}</div></div></div>'
        f"{table_html}</section>"
    )
    return kpis + chart + table_section + note


def _page_brecha(frames: dict[str, pd.DataFrame], region: str | None) -> str:
    semanal = frames["brecha_semanal"].copy()
    ultima = frames["brecha_ultima"].copy()
    regions = sorted(semanal["region"].dropna().unique().tolist())
    if not regions:
        return '<p class="sub">Sin datos de brecha.</p>'
    region = region or (DEFAULT_REGION if DEFAULT_REGION in regions else regions[0])
    if region not in regions:
        raise ValueError(f"región desconocida: {region}")
    series = semanal[semanal["region"] == region].sort_values("semana_inicio").copy()
    latest = series.iloc[-1]
    kpis = _kpis(
        [
            ("Ratio super / feria", _fmt(latest["ratio_mediana"], 2), "Mediana de la región"),
            (
                "Productos sobre p90",
                _fmt_pct(latest["share_sobre_p90"]),
                f"{_fmt_int(latest['n_sobre_p90'])} de {_fmt_int(latest['n_registros'])}",
            ),
            ("Productos analizados", _fmt_int(latest["n_productos"]), "Productos distintos"),
            ("Semana", latest["semana_inicio"].strftime("%d-%m-%Y"), region),
        ]
    )
    chart_series = series.tail(104)
    date_values = list(chart_series["semana_inicio"])
    ratio_chart = _line_chart(
        date_values,
        [
            {"name": "Ratio mediana", "values": chart_series["ratio_mediana"].tolist(), "color": BREACH_COLOR},
            {"name": "Umbral p90 (mediana)", "values": chart_series["p90_mediana"].tolist(), "color": "#8b6f9e", "dashed": True},
        ],
        y_formatter=lambda value: _fmt(value, 2),
    )
    share_chart = _line_chart(
        date_values,
        [{"name": "Productos sobre p90", "values": (chart_series["share_sobre_p90"] * 100).tolist(), "color": "#2a6f97"}],
        y_formatter=lambda value: _fmt(value, 0) + " %",
        zero_floor=True,
    )
    top = ultima[ultima["region"] == region].sort_values("ratio_sup_feria", ascending=False).head(12)
    rows = [
        [
            _e(row.producto),
            _e(row.unidad),
            _fmt_clp(row.precio_supermercado),
            _fmt_clp(row.precio_feria),
            _fmt(row.ratio_sup_feria, 2),
            _fmt(row.ratio_p90_104s, 2),
            '<span class="pill flag">Sobre p90</span>' if bool(row.brecha_sobre_p90) else "",
        ]
        for row in top.itertuples()
    ]
    table_html = _table(["Producto", "Unidad", "Supermercado", "Feria", "Ratio", "P90", "Estado"], rows)
    options = "".join(
        f'<option value="{_e(item)}"{" selected" if item == region else ""}>{_e(item)}</option>' for item in regions
    )
    form = (
        '<form class="filter" method="get" action="/dashboard/brecha"><label>Región '
        f'<select name="region">{options}</select></label><button type="submit">Ver</button></form>'
    )
    ratio_card = _chart_card(
        "Brecha super / feria",
        "Mediana por semana · últimas 104 semanas",
        ratio_chart,
        _legend([{"name": "Ratio mediana", "color": BREACH_COLOR}, {"name": "Umbral p90", "color": "#8b6f9e"}]),
    )
    share_card = _chart_card(
        "Productos sobre su p90",
        "Porcentaje de productos con ratio sobre el p90 móvil de 104 semanas",
        share_chart,
        _legend([{"name": "Productos sobre p90", "color": "#2a6f97"}]),
    )
    grid = f'<div class="grid2">{ratio_card}{share_card}</div>'
    note = (
        '<div class="card"><p class="note">Ratio = precio de supermercado / precio de feria libre. El umbral p90 es '
        "producto por producto y se calcula con 104 semanas previas. La tabla muestra los 12 productos con mayor ratio "
        "de la región seleccionada.</p></div>"
    )
    table_section = (
        f'<section class="card"><div class="section-head"><div><h2>Mayores brechas · {_e(region)}</h2>'
        '<div class="sub">Última semana</div></div></div>'
        f"{table_html}</section>"
    )
    return form + kpis + grid + table_section + note


def _page_alertas(frames: dict[str, pd.DataFrame]) -> str:
    alerts = frames["alertas_semana"].copy()
    if alerts.empty:
        return '<p class="sub">Sin alertas en el snapshot.</p>'
    alerts = alerts.sort_values("semana_inicio")
    latest_week = alerts["semana_inicio"].max()
    latest = alerts[alerts["semana_inicio"] == latest_week].sort_values("ranking")
    counts = latest["tipo_alerta"].value_counts()
    kpis = _kpis(
        [
            ("Alertas top-20", _fmt_int(len(latest)), latest_week.strftime("%d-%m-%Y")),
            ("Anomalías de precio", _fmt_int(counts.get("anomalia_precio", 0)), "Tipo anomalia_precio"),
            ("Brecha de canal", _fmt_int(counts.get("brecha_canal", 0)), "Tipo brecha_canal"),
            ("KVI en top-20", _fmt_int(int(latest["es_kvi"].sum())), "Productos KVI"),
            ("Mayor severidad", _fmt(latest["severidad"].max(), 2), str(latest.iloc[0]["producto"])),
        ]
    )
    weeks = sorted(alerts["semana_inicio"].unique())[-52:]
    pivot = alerts[alerts["semana_inicio"].isin(weeks)].groupby(["semana_inicio", "tipo_alerta"]).size().unstack(fill_value=0)
    pivot = pivot.reindex(weeks, fill_value=0)
    series = []
    for kind in ("anomalia_precio", "brecha_canal", "desvio_ecm"):
        if kind not in pivot.columns:
            continue
        label, _ = TYPE_META[kind]
        series.append({"name": label, "values": pivot[kind].tolist(), "color": TYPE_COLORS[kind]})
    chart = _chart_card(
        "Alertas top-20 por semana",
        "Últimas 52 semanas",
        _line_chart(list(pivot.index), series, y_formatter=lambda value: _fmt(value, 0), zero_floor=True),
        _legend(series),
    )
    rows = [
        [
            _fmt_int(row.ranking),
            _type_badge(row.tipo_alerta),
            _e(row.producto),
            _e(row.region),
            _e(row.unidad),
            _fmt(row.desvio, 2),
            _fmt(row.severidad, 2),
            _kvi_badge(row.es_kvi),
        ]
        for row in latest.itertuples()
    ]
    table_html = _table(["#", "Tipo", "Producto", "Región", "Unidad", "Desvío", "Severidad", "KVI"], rows)
    note = (
        '<div class="card"><p class="note">El top-20 se ordena por severidad: desvío normalizado × peso IPC × '
        "(1 + KVI_BOOST). Los tipos de alerta tienen escalas comparables a su propio umbral.</p></div>"
    )
    table_section = (
        f'<section class="card"><div class="section-head"><div><h2>Top-20 · {_e(latest_week.strftime("%d-%m-%Y"))}</h2>'
        '<div class="sub">Ordenado por severidad</div></div></div>'
        f"{table_html}</section>"
    )
    return kpis + chart + table_section + note


def render_dashboard(
    page: str,
    frames: dict[str, pd.DataFrame],
    *,
    summary: dict[str, Any] | None = None,
    region: str | None = None,
) -> str:
    if page not in PAGES:
        raise ValueError(f"página desconocida: {page}")
    latest_week = _latest_week(frames)
    if page == "indice":
        content = _page_indice(frames, summary)
        subtitle = "Índice de precios de la canasta de alimentos · nacional y Región Metropolitana"
    elif page == "kvi":
        content = _page_kvi(frames)
        subtitle = "20 productos KVI con subíndice y seguimiento semanal"
    elif page == "brecha":
        content = _page_brecha(frames, region)
        subtitle = "Diferencia entre precio de supermercado y feria libre por producto"
    else:
        content = _page_alertas(frames)
        subtitle = "Top-20 por severidad de la última semana"
    return _shell(page, content, latest_week, subtitle)
