"""The figure reader's world, and the state every read of it needs."""

import pytest

from app.extensions import login_manager
from tests.test_figures._earner import add_earner
from tests.test_figures._records import add_records
from tests.test_figures._world import build_world


@pytest.fixture(autouse=True)
def _forgeable(monkeypatch):
    """Switch strong session protection off, as ``read.py`` does before it signs in."""
    monkeypatch.setattr(login_manager, "session_protection", None)


@pytest.fixture(name="world")
def _world(db, seed_user, seed_periods_today):
    """The small owner every figure of whom is worked by hand."""
    return build_world(db, seed_user, seed_periods_today)


@pytest.fixture(name="records")
def _records(db, seed_user, seed_periods_today, world):
    """The same owner once a loan is paid, an envelope carried and a bank file imported."""
    return add_records(db, seed_user, seed_periods_today, world)


@pytest.fixture(name="earner")
def _earner(db, seed_user, seed_periods_today, world):  # pylint: disable=unused-argument
    """The same owner with an account that earns interest beside the ones that earn none.

    Pylint: ``unused-argument`` -- ``world`` is asked for so its rows are there first.
    """
    return add_earner(db, seed_user, seed_periods_today)


@pytest.fixture(name="periods")
def _periods(seed_periods_today):
    """The ten saved paychecks of ``world``, by payday."""
    return seed_periods_today
