"""The fixtures every part of this package shares: the module-level fixtures of
``tests/test_adversarial/test_hostile_qa.py``, moved verbatim by ``tools/split``.  A fixture
here reaches exactly the tests that module held, at the scope it declared.
"""

from datetime import date

import pytest

from tests._test_helpers import freeze_today


@pytest.fixture(autouse=True)
def _freeze_today_inside_seed_range(monkeypatch):
    """Freeze today to date(2026, 3, 20) so seed_periods tests pass past 2026-05-22.

    Adversarial tests use seed_periods (calendar-anchored Jan-May 2026)
    and exercise route handlers that ask which paycheck contains today.
    Freezing today inside the seed range keeps those routes returning
    populated grid HTML regardless of wall-clock date, so input-
    validation assertions ("/grid?periods=10000 still renders") stay
    meaningful.
    """
    freeze_today(monkeypatch, date(2026, 3, 20))
