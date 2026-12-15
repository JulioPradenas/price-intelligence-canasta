import plistlib
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "setup_bq_sandbox.sh"


def test_sandbox_script_has_valid_bash_syntax():
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_sandbox_script_fails_without_gcp_project():
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})

    assert result.returncode != 0
    assert "Define GCP_PROJECT en .env" in result.stderr


def test_sandbox_script_uses_expiration_below_sandbox_limit():
    # El sandbox borra tablas a los 60 días; la expiración explícita debe ser menor.
    assert "55 * 24 * 3600" in SCRIPT.read_text()


def test_sandbox_script_avoids_commands_denied_by_project_policy():
    # .claude/settings.json prohíbe gcloud billing y gcloud services enable; el script no debe saltarse esa política.
    text = SCRIPT.read_text()

    assert "gcloud billing" not in text
    assert "gcloud services enable" not in text


LAUNCHD_TEMPLATE = Path(__file__).parents[1] / "deploy" / "launchd" / "com.priceintelligence.canasta.weekly.plist.template"
WEEKLY_SCRIPT = Path(__file__).parents[1] / "scripts" / "run_weekly_refresh.py"


def test_launchd_template_schedules_monday_at_nine():
    template = LAUNCHD_TEMPLATE.read_text().replace("__REPO_ROOT__", "/tmp/pic")
    plist = plistlib.loads(template.encode())

    assert plist["Label"] == "com.priceintelligence.canasta.weekly"
    assert plist["StartCalendarInterval"] == {"Weekday": 1, "Hour": 9, "Minute": 0}
    assert plist["ProgramArguments"] == [
        "/tmp/pic/.venv/bin/python",
        "/tmp/pic/scripts/run_weekly_refresh.py",
    ]
    assert plist["WorkingDirectory"] == "/tmp/pic"
    assert not plist["RunAtLoad"]


def test_launchd_installers_have_valid_bash_syntax():
    for name in ("install_weekly_launchd.sh", "uninstall_weekly_launchd.sh"):
        result = subprocess.run(
            ["bash", "-n", str(Path(__file__).parents[1] / "scripts" / name)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr


def test_launchd_installer_uses_bootstrap_and_uninstaller_uses_bootout():
    installer = (Path(__file__).parents[1] / "scripts" / "install_weekly_launchd.sh").read_text()
    uninstaller = (Path(__file__).parents[1] / "scripts" / "uninstall_weekly_launchd.sh").read_text()

    assert "launchctl bootstrap" in installer
    assert "plutil -lint" in installer
    assert "launchctl bootout" in uninstaller


def test_weekly_runner_script_dry_run_does_not_run_the_job():
    result = subprocess.run(
        [sys.executable, str(WEEKLY_SCRIPT), "--dry-run"],
        cwd=Path(__file__).parents[1],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "weekly_refresh: particiones" in result.stdout
    assert "dry-run" in result.stdout
