"""What install.sh puts on the host, against the files in this folder.

The install itself needs root and systemd, so it is checked on the host (README.md, "Check it").
"""

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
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
    turned on by hand once one does (plan#4381)."""
    assert listed("STARTED") == {"shekel-update-renovate.timer", "shekel-update-prepare.timer"}
