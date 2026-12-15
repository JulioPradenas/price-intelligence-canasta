"""Ejecuta `weekly_refresh` para las particiones del día y publica el snapshot en Git."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _prepare_environment() -> None:
    from dotenv import load_dotenv

    os.chdir(ROOT)
    load_dotenv(ROOT / ".env")
    os.environ.setdefault("DAGSTER_HOME", str(ROOT / ".dagster_home"))
    Path(os.environ["DAGSTER_HOME"]).mkdir(parents=True, exist_ok=True)
    venv_bin = ROOT / ".venv" / "bin"
    if venv_bin.exists():
        os.environ["PATH"] = f"{venv_bin}:{os.environ.get('PATH', '')}"


def main(argv: list[str] | None = None) -> int:
    _prepare_environment()
    parser = argparse.ArgumentParser(description="Ejecuta weekly_refresh y publica el snapshot en Git.")
    parser.add_argument("--year", action="append", dest="years", help="Partición a ejecutar; repetible.")
    parser.add_argument("--dry-run", action="store_true", help="Muestra particiones y sale sin ejecutar nada.")
    parser.add_argument("--no-push", action="store_true", help="No commitea ni pushea el snapshot.")
    args = parser.parse_args(argv)

    from pic.orchestration.weekly_runner import push_snapshot, run_years, years_for_today

    years = args.years or years_for_today()
    print(f"weekly_refresh: particiones {years}", flush=True)
    if args.dry_run:
        print("dry-run: no ejecuto el job ni publico el snapshot", flush=True)
        return 0

    from dagster import DagsterInstance

    from pic.orchestration.definitions import defs

    job = defs.resolve_job_def("weekly_refresh")
    instance = DagsterInstance.get()
    results = run_years(job, instance, years)
    for result in results:
        print(f"partición {result.year}: success={result.success} elapsed={result.elapsed_seconds:.1f}s", flush=True)
        if result.failed_steps:
            print(f"  pasos fallidos: {', '.join(result.failed_steps)}", flush=True)
    if not all(result.success for result in results):
        return 1

    if args.no_push:
        print("snapshot: push automático desactivado (--no-push)", flush=True)
        return 0
    snapshot = push_snapshot(ROOT)
    detail = f" {snapshot.detail}" if snapshot.detail else ""
    commit = f" commit={snapshot.commit}" if snapshot.commit else ""
    print(f"snapshot: {snapshot.status}{detail}{commit}", flush=True)
    return 1 if snapshot.status.startswith("error") else 0


if __name__ == "__main__":
    sys.exit(main())
