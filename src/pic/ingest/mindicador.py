import csv
import time
from pathlib import Path

import requests

MINDICADOR_BASE = "https://mindicador.cl/api"
INDICATORS = ("dolar", "uf", "ipc")
COLUMNS = ("codigo", "fecha", "valor")
DEFAULT_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 20
RETRYABLE_STATUS = {429, 502, 503, 504}


class MindicadorError(RuntimeError):
    pass


def fetch_year(
    indicator: str,
    year: int,
    base_url: str = MINDICADOR_BASE,
    session: requests.Session | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    attempts: int = DEFAULT_ATTEMPTS,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
) -> list[dict[str, str]]:
    http = session or requests
    response = None
    for attempt in range(1, attempts + 1):
        try:
            response = http.get(f"{base_url}/{indicator}/{year}", timeout=timeout)
        except requests.RequestException as error:
            if attempt < attempts:
                time.sleep(backoff_seconds * attempt)
                continue
            raise MindicadorError(f"No se pudo consultar {indicator}/{year} tras {attempts} intentos: {error}") from error
        if response.ok:
            break
        if response.status_code in RETRYABLE_STATUS and attempt < attempts:
            time.sleep(backoff_seconds * attempt)
            continue
        raise MindicadorError(f"HTTP {response.status_code} en {indicator}/{year}")
    if response is None or not response.ok:
        raise MindicadorError(f"No se pudo consultar {indicator}/{year}")
    payload = response.json()
    if "serie" not in payload:
        raise MindicadorError(f"Respuesta sin 'serie' para {indicator}/{year}: {str(payload)[:200]}")
    return [{"codigo": indicator, "fecha": row["fecha"][:10], "valor": str(row["valor"])} for row in payload["serie"]]


def write_year_csv(
    year: int,
    dest_dir: Path,
    indicators: tuple[str, ...] = INDICATORS,
    base_url: str = MINDICADOR_BASE,
    session: requests.Session | None = None,
) -> Path:
    rows = [row for indicator in indicators for row in fetch_year(indicator, year, base_url, session)]
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"mindicador_{year}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path
