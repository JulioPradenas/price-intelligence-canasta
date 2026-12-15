"""Resumen semanal con Gemini, validación numérica y fallback determinista.

El input es el JSON que arma `pic.summary.input` (índice de canasta + top-20 de alertas). El prompt
restringe al modelo a citar solo números presentes en ese JSON. La respuesta se valida con una
comparación numérica; si Gemini falla, no hay API key o inventa un número, se usa una plantilla que
también pasa la validación. El pipeline nunca se cae por el resumen.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests

from pic.publish.snapshot import DEFAULT_SNAPSHOT_DIR
from pic.summary.input import build_weekly_input

DEFAULT_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta"
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass(frozen=True)
class SummaryResult:
    semana_inicio: str
    texto: str
    fuente: str
    validado: bool
    numeros_invalidos: tuple[str, ...] = ()
    motivo: str | None = None


def _normalize_number(token: str) -> str:
    if "." in token and "," in token:
        token = token.replace(".", "").replace(",", ".")
    else:
        token = token.replace(",", ".")
    try:
        number = Decimal(token)
    except InvalidOperation:
        return token
    normalized = format(number.normalize(), "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


def _collect_numbers(value: object, allowed: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _collect_numbers(str(key), allowed)
            _collect_numbers(item, allowed)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_numbers(item, allowed)
    elif isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        allowed.add(_normalize_number(str(value)))
    elif isinstance(value, str):
        allowed.update(_normalize_number(match.group()) for match in NUMBER_RE.finditer(value))


def validate_summary(text: str, input_data: dict) -> list[str]:
    """Devuelve los números del texto que no aparecen en el input (normalizando coma/punto)."""
    allowed: set[str] = set()
    _collect_numbers(input_data, allowed)
    used = {_normalize_number(match.group()) for match in NUMBER_RE.finditer(text)}
    return sorted(used - allowed)


def _fmt2(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def template_summary(input_data: dict) -> str:
    nacional = input_data["indice"]["nacional"]
    rm = input_data["indice"]["rm"]
    alerts = input_data["alertas_top20"]
    parts = [
        f"En la semana del {input_data['semana_inicio']}, el índice de canasta nacional se ubicó en "
        f"{_fmt2(nacional['indice'])} y el de la Región Metropolitana en {_fmt2(rm['indice'])}.",
        f"La cobertura alcanzó {_fmt2(nacional['cobertura_pct'])} % del peso de alimentos, con "
        f"{nacional['n_productos']} productos.",
    ]
    if alerts:
        top = alerts[0]
        parts.append(
            f"La alerta de mayor severidad fue {top['producto']} ({top['tipo_alerta']}), con severidad "
            f"{_fmt2(top['severidad'])}."
        )
    else:
        parts.append("No hubo alertas en el top-20.")
    return " ".join(parts)


def build_prompt(input_data: dict) -> str:
    encoded = json.dumps(input_data, ensure_ascii=False, indent=2)
    return (
        "Sos un analista de precios de alimentos en Chile. Escribí un resumen semanal en español, en 3 a "
        "5 oraciones, usando solo la información del siguiente JSON.\n\n"
        "Reglas:\n"
        "- Citá únicamente números que aparezcan en el JSON. No calcules, no redondees y no inventes cifras.\n"
        "- Podés escribir los decimales con coma o con punto, pero el valor debe coincidir con el JSON.\n"
        "- Mencioná la semana, los índices nacional y de la Región Metropolitana, la cobertura y dos o tres "
        "alertas del top-20.\n"
        "- No agregues información externa, recomendaciones ni markdown.\n\n"
        f"JSON:\n{encoded}"
    )


def _clean_text(text: str) -> str:
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.strip("`")
        lines = text.splitlines()
        if lines and lines[0].strip().lower() in {"markdown", "text"}:
            lines = lines[1:]
        text = "\n".join(lines).strip()
    return text


def call_gemini(
    prompt: str,
    *,
    api_key: str,
    model: str = DEFAULT_MODEL,
    timeout: float = 30,
    session: object | None = None,
) -> str:
    http = session or requests
    response = http.post(
        f"{GEMINI_API_URL}/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 512},
        },
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    try:
        return _clean_text(payload["candidates"][0]["content"]["parts"][0]["text"])
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("respuesta de Gemini sin texto") from error


def generate_summary(
    input_data: dict,
    *,
    api_key: str | None = None,
    model: str | None = None,
    client: Callable[[str], str] | None = None,
    timeout: float = 30,
) -> SummaryResult:
    fallback = template_summary(input_data)
    fallback_invalid = validate_summary(fallback, input_data)
    if fallback_invalid:
        raise AssertionError(f"la plantilla cita números fuera del input: {fallback_invalid}")

    if client is None and not api_key:
        return SummaryResult(
            semana_inicio=input_data["semana_inicio"],
            texto=fallback,
            fuente="plantilla",
            validado=True,
            motivo="GEMINI_API_KEY no configurada",
        )

    try:
        candidate = client(build_prompt(input_data)) if client else call_gemini(
            build_prompt(input_data), api_key=api_key or "", model=model or DEFAULT_MODEL, timeout=timeout
        )
    except Exception as error:  # el resumen es opcional: cualquier falla de Gemini no tumba el pipeline
        return SummaryResult(
            semana_inicio=input_data["semana_inicio"],
            texto=fallback,
            fuente="plantilla",
            validado=True,
            motivo=f"Gemini no disponible: {error}",
        )

    candidate = candidate.strip()
    if not candidate:
        return SummaryResult(
            semana_inicio=input_data["semana_inicio"],
            texto=fallback,
            fuente="plantilla",
            validado=True,
            motivo="Gemini devolvió un texto vacío",
        )
    invalid = validate_summary(candidate, input_data)
    if invalid:
        return SummaryResult(
            semana_inicio=input_data["semana_inicio"],
            texto=fallback,
            fuente="plantilla",
            validado=True,
            numeros_invalidos=tuple(invalid),
            motivo=f"Gemini citó números fuera del input: {', '.join(invalid)}",
        )
    return SummaryResult(
        semana_inicio=input_data["semana_inicio"],
        texto=candidate,
        fuente="gemini",
        validado=True,
    )


def write_summary(
    snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR,
    *,
    api_key: str | None = None,
    model: str | None = None,
    client: Callable[[str], str] | None = None,
    timeout: float = 30,
) -> SummaryResult:
    snapshot_dir = Path(snapshot_dir)
    input_data = build_weekly_input(snapshot_dir)
    result = generate_summary(input_data, api_key=api_key, model=model, client=client, timeout=timeout)
    payload = {
        "semana_inicio": result.semana_inicio,
        "texto": result.texto,
        "fuente": result.fuente,
        "validado": result.validado,
        "numeros_invalidos": list(result.numeros_invalidos),
        "motivo": result.motivo,
        "generado_en": datetime.now(UTC).isoformat(timespec="seconds"),
        "input": input_data,
    }
    (snapshot_dir / "resumen_semanal.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result
