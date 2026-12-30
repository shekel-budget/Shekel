"""The figure reader's world, and the state every read of it needs."""

import json
from collections.abc import Callable

import pytest

from app.extensions import login_manager
from tests.test_figures._earner import add_earner
from tests.test_figures._expecting import expect
from tests.test_figures._records import add_records
from tests.test_figures._world import build_world


@pytest.fixture(autouse=True)
def _forgeable(monkeypatch):
    """Switch strong session protection off, as ``read.py`` does before it signs in."""
    monkeypatch.setattr(login_manager, "session_protection", None)


@pytest.fixture(name="world")
def _world(seed_user, seed_periods_today):
    """The small owner every figure of whom is worked by hand."""
    return build_world(seed_user, seed_periods_today)


@pytest.fixture(name="records")
def _records(seed_user, seed_periods_today, world):
    """The same owner once a loan is paid, an envelope carried and a bank file imported."""
    return add_records(seed_user, seed_periods_today, world)


@pytest.fixture(name="earner")
def _earner(request, seed_user, seed_periods_today):
    """The same owner with an account that earns interest beside the ones that earn none.

    ``world`` is asked for so its rows are there first.
    """
    request.getfixturevalue("world")
    return add_earner(seed_user, seed_periods_today)


@pytest.fixture(name="becomes")
def _becomes(tmp_path) -> "Callable[..., dict[str, str]]":
    """Ask one step's module what a reading becomes, a balance beside it that must stay."""
    def ask(module, figures):
        done, written = expect(
            tmp_path, module.read_text(encoding="utf-8"), {**figures, "balance/1/x": "500.00"},
        )
        assert done.returncode == 0, done.stderr
        said = json.loads(written.read_text(encoding="utf-8"))
        assert said.pop("balance/1/x") == "500.00"
        return said
    return ask


@pytest.fixture(name="periods")
def _periods(seed_periods_today):
    """The ten saved paychecks of ``world``, by payday."""
    return seed_periods_today
