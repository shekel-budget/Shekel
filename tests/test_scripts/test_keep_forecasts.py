"""The nightly writing down of what is shown ahead: ``scripts/keep_forecasts.py``, step#7101.

What is written, and when one is due, is ``tests/test_services/test_forecast_keeping.py``'s.
Here: which owners are asked, that the run is committed, that a second one adds nothing, and that
it holds each owner's write lock from before it reads.
"""

from datetime import date

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.kept_forecast import KeptForecast
from app.services.forecast_keeping import keep_forecasts_due
from scripts import keep_forecasts
from tests._empty import EMPTY_LIST
from tests._test_helpers import freeze_today

#: The day after ``seed_periods``' second payday, January 16.
_DAY_AFTER_A_PAYDAY = date(2026, 1, 17)


def _run():
    """What a run writes, by ``(account, day)``, once anything it left uncommitted is undone."""
    kept = [(one.account_id, one.kept_on) for one in
            keep_forecasts.keep_every_owners(db.session)]
    db.session.rollback()
    return kept


def _stored():
    """Every forecast stored, by ``(account, day)``."""
    return sorted(db.session.query(KeptForecast.account_id, KeptForecast.kept_on))


@pytest.mark.usefixtures("seed_periods", "seed_second_periods", "seed_companion")
def test_each_owner_s_is_written_once_and_saved(monkeypatch, seed_user, seed_second_user):
    """Both owners' checking on January 17, a companion's nothing, and nothing the second time."""
    freeze_today(monkeypatch, _DAY_AFTER_A_PAYDAY)
    due = [(owner["account"].id, _DAY_AFTER_A_PAYDAY) for owner in (seed_user, seed_second_user)]
    db.session.commit()

    assert _run() == due
    assert _stored() == sorted(due)
    assert _run() == EMPTY_LIST
    assert _stored() == sorted(due)


@pytest.mark.usefixtures("seed_periods")
def test_it_holds_each_owner_s_write_lock_as_it_reads(monkeypatch, seed_user):
    """A save by any owner waits: the run holds the lock of each before the first plan is read."""
    freeze_today(monkeypatch, _DAY_AFTER_A_PAYDAY)
    owner_id = seed_user["user"].id
    db.session.commit()
    held = []

    def keep(ctx, settings):
        """The service's own, once the locks this connection holds are noted."""
        held.extend(db.session.execute(text(
            "SELECT objid FROM pg_locks WHERE locktype = 'advisory' AND granted "
            "AND pid = pg_backend_pid()"
        )).scalars())
        return keep_forecasts_due(ctx, settings)

    monkeypatch.setattr(keep_forecasts, "keep_forecasts_due", keep)

    keep_forecasts.keep_every_owners(db.session)

    assert held == [owner_id]
