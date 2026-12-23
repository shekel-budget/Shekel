"""``tests/figures/read.py`` run as the runner will run it: by path, as a child, under production.

The child's clock is frozen at this test's own instant, as the release kit's side probes freeze
theirs (``tools/rehearsal/side/deploy.py``), so the two agree under the calendar sweep.  It
cannot import ``pytest``, which production's packages do not hold.
"""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from tests._repo_root import REPO_ROOT
from tests.figures.families import FAMILIES
from tests.manual.exit_status import NOTHING_MEASURED
from tests.test_scripts._production_child import production_env

#: Freeze the clock, refuse ``pytest``, then run the script as ``python read.py OUT`` has it.
_CHILD = """
import datetime, runpy, sys
import time_machine
instant, *sys.argv = sys.argv[1:]
sys.modules["pytest"] = None
with time_machine.travel(datetime.datetime.fromisoformat(instant), tick=False):
    runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _read(db, written):
    """Run the reader on this test's database, writing *written*; the finished process."""
    return subprocess.run(
        [
            sys.executable, "-c", _CHILD, datetime.now(timezone.utc).isoformat(),
            str(REPO_ROOT / "tests" / "figures" / "read.py"), str(written),
        ],
        env=production_env(db.engine.url.render_as_string(hide_password=False)),
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=40, check=False,
    )


@pytest.mark.usefixtures("records")
def test_it_writes_every_family_by_name(db, world, tmp_path):
    """Exit 0, and the file holds each family; checking ends at 610.00, worked in ``World``."""
    written = tmp_path / "figures.json"
    done = _read(db, written)
    assert done.returncode == 0, done.stderr
    figures = json.loads(written.read_text(encoding="utf-8"))
    assert {name.partition("/")[0] for name in figures} == {"owner", *FAMILIES}
    last = world.last_day + timedelta(days=366)
    assert figures[f"balance/{world.checking}/{last}"] == "610.00"


@pytest.mark.usefixtures("bare_user")
def test_a_run_that_measured_nothing_exits_two_and_writes_no_file(db, tmp_path):
    """No user holds a scenario: the reason on stderr, and no part of a file."""
    written = tmp_path / "figures.json"
    done = _read(db, written)
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert "NothingMeasured: no user holds a scenario" in done.stderr
    assert not written.exists()
