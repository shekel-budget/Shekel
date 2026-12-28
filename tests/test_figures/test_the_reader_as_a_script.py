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

from app.utils.dates import display_today
from tests._production_child import production_env
from tests._repo_root import REPO_ROOT
from tests._test_helpers import enable_mfa, rebuild_calendar
from tests.figures.families import FAMILIES
from tools.ci.exit_status import NOTHING_MEASURED

#: Every family but two, by the run that reads it: the long ones apart, so that none nears the
#: suite's time limit.  The past days and the pages have a test each, of an owner with two
#: paychecks: both read everything there is for every day or page they hold.
_LONG = ("balance", "spending")
_RUNS = (_LONG, tuple(word for word in FAMILIES if word not in ("page", "past", *_LONG)))

#: Freeze the clock, refuse ``pytest``, then run the script as ``python read.py OUT`` has it.
_CHILD = """
import datetime, runpy, sys
import time_machine
instant, *sys.argv = sys.argv[1:]
sys.modules["pytest"] = None
with time_machine.travel(datetime.datetime.fromisoformat(instant), tick=False):
    runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _read(db, written, *words):
    """Run the reader on this test's database, writing *written*; the finished process.

    *words* are the families it is asked for, every one when there is none.
    """
    return subprocess.run(
        [
            sys.executable, "-c", _CHILD, datetime.now(timezone.utc).isoformat(),
            str(REPO_ROOT / "tests" / "figures" / "read.py"), str(written), *words,
        ],
        env=production_env(db.engine.url.render_as_string(hide_password=False)),
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=40, check=False,
    )


@pytest.mark.usefixtures("records")
@pytest.mark.parametrize("words", _RUNS, ids=" ".join)
def test_it_writes_the_families_it_is_asked_for(db, tmp_path, words):
    """Exit 0, and the file holds each: over the runs, every family but two.

    ``test_it_writes_what_each_past_day_said`` and
    ``test_a_companions_page_is_asked_for_as_the_companion`` read those.
    """
    written = tmp_path / "figures.json"
    done = _read(db, written, *words)
    assert done.returncode == 0, done.stderr
    figures = json.loads(written.read_text(encoding="utf-8"))
    assert {name.partition("/")[0] for name in figures} == {"owner", *words}


def test_it_writes_what_each_past_day_said(db, seed_user, tmp_path):
    """The one paycheck that is over: its 14 days, the first and the last among them.

    ``TestPastDays`` holds what each day says, and that every account is asked on every one.
    """
    today = display_today()
    rebuild_calendar(seed_user["user"].id, today - timedelta(days=14), 2, 14)
    db.session.commit()
    written = tmp_path / "figures.json"
    done = _read(db, written, "past")
    assert done.returncode == 0, done.stderr
    figures = json.loads(written.read_text(encoding="utf-8"))
    account = seed_user["account"].id
    assert {name.rpartition("/")[0] for name in figures if name.startswith("past/")} == {
        f"past/{account}/{today - timedelta(days=ago)}" for ago in range(1, 15)}
    assert {name.partition("/")[0] for name in figures} == {"owner", "past"}


def test_it_writes_what_was_read(db, world, tmp_path):
    """Checking ends at 610.00, worked in ``World``."""
    written = tmp_path / "figures.json"
    done = _read(db, written, "balance")
    assert done.returncode == 0, done.stderr
    figures = json.loads(written.read_text(encoding="utf-8"))
    last = world.last_day + timedelta(days=366)
    assert figures[f"balance/{world.checking}/{last}"] == "610.00"


@pytest.mark.usefixtures("world")
def test_asked_for_all_but_some_it_reads_every_other_family(db, tmp_path):
    """Every family but those named: what one run leaves, another reads.

    The long ones are among those left, so that this is not the longest run of all.
    """
    written = tmp_path / "figures.json"
    left_out = ["page", "past", *_LONG, "card", "loan", "bank", "outstanding"]
    done = _read(db, written, "--but", *left_out)
    assert done.returncode == 0, done.stderr
    figures = json.loads(written.read_text(encoding="utf-8"))
    assert {name.partition("/")[0] for name in figures} == {
        "owner", *(word for word in FAMILIES if word not in left_out)}


@pytest.mark.usefixtures("world")
def test_asked_for_none_it_reads_every_family(db, tmp_path):
    """No loan is paid in ``World``, so it ends at the eighth family, having read seven."""
    done = _read(db, tmp_path / "figures.json")
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert "NothingMeasured: the family loan found no figure" in done.stderr


def test_a_companions_page_is_asked_for_as_the_companion(
    db, seed_user, seed_companion, tmp_path,
):
    """Theirs opens, and says nothing: no plan is shared with them.

    Read as the owner, whose requests came before, it would send them to the grid.  Only a run
    of its own shows this: the suite's client gives each request its own ``g``
    (``tests/_per_request_globals.py``).  Every page of the owner is read, so they have two
    paychecks and no more.
    """
    companion = seed_companion["user"].id
    rebuild_calendar(seed_user["user"].id, display_today(), 2, 14)
    enable_mfa(db.session, companion)
    written = tmp_path / "figures.json"
    done = _read(db, written, "page")
    assert done.returncode == 0, done.stderr
    figures = json.loads(written.read_text(encoding="utf-8"))
    assert figures[f"page/companion/as-{companion}"] == "no amount"


@pytest.mark.parametrize("words", [
    ("balance", "balances"), ("--but", "balances"), ("--but", *FAMILIES),
], ids=["one it does not know", "all but one it does not know", "all but every one"])
def test_words_it_does_not_take_are_refused(db, tmp_path, words):
    """The words it takes are printed, and nothing is read."""
    done = _read(db, tmp_path / "figures.json", *words)
    assert done.returncode == 1, done.stderr
    assert f"the families: {' '.join(FAMILIES)}" in done.stderr
    assert not (tmp_path / "figures.json").exists()


@pytest.mark.usefixtures("bare_user")
def test_a_run_that_measured_nothing_exits_two_and_writes_no_file(db, tmp_path):
    """No user holds a scenario: the reason on stderr, and no part of a file."""
    written = tmp_path / "figures.json"
    done = _read(db, written)
    assert done.returncode == NOTHING_MEASURED, done.stderr
    assert "NothingMeasured: no user holds a scenario" in done.stderr
    assert not written.exists()
