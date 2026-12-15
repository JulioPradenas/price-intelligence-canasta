"""Genera `api_snapshot/resumen_semanal.json` (Gemini si hay GEMINI_API_KEY; plantilla si no)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from pic.publish.snapshot import DEFAULT_SNAPSHOT_DIR
from pic.summary.weekly import DEFAULT_MODEL, write_summary

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    load_dotenv(ROOT / ".env")
    result = write_summary(
        DEFAULT_SNAPSHOT_DIR,
        api_key=os.environ.get("GEMINI_API_KEY") or None,
        model=os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
    )
    print(f"resumen semanal {result.semana_inicio}: fuente={result.fuente} validado={result.validado}")
    if result.motivo:
        print(f"motivo: {result.motivo}")
    print(result.texto)


if __name__ == "__main__":
    main()
