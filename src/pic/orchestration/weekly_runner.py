"""Runner no interactivo del job semanal y publicación del snapshot en Git.

Lo usa el LaunchAgent de macOS (o cualquier cron local). Ejecuta `weekly_refresh` para las particiones
que corresponden al día —la partición del año en curso, más la anterior en las dos primeras semanas de
enero— y, si el snapshot cambió, lo commitea y lo pushea para que Render lo despliegue.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
CHILE = ZoneInfo("America/Santiago")
SNAPSHOT_DIR = "api_snapshot/"


@dataclass(frozen=True)
class YearRun:
    year: str
    success: bool
    elapsed_seconds: float
    failed_steps: tuple[str, ...]


@dataclass(frozen=True)
class GitSnapshotResult:
    status: str
    detail: str = ""
    commit: str | None = None


def years_for_today(today: date | None = None) -> list[str]:
    from pic.orchestration.jobs import years_to_refresh

    return years_to_refresh(today or datetime.now(CHILE).date())


def run_years(job: Any, instance: Any, years: list[str]) -> list[YearRun]:
    results: list[YearRun] = []
    for year in years:
        started = time.monotonic()
        result = job.execute_in_process(instance=instance, partition_key=year, raise_on_error=False)
        elapsed = time.monotonic() - started
        failed = tuple(
            event.step_key or "run"
            for event in result.all_events
            if event.event_type_value in {"STEP_FAILURE", "RUN_FAILURE"}
        )
        results.append(YearRun(year=year, success=bool(result.success), elapsed_seconds=elapsed, failed_steps=failed))
    return results


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=check,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _status_path(line: str) -> str:
    """Extrae la ruta de una línea de `git status --porcelain`."""
    path = line[3:]
    if " -> " in path:
        path = path.split(" -> ", 1)[1]
    return path.strip('"')


def push_snapshot(repo: Path = ROOT, message: str | None = None) -> GitSnapshotResult:
    """Commitea y pushea solo `api_snapshot/` si el repo está en main, limpio y sincronizado.

    Si hay cambios locales fuera del snapshot o commits locales sin pushear, no publica nada: el pipeline
    puede haber corrido bien, pero no conviene mezclar datos automáticos con trabajo manual en curso.
    """
    repo = Path(repo)
    try:
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    except subprocess.CalledProcessError as error:
        return GitSnapshotResult("error", (error.stderr or error.stdout).strip())
    if branch != "main":
        return GitSnapshotResult("omitido_rama", branch)

    status = _git(repo, "status", "--porcelain", "--untracked-files=all").stdout.splitlines()
    snapshot_changes = [line for line in status if _status_path(line).startswith(SNAPSHOT_DIR)]
    if not snapshot_changes:
        return GitSnapshotResult("sin_cambios")

    other_changes = [line for line in status if not _status_path(line).startswith(SNAPSHOT_DIR)]
    if other_changes:
        return GitSnapshotResult("omitido_cambios_locales", "; ".join(_status_path(line) for line in other_changes[:5]))

    ahead = _git(repo, "rev-list", "--count", "origin/main..HEAD", check=False)
    if ahead.returncode != 0:
        return GitSnapshotResult("omitido_sin_origin", (ahead.stderr or ahead.stdout).strip())
    if int(ahead.stdout.strip() or "0") != 0:
        return GitSnapshotResult("omitido_commits_locales", ahead.stdout.strip())

    _git(repo, "add", "-A", "--", "api_snapshot")
    commit_message = message or f"chore(data): snapshot semanal {datetime.now(CHILE).date().isoformat()}"
    commit = _git(repo, "commit", "-m", commit_message, "--", "api_snapshot", check=False)
    if commit.returncode != 0:
        return GitSnapshotResult("error_commit", (commit.stderr or commit.stdout).strip())
    sha = _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    push = _git(repo, "push", check=False)
    if push.returncode != 0:
        # Dejamos los cambios sin commitear para que la próxima corrida pueda reintentar el push.
        _git(repo, "reset", "--mixed", "HEAD~1", check=False)
        return GitSnapshotResult("error_push", (push.stderr or push.stdout).strip(), sha)
    return GitSnapshotResult("publicado", commit=sha)
