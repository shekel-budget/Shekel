"""
Shekel Budget App -- an item keeps the day it was archived, and only bringing it back clears it

Step#5217, its task#7220 (the card's Decision "The app keeps the day you archived an item").  The
day is the owner's own, whichever button archived the item, and pressing one again does not
move it: a month due from that day until the item is brought back is not owed.
"""

from contextlib import contextmanager
from datetime import date, datetime, timezone

import pytest
import time_machine

from app.extensions import db
from app.models.salary_profile import SalaryProfile
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from tests._seed_owner_fixtures import log_in_seed_user
from tests.test_routes.test_a_line_re_dated import _monthly, _pay, _rows
from tests.test_routes.test_card_row_with_no_date import _held_at

# Pylint: ``shekel-private-module-import`` -- the salary tests' own profile, made as its page
# makes one, so a second copy of it is not kept here.
# pylint: disable=shekel-private-module-import
from tests.test_routes.test_salary._helpers import _create_profile
# pylint: enable=shekel-private-module-import

_MAR_15, _MAR_20 = date(2026, 3, 15), date(2026, 3, 20)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which kind of item the case archives."""
    return request.param


@pytest.fixture(autouse=True)
def _on_mar_15():
    """Today is Mar 15, held before the owner signs in."""
    with _held_at(_MAR_15):
        yield


@contextmanager
def _on_mar_20(client):
    """Hold both clocks at Mar 20, the owner signed in again: five days end a session."""
    with _held_at(_MAR_20):
        log_in_seed_user(client)
        yield


def _press(client, item, button):
    """Press *button* for *item* on the Recurring page and return the page it leads to."""
    pages = "transfers" if isinstance(item, TransferTemplate) else "templates"
    response = client.post(f"/{pages}/{item.id}/{button}", follow_redirects=True)
    assert response.status_code == 200
    assert response.request.path != "/login", "signed out: nothing was pressed"
    db.session.expire_all()
    return response.data.decode()


@pytest.mark.usefixtures("seed_periods")
class TestTheDay:
    """$100.00 a month from Jan 10, archived Mar 15."""

    def test_archive_stores_it_and_a_second_press_keeps_it(self, auth_client, seed_user, kind):
        """Archived Mar 15 and pressed again Mar 20 from a second tab: still Mar 15."""
        item = _monthly(seed_user, kind, date(2026, 1, 10))
        assert (item.archived_on, item.is_active) == (None, True)

        _press(auth_client, item, "archive")
        assert (item.archived_on, item.is_active) == (_MAR_15, False)
        with _on_mar_20(auth_client):
            _press(auth_client, item, "archive")

        assert item.archived_on == _MAR_15

    def test_bringing_it_back_clears_it(self, auth_client, seed_user, kind):
        """Unarchived Mar 20 it holds no day, and archived again that day it holds Mar 20."""
        item = _monthly(seed_user, kind, date(2026, 1, 10))
        _press(auth_client, item, "archive")

        with _on_mar_20(auth_client):
            _press(auth_client, item, "unarchive")
            assert (item.archived_on, item.is_active) == (None, True)
            _press(auth_client, item, "archive")

        assert item.archived_on == _MAR_20

    def test_it_is_the_owners_day_and_not_the_servers(self, auth_client, seed_user, kind):
        """10 PM on Mar 15 in New York is Mar 16 in UTC: archived Mar 15."""
        item = _monthly(seed_user, kind, date(2026, 1, 10))
        with time_machine.travel(datetime(2026, 3, 16, 2, tzinfo=timezone.utc), tick=False):
            _press(auth_client, item, "archive")

        assert item.archived_on == _MAR_15

    def test_a_delete_that_archives_instead(self, auth_client, seed_user, kind):
        """January's is paid, so deleting for good archives it: on Mar 15, then and later."""
        item = _monthly(seed_user, kind, date(2026, 1, 10))
        january = next(
            row for row in _rows(item).values() if row.occurs_on == date(2026, 1, 10)
        )
        _pay(auth_client, january)

        assert "archived instead" in _press(auth_client, item, "hard-delete")
        assert item.archived_on == _MAR_15
        with _on_mar_20(auth_client):
            _press(auth_client, item, "hard-delete")

        assert item.archived_on == _MAR_15


@pytest.mark.usefixtures("seed_periods")
def test_a_salary_profile_takes_its_definition_with_it(auth_client, seed_user):
    """Deactivated Mar 15, its paychecks' definition holds the day; reactivated, none."""
    profile = _create_profile(seed_user)
    profile_id, item_id = profile.id, profile.template_id

    auth_client.post(f"/salary/{profile_id}/delete")
    db.session.expire_all()
    assert db.session.get(TransactionTemplate, item_id).archived_on == _MAR_15

    auth_client.post(f"/salary/{profile_id}/reactivate")
    db.session.expire_all()
    assert db.session.get(TransactionTemplate, item_id).archived_on is None
    assert db.session.get(SalaryProfile, profile_id).is_active is True


@pytest.mark.parametrize("model", [TransactionTemplate, TransferTemplate])
def test_no_writer_can_archive_one_without_its_day(model):
    """``is_active`` is read off the day, so stating it is refused, built or saved."""
    with pytest.raises(AttributeError):
        model(is_active=False)
    with pytest.raises(AttributeError):
        model().is_active = False


@pytest.mark.usefixtures("seed_periods")
def test_a_query_reads_it_as_the_item_does(auth_client, seed_user, kind):
    """One archived, one not: ``is_active`` as a filter finds each, both ways round."""
    kept = _monthly(seed_user, kind, date(2026, 1, 10))
    # A second transfer goes to a savings account of its own, the first's renamed.
    kept.name = "Kept"
    if kind == "transfer":
        kept.newest_to_account.name = "Kept savings"
    db.session.commit()
    away = _monthly(seed_user, kind, date(2026, 1, 10))
    _press(auth_client, away, "archive")
    model = type(kept)

    for active, found in ((True, kept), (False, away)):
        assert db.session.query(model).filter_by(is_active=active).all() == [found]
        assert db.session.query(model).filter(model.is_active.is_(active)).all() == [found]
