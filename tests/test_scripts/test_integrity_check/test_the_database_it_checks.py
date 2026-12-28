"""Tests for the database ``scripts/integrity_check.py`` checks, run as an operator runs it.

Production's containers name the app's own database in ``DATABASE_URL_APP``, which a production
app reads before ``DATABASE_URL``.  So an option that only set ``DATABASE_URL`` would check the
live database there, whatever database it was given.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests._production_child import production_env

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO_ROOT / "scripts" / "integrity_check.py"

#: An address nothing answers: port 1 of this machine.
_NOTHING_THERE = "postgresql://nobody@127.0.0.1:1/nothing"


@pytest.mark.parametrize(
    ("given", "exit_code"),
    [(True, 0), (False, 3)],
    ids=["the-one-given", "else-the-environments"],
)
def test_the_database_given_is_checked_whatever_the_environment_names(db, given, exit_code):
    """With both variables naming a dead address, the database given is checked, and passes.

    Without the option the same environment's address is the one tried, so the check cannot
    run and exits 3: the control that the dead address is what the option overrides.
    """
    this_database = db.engine.url.render_as_string(hide_password=False)

    done = subprocess.run(
        [
            sys.executable, str(_SCRIPT),
            *(["--database-url", this_database] if given else []),
        ],
        env=production_env(_NOTHING_THERE) | {"DATABASE_URL_APP": _NOTHING_THERE},
        cwd=_REPO_ROOT, capture_output=True, text=True, timeout=60, check=False,
    )

    assert done.returncode == exit_code, done.stderr
