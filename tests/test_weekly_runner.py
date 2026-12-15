import subprocess
from datetime import date

from pic.orchestration.weekly_runner import push_snapshot, run_years, years_for_today


class _Event:
    def __init__(self, kind, step_key=None):
        self.event_type_value = kind
        self.step_key = step_key


class _Result:
    def __init__(self, success, events=()):
        self.success = success
        self.all_events = list(events)


class _Job:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def execute_in_process(self, instance, partition_key, raise_on_error):
        self.calls.append((instance, partition_key, raise_on_error))
        return self.results.pop(0)


def test_years_for_today_reuses_the_schedule_rule():
    assert years_for_today(date(2026, 11, 30)) == ["2026"]
    assert years_for_today(date(2027, 1, 11)) == ["2026", "2027"]


def test_run_years_executes_the_requested_partitions_and_reports_failures():
    job = _Job(
        [
            _Result(True),
            _Result(False, [_Event("STEP_FAILURE", "paso_x"), _Event("RUN_FAILURE")]),
        ]
    )

    results = run_years(job, "instance", ["2026", "2025"])

    assert job.calls == [("instance", "2026", False), ("instance", "2025", False)]
    assert [result.year for result in results] == ["2026", "2025"]
    assert results[0].success
    assert not results[1].success
    assert results[1].failed_steps == ("paso_x", "run")


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _repo(tmp_path):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True, text=True)
    _git(tmp_path, "clone", str(remote), str(work))
    _git(work, "checkout", "-b", "main")
    (work / "api_snapshot").mkdir()
    (work / "api_snapshot" / "forecast.parquet").write_bytes(b"old")
    (work / "README.md").write_text("base\n", encoding="utf-8")
    _git(work, "config", "user.email", "test@example.com")
    _git(work, "config", "user.name", "Test")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "init")
    _git(work, "push", "-u", "origin", "main")
    return work, remote


def test_push_snapshot_commits_and_pushes_only_the_snapshot(tmp_path):
    work, remote = _repo(tmp_path)
    (work / "api_snapshot" / "forecast.parquet").write_bytes(b"new")

    result = push_snapshot(work, "snapshot test")

    assert result.status == "publicado"
    assert result.commit
    content = subprocess.run(
        ["git", "--git-dir", str(remote), "show", "main:api_snapshot/forecast.parquet"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert content == "new"


def test_push_snapshot_skips_without_snapshot_changes(tmp_path):
    work, _ = _repo(tmp_path)

    assert push_snapshot(work).status == "sin_cambios"


def test_push_snapshot_skips_when_other_local_changes_exist(tmp_path):
    work, _ = _repo(tmp_path)
    (work / "api_snapshot" / "forecast.parquet").write_bytes(b"new")
    (work / "README.md").write_text("cambio local\n", encoding="utf-8")
    before = _git(work, "rev-parse", "HEAD").stdout

    result = push_snapshot(work)

    assert result.status == "omitido_cambios_locales"
    assert _git(work, "rev-parse", "HEAD").stdout == before


def test_push_snapshot_skips_off_main(tmp_path):
    work, _ = _repo(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "api_snapshot" / "forecast.parquet").write_bytes(b"new")

    assert push_snapshot(work).status == "omitido_rama"


def test_push_snapshot_skips_when_local_commits_are_unpushed(tmp_path):
    work, _ = _repo(tmp_path)
    (work / "README.md").write_text("commit local\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "local")
    (work / "api_snapshot" / "forecast.parquet").write_bytes(b"new")

    assert push_snapshot(work).status == "omitido_commits_locales"
