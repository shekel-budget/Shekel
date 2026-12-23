"""What install.sh puts on the host, against the files in this folder.

The install itself needs root and systemd, so it is checked on the host (README.md, "Check it").
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[1]
SCRIPT = (HERE / "install.sh").read_text(encoding="utf-8")


def listed(name: str) -> set[str]:
    """The words of install.sh's ``readonly NAME=(...)``."""
    return set(re.search(rf"^readonly {name}=\(([^)]*)\)", SCRIPT, re.MULTILINE)[1].split())


def test_every_unit_here_is_installed() -> None:
    """A unit added to this folder and not to the list would never reach the host."""
    assert listed("UNITS") == {path.name for pattern in ("*.service", "*.timer")
                               for path in HERE.glob(pattern)}


def test_apply_starts_the_weekly_timers_and_not_the_daily_one() -> None:
    """The daily queue fails each day on Gitea 28.4.0, whose merge queue does not exist, so it is
    turned on by hand once one does (step#4381)."""
    assert listed("STARTED") == {"shekel-update-renovate.timer", "shekel-update-prepare.timer"}


def test_the_alert_runs_from_its_installed_files_alone(tmp_path: Path) -> None:
    """In a folder holding what install.sh lists and nothing else, as on a host where no run has
    ever succeeded, the alert tells the plan of the failure: a file it loads and the list lacks
    would stop it (ruling#5159).  ``quill`` here keeps what it was handed."""
    for name in listed("ALERT"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(CHECKOUT / name, tmp_path / name)
    client = tmp_path / "bin" / "quill"
    client.parent.mkdir()
    client.write_text(f"#!/bin/sh\ncat >'{tmp_path}/told'\necho filed\n", encoding="utf-8")
    client.chmod(0o755)
    done = subprocess.run(
        [sys.executable, "-S", "-m", "tools.update.host_alert", "update"], cwd=tmp_path,
        env={"PATH": f"{client.parent}:/usr/bin:/bin", "MONITOR_UNIT": "one.service",
             "MONITOR_INVOCATION_ID": "a1", "MONITOR_SERVICE_RESULT": "exit-code"},
        capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    told = json.loads((tmp_path / "told").read_text(encoding="utf-8"))
    assert told["kind"] == "failed"
    assert "`one.service` ended with the result `exit-code`" in told["body"]
