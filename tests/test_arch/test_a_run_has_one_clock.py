"""Every program of a run reads one clock, and by it today is the day the run was given.

``scripts/moved_clock.c`` is that clock where the run names a day (``SHEKEL_FAKE_TODAY``), and
the machine's own where it names none.  A run with two is how tests of code that is right came
to fail in the calendar sweep every week (step#7430).
"""
import os
import subprocess
from datetime import UTC, datetime

from app.extensions import db
from app.utils.dates import display_today

# Two clocks of one run differ by the time the readings take; a day named is hours away or more.
_APART_SECONDS = 60


def test_python_postgres_and_a_child_read_one_clock():
    """This process, a program it starts and PostgreSQL tell the same time."""
    here = datetime.now(UTC).timestamp()
    child = int(subprocess.run(("date", "+%s"), check=True, capture_output=True).stdout)
    server = db.session.execute(db.text("SELECT clock_timestamp()")).scalar_one().timestamp()

    assert abs(child - here) < _APART_SECONDS
    assert abs(server - here) < _APART_SECONDS


def test_today_is_the_day_the_run_was_given():
    """The owner's today is ``SHEKEL_FAKE_TODAY`` where the run names one."""
    today = display_today().isoformat()
    assert today == (os.environ.get("SHEKEL_FAKE_TODAY") or today)
