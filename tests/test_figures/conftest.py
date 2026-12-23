"""The figure reader's world, and the state every read of it needs."""

import pytest

from app.extensions import login_manager
from tests.test_figures._world import build_world


@pytest.fixture(autouse=True)
def _forgeable(monkeypatch):
    """Switch strong session protection off, as ``read.py`` does before it signs in."""
    monkeypatch.setattr(login_manager, "session_protection", None)


@pytest.fixture(name="world")
def _world(db, seed_user, seed_periods_today):
    """The small owner every figure of whom is worked by hand."""
    return build_world(db, seed_user, seed_periods_today)
