"""
Shekel Budget App -- a transfer whose schedule is cleared may keep two payments on one day

Step#5216, its task#5915 (**ruling#5996**).  Since task#5689 a change of a schedule's dates
moves its unpaid transfers and leaves a paid one on its day, so two of them can fall on one
date, both truly owed.  While the schedule stands each is known by its place in the line.
Setting the transfer to "Does not repeat" takes the places away, and until task#5915 a date
index then refused the second: the save answered with a database error.

**The pair, made through the pages** (:func:`_pair`), on paydays Jan 2, Jan 16, Jan 30,
Feb 13, Feb 27 and every 14 days to May 8, today Feb 16, for $100.00 moved to savings every
month on the 25th from Jan 25.  February's is deleted and March's is paid early.  The next due
date is then typed as Feb 25, which the first unpaid transfer still to come takes, April's:

======  ======  =========================
place   date    state
======  ======  =========================
1       Jan 25  unpaid, its paycheck over
2       Feb 25  deleted
3       Mar 25  paid
4       Feb 25  owed
5       Mar 25  owed
6       Apr 25  owed
======  ======  =========================
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import (
    cadence_payload,
    transfer_amount,
    transfer_repriced_by_the_owner,
)
from tests.test_routes.test_a_line_re_dated import _monthly, _pay, _rows
from tests.test_routes.test_an_answer_takes_the_whole_edit import _delete
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_25 = date(2026, 1, 25)
_FEB_16 = date(2026, 2, 16)
_FEB_25 = date(2026, 2, 25)
_MAR_25 = date(2026, 3, 25)
_APR_25 = date(2026, 4, 25)

_OWED = StatusEnum.PROJECTED
_PAID = StatusEnum.DONE


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck, held before the owner signs in."""
    with _held_at(_FEB_16):
        yield


def _line(paying):
    """``(date, place, state)`` of every transfer, a deleted one's state being ``None``."""
    states = {ref_cache.status_id(member): member for member in (_OWED, _PAID)}
    return sorted(
        (
            (row.occurs_on, row.place_in_line,
             None if row.is_deleted else states[row.status_id])
            for row in _rows(paying).values()
        ),
        key=lambda entry: (entry[0], entry[1] or 0, entry[2] is not None, str(entry[2])),
    )


@pytest.fixture(name="paying")
def _pair(auth_client, seed_user, seed_periods):  # pylint: disable=unused-argument
    """The transfer above, two of its payments on Mar 25: one paid, one owed.

    Pylint: ``unused-argument`` -- ``seed_periods`` saves the paychecks the rows land in.
    """
    paying = _monthly(seed_user, "transfer", _JAN_25)
    _delete(auth_client, _row_of(paying, _FEB_25))
    _pay(auth_client, _row_of(paying, _MAR_25))
    _saved(auth_client, paying, starts_on=_FEB_25.isoformat())
    assert _line(paying) == [
        (_JAN_25, 1, _OWED), (_FEB_25, 2, None), (_FEB_25, 4, _OWED),
        (_MAR_25, 3, _PAID), (_MAR_25, 5, _OWED), (_APR_25, 6, _OWED),
    ]
    return paying


def _owed_on(paying, day):
    """The one transfer still to be paid on *day*."""
    (row,) = [
        row for row in _rows(paying).values()
        if row.occurs_on == day and not row.is_deleted
        and row.status_id == ref_cache.status_id(_OWED)
    ]
    return row


def _paid_on(paying, day):
    """The paid transfers on *day*, oldest first."""
    return sorted(
        (
            row for row in _rows(paying).values()
            if row.occurs_on == day and row.status_id == ref_cache.status_id(_PAID)
        ),
        key=lambda row: row.id,
    )


def _repriced(paying, day, figure):
    """Type *figure* as the amount of the transfer owed on *day*, and answer its id."""
    row = _owed_on(paying, day)
    transfer_repriced_by_the_owner(row, figure)
    db.session.commit()
    return row.id


def _cleared(client, paying):
    """Choose "Does not repeat" on the edit page and save it."""
    _saved(client, paying, recurrence_unit="")
    assert paying.recurrence_rule is None
    assert all(row.place_in_line is None for row in _rows(paying).values())


def _added_again(client, paying, starts_on):
    """Add a monthly schedule from *starts_on* through the edit page."""
    _saved(client, paying, **cadence_payload(
        unit=RecurrenceUnitEnum.MONTH, starts_on=starts_on,
    ))
    assert paying.recurrence_rule is not None


class TestTheClear:
    """"Does not repeat" saves, and every payment it keeps stays on its day."""

    def test_one_paid_and_one_owed(self, auth_client, paying):
        """The save sweeps the owed ones still to come and keeps the paid one.

        Jan 25 stays: its paycheck is over, which a sweep from today on never reaches.
        """
        _cleared(auth_client, paying)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_FEB_25, None, None), (_MAR_25, None, _PAID),
        ]

    def test_both_paid(self, auth_client, paying):
        """$200.00 was moved on Mar 25 and both payments stand."""
        _pay(auth_client, _owed_on(paying, _MAR_25))

        _cleared(auth_client, paying)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_FEB_25, None, None),
            (_MAR_25, None, _PAID), (_MAR_25, None, _PAID),
        ]
        assert [transfer_amount(row) for row in _paid_on(paying, _MAR_25)] == [
            Decimal("100.00"), Decimal("100.00"),
        ]

    def test_one_paid_and_one_priced_by_hand(self, auth_client, paying):
        """The owner typed $120.00 on the owed one, so the sweep keeps it beside the paid."""
        _repriced(paying, _MAR_25, "120.00")

        _cleared(auth_client, paying)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_FEB_25, None, None),
            (_MAR_25, None, _PAID), (_MAR_25, None, _OWED),
        ]
        assert transfer_amount(_owed_on(paying, _MAR_25)) == Decimal("120.00")


class TestAScheduleAddedAgain:
    """One of two on a date takes its place; the other keeps its date where it is paid."""

    def test_the_one_still_owed_takes_the_place(self, auth_client, paying):
        """From Mar 25: $100.00 paid and $120.00 owed that day, then $100.00 on Apr 25.

        Nothing new is written on Mar 25.  The owed one is the line's first, though it is
        the newer of the two.
        """
        owed = _repriced(paying, _MAR_25, "120.00")
        _cleared(auth_client, paying)
        _added_again(auth_client, paying, _MAR_25)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_FEB_25, None, None),
            (_MAR_25, None, _PAID), (_MAR_25, 1, _OWED), (_APR_25, 2, _OWED),
        ]
        assert _owed_on(paying, _MAR_25).id == owed
        assert transfer_amount(_owed_on(paying, _MAR_25)) == Decimal("120.00")
        assert transfer_amount(_owed_on(paying, _APR_25)) == Decimal("100.00")

    def test_the_one_still_owed_takes_it_while_archived(self, auth_client, paying):
        """The case above, the schedule added while the transfer is archived.

        Archiving hides the owed one and not the paid one.  It is still the line's first,
        since unarchiving brings it back.
        """
        owed = _repriced(paying, _MAR_25, "120.00")
        _cleared(auth_client, paying)
        _put_in_the_archive(auth_client, paying)
        _added_again(auth_client, paying, _MAR_25)
        _brought_back(auth_client, paying)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_MAR_25, None, _PAID), (_MAR_25, 1, _OWED),
            (_APR_25, 2, _OWED),
        ]
        assert _owed_on(paying, _MAR_25).id == owed
        assert transfer_amount(_owed_on(paying, _MAR_25)) == Decimal("120.00")

    def test_of_two_paid_the_older_takes_the_place(self, auth_client, paying):
        """From Mar 25: $200.00 paid that day, nothing more owed on it, $100.00 on Apr 25."""
        _pay(auth_client, _owed_on(paying, _MAR_25))
        _cleared(auth_client, paying)
        _added_again(auth_client, paying, _MAR_25)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_FEB_25, None, None),
            (_MAR_25, None, _PAID), (_MAR_25, 1, _PAID), (_APR_25, 2, _OWED),
        ]
        older, newer = _paid_on(paying, _MAR_25)
        assert (older.place_in_line, newer.place_in_line) == (1, None)

    def test_a_deleted_one_beside_a_live_one_takes_none_and_stays_gone(
        self, auth_client, paying,
    ):
        """From Feb 25, one deleted and one at $130.00 that day: the live one is the first.

        Archiving hides both and unarchiving brings back what the schedule has: $130.00 on
        Feb 25, once.  The deleted one is off the schedule and nobody changed it, so it
        goes.
        """
        kept = _repriced(paying, _FEB_25, "130.00")
        _cleared(auth_client, paying)
        _added_again(auth_client, paying, _FEB_25)

        assert _line(paying) == [
            (_JAN_25, None, _OWED), (_FEB_25, None, None), (_FEB_25, 1, _OWED),
            (_MAR_25, 2, _PAID), (_APR_25, 3, _OWED),
        ]
        assert _owed_on(paying, _FEB_25).id == kept

        _archived_and_back(auth_client, paying)

        assert [
            (place, state) for day, place, state in _line(paying) if day == _FEB_25
        ] == [(1, _OWED)]
        assert transfer_amount(_owed_on(paying, _FEB_25)) == Decimal("130.00")


def _put_in_the_archive(client, paying):
    """Archive *paying* by its button."""
    _pressed(client, paying, "archive", active=False)


def _brought_back(client, paying):
    """Unarchive *paying* by its button."""
    _pressed(client, paying, "unarchive", active=True)


def _pressed(client, paying, act, *, active):
    """Press *act* on *paying*, which leaves it *active* or not."""
    response = client.post(f"/transfers/{paying.id}/{act}", follow_redirects=True)
    assert response.status_code == 200, response.data[:400]
    db.session.expire_all()
    assert paying.is_active is active


def _archived_and_back(client, paying):
    """Archive *paying* and unarchive it, each by its button."""
    _put_in_the_archive(client, paying)
    _brought_back(client, paying)


def test_an_unarchive_brings_an_owed_one_back_beside_the_paid(auth_client, paying):
    """Cleared, archived and unarchived: Mar 25 holds the paid $100.00 and the owed $120.00."""
    _repriced(paying, _MAR_25, "120.00")
    _cleared(auth_client, paying)

    _archived_and_back(auth_client, paying)

    assert [state for day, _, state in _line(paying) if day == _MAR_25] == [_PAID, _OWED]


@pytest.mark.usefixtures("seed_periods")
def test_a_permanent_delete_keeps_two_paid_ones(auth_client, seed_user, monkeypatch):
    """Two payments of one day, $110.00 and $120.00 typed by hand, outlive the definition.

    The door archives a transfer with paid history instead, so its two history checks are
    answered "none" here: what is left is a payment marked paid between the check and the
    delete, the case the door's own loop skips settled transfers for.  Each amount is typed
    because a transfer priced by its definition cannot outlive it at all
    (``ck_transfers_adhoc_owns_amount``), on a day of its own or not; step#1189 makes this
    arm a refusal.
    """
    paying = _monthly(seed_user, "transfer", _JAN_25)
    _delete(auth_client, _row_of(paying, _FEB_25))
    _repriced(paying, _MAR_25, "110.00")
    _pay(auth_client, _row_of(paying, _MAR_25))
    _saved(auth_client, paying, starts_on=_FEB_25.isoformat())
    _repriced(paying, _MAR_25, "120.00")
    _pay(auth_client, _owed_on(paying, _MAR_25))
    definition = paying.id
    helpers = "app.routes.transfers.lifecycle.archive_helpers"
    monkeypatch.setattr(
        f"{helpers}.transfer_template_has_paid_history", lambda _template_id: False,
    )
    monkeypatch.setattr(
        f"{helpers}.transfer_template_holding_movements", lambda _template_id: None,
    )

    response = auth_client.post(
        f"/transfers/{definition}/hard-delete", follow_redirects=True,
    )

    assert response.status_code == 200
    db.session.expire_all()
    assert db.session.get(TransferTemplate, definition) is None
    assert [
        (row.transfer_template_id, row.occurs_on, row.place_in_line, transfer_amount(row))
        for row in db.session.query(Transfer).order_by(Transfer.id)
    ] == [
        (None, _MAR_25, None, Decimal("110.00")), (None, _MAR_25, None, Decimal("120.00")),
    ]
