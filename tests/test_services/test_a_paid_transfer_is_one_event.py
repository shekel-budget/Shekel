"""A paid transfer is one event with two sides, which its undo and its delete take away whole.

Each case drives a public door of :mod:`app.services.transfer_service` and grades what is
STORED after a commit, never the session's pending state: what moved by the test package
(:mod:`tests._events`), and which side is which by the rows themselves.

Covered here: a settle stores one event, a side on each account; a
revert takes it away (step#6229); a ``$0.00`` close keeps
none (rulings **R-BAL82**, **R-BAL141**); a corrected ``$0.00`` close is dated
by its due date (ruling **R-BAL169**); the transfer's counter moves
when its amount or a side's day does (developer ruling 2026-08-18, the
``$214.37`` two-tab lost update); a tick reaches one side (ruling **R-FL**);
and the occurrence delete takes
the event off (finding **BAL-532**, ruling **R-CC75**).  A paid transfer's
accounts are not changed (step#6235's Decision):
``test_transfer_service/test_the_endpoint_move.py`` grades that refusal.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import MatchedToABankLine
from app.extensions import db
from app.models.financial_event import FinancialEvent
from app.models.transfer import Transfer
from app.services import (
    money_writer,
    transfer_legs,
    transfer_service,
)
from app.utils.dates import display_today
from tests._events import (
    BankDay,
    HowKnown,
    event_of,
    events_of,
    in_balance,
    matched,
    matches,
)
from tests._ledger_rows import an_assertion
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    an_asserted_day,
    an_entered_day,
    create_account_of_type,
    create_transfer,
)

_AMOUNT = Decimal("500.00")


def _day(seed_user):
    """A bank day inside the bootstrap period, after every account's books opened."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=1)


def _savings(seed_user, name="Arm Savings"):
    """A Savings account asserted at the bootstrap start, its books open before any day used."""
    return create_account_of_type(
        seed_user, db.session, "Savings", name,
        anchor_balance=Decimal("2000.00"),
        observed_on=seed_user["bootstrap_period"].start_date,
    )


def _transfer(seed_user, *, due_date=None):
    """A Projected $500.00 Checking -> Savings transfer, committed, behind two decoys.

    The two decoy transfers come FIRST, so the subject is not its table's first
    transfer: a read that reaches for the wrong transfer meets a decoy and fails
    rather than passing by numbering (lesson (a) of plan step
    ``balance:X-bi-6-4d-1``).
    """
    savings = _savings(seed_user)
    for decoy in (Decimal("7.00"), Decimal("8.00")):
        create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], decoy,
        )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], _AMOUNT, due_date=due_date,
    )
    db.session.commit()
    return xfer


def _owner(seed_user):
    """The owner's id."""
    return seed_user["user"].id


def _status(name):
    """The ``ref.statuses.id`` of *name*."""
    return ref_cache.status_id(name)


def _version(xfer_id):
    """The transfer's optimistic-lock counter as stored."""
    db.session.expire_all()
    return db.session.get(Transfer, xfer_id).version_id


def _days(xfer):
    """The day each side of *xfer* moved its money and how it is known, from-side first."""
    return [side.bank_day for side in event_of(xfer).sides]


def _matched(seed_user, xfer):
    """Accept a checking bank line against *xfer*'s checking leg; return the match.

    The statement matcher settles the transfer as it accepts (the checking side
    on the bank's day; the savings side's worked out from it), so the match
    names the from-side.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-500.00",
        posted_on=_day(seed_user), description="TRANSFER",
    )
    db.session.commit()
    match = matched(line, xfer)
    db.session.commit()
    return match


def test_a_paid_press_stores_a_side_on_each_endpoint(app, seed_user):
    """One event of $500.00: a side on each account, and no bank day on either.

    Nobody gave a day, so it keeps the one Paid was pressed on, which the day each side
    moved is worked out from (step#7250).

    What moved is one amount, said once, with a side on each account.
    """
    with app.app_context():
        xfer = _transfer(seed_user)
        transfer_service.settle_transfer(xfer.id, _owner(seed_user))
        db.session.commit()

        stored = db.session.query(FinancialEvent).one()
        assert (stored.transfer_id, stored.description, stored.occurred_on) == (
            xfer.id, None, display_today(),
        )
        assert [share.amount for share in stored.shares] == [_AMOUNT]
        assert {
            (side.account_id, side.from_transfer_id, side.to_transfer_id,
             side.stated_bank_day)
            for side in stored.sides
        } == {
            (xfer.from_account_id, xfer.id, None, None),
            (xfer.to_account_id, None, xfer.id, None),
        }


def test_an_undo_removes_it_and_the_next_settle_stores_a_new_one(
    app, seed_user,
):
    """One side ticked in its balance: the event goes; paid again: a new one, today.

    step#6229: an undo takes the whole payment away (R-BAL61 kept it).
    """
    with app.app_context():
        xfer = _transfer(seed_user)
        owner = _owner(seed_user)
        balance = an_assertion(seed_user, observed_on=_day(seed_user))
        anchor_id = balance.id
        in_balance(balance, xfer)
        db.session.commit()
        first = xfer.event.id
        assert event_of(xfer).sides[0].in_balance_id == anchor_id

        transfer_service.update_transfer(
            xfer.id, owner, status_id=_status(StatusEnum.PROJECTED),
        )
        db.session.commit()
        assert not events_of(xfer)
        assert db.session.get(Transfer, xfer.id).settled_figure is None

        transfer_service.settle_transfer(xfer.id, owner)
        db.session.commit()
        assert xfer.event.id != first
        assert all(held.day == display_today() for held in _days(xfer))
        assert event_of(xfer).amount == _AMOUNT


class TestAZeroCloseKeepsNoEvent:
    """Rulings R-BAL82 / R-BAL141: a close of nothing stores nothing that moved."""

    def test_a_zero_settle_stores_none(self, app, seed_user):
        """Paid at $0.00 from Projected: the transfer is Paid and holds no event."""
        with app.app_context():
            xfer = _transfer(seed_user)
            transfer_service.settle_transfer(
                xfer.id, _owner(seed_user), submitted=Decimal("0.00"),
            )
            db.session.commit()
            assert not events_of(xfer)
            assert db.session.get(Transfer, xfer.id).status_id == _status(
                StatusEnum.DONE,
            )

    def test_a_zero_correction_takes_it_off(self, app, seed_user):
        """A paid transfer corrected to $0.00 loses its event."""
        with app.app_context():
            xfer = _transfer(seed_user)
            owner = _owner(seed_user)
            transfer_service.settle_transfer(xfer.id, owner)
            db.session.commit()
            assert events_of(xfer)

            transfer_service.update_transfer(
                xfer.id, owner, figure=Decimal("0.00"),
            )
            db.session.commit()
            assert not events_of(xfer)


class TestACorrectedZeroCloseIsDatedByItsDueDate:
    """Ruling R-BAL169: no side holds a day, so a correction takes the due date."""

    def test_both_sides_take_the_due_date_as_a_guess(self, app, seed_user):
        """$0.00 close, then $500.00 typed with no day: both sides borrowed on the due date."""
        with app.app_context():
            due = _day(seed_user) + timedelta(days=3)
            xfer = _transfer(seed_user, due_date=due)
            owner = _owner(seed_user)
            transfer_service.settle_transfer(
                xfer.id, owner, submitted=Decimal("0.00"),
            )
            db.session.commit()

            transfer_service.update_transfer(
                xfer.id, owner, figure=_AMOUNT,
            )
            db.session.commit()
            guess = BankDay(due, HowKnown.WORKED_OUT)
            assert _days(xfer) == [guess, guess]
            assert event_of(xfer).amount == _AMOUNT

    def test_with_no_day_given_both_sides_take_its_payday(self, app, seed_user):
        """One nobody gave a day is due on its paycheck's first day, so that is the day borrowed.

        It expected today until step#1188, on a transfer of no item, which shows no due
        date at all (Decision of 2027-01-01 on that card).
        """
        with app.app_context():
            xfer = _transfer(seed_user)
            assert xfer.stated_due_date is None
            owner = _owner(seed_user)
            transfer_service.settle_transfer(
                xfer.id, owner, submitted=Decimal("0.00"),
            )
            db.session.commit()

            transfer_service.update_transfer(
                xfer.id, owner, figure=_AMOUNT,
            )
            db.session.commit()
            payday = BankDay(
                seed_user["bootstrap_period"].start_date, HowKnown.WORKED_OUT,
            )
            assert _days(xfer) == [payday, payday]


class TestTheTransfersCounterMovesWithItsSides:
    """Developer ruling 2026-08-18: an amount or day correction moves the transfer's counter."""

    def test_a_figure_correction_moves_it_and_its_echo_does_not(self, app, seed_user):
        """$214.37 typed over a settled $500.00 moves the counter; the same again does not."""
        with app.app_context():
            xfer = _transfer(seed_user)
            owner = _owner(seed_user)
            transfer_service.settle_transfer(xfer.id, owner)
            db.session.commit()
            before = _version(xfer.id)

            transfer_service.update_transfer(
                xfer.id, owner, figure=Decimal("214.37"),
            )
            db.session.commit()
            corrected = _version(xfer.id)
            assert corrected > before
            assert event_of(xfer).amount == Decimal("214.37")

            transfer_service.update_transfer(
                xfer.id, owner, figure=Decimal("214.37"),
            )
            db.session.commit()
            assert _version(xfer.id) == corrected

    def test_a_day_correction_on_one_side_moves_it(self, app, seed_user):
        """A day typed for the checking side alone moves the transfer's counter."""
        with app.app_context():
            xfer = _transfer(seed_user)
            owner = _owner(seed_user)
            transfer_service.settle_transfer(xfer.id, owner)
            db.session.commit()
            before = _version(xfer.id)

            day = _day(seed_user) + timedelta(days=2)
            transfer_service.update_transfer(
                xfer.id, owner,
                side_days=(transfer_service.SideDay(
                    xfer.from_account_id, an_entered_day(day),
                ),),
            )
            db.session.commit()
            assert _version(xfer.id) > before
            assert _days(xfer) == [
                BankDay(day, HowKnown.OWNER), BankDay(day, HowKnown.WORKED_OUT),
            ]


def test_the_paying_balance_holds_the_paying_side(app, seed_user):
    """Ticked on checking's list: checking's side is in that balance, savings' in none.

    Ruling R-FL, per side: a balance typed for account X holds the side on X alone.
    """
    with app.app_context():
        xfer = _transfer(seed_user)
        owner = _owner(seed_user)
        anchor_id = an_assertion(seed_user, observed_on=_day(seed_user)).id
        transfer_service.settle_transfer(
            xfer.id, owner,
            side_days=(transfer_service.SideDay(
                xfer.from_account_id, an_asserted_day(_day(seed_user)),
            ),),
        )
        db.session.commit()

        money_writer.in_balance([
            transfer_legs.leg_of(
                db.session.get(Transfer, xfer.id), xfer.from_account_id,
            ).record.id,
        ], anchor_id)
        db.session.commit()
        assert [side.in_balance_id for side in event_of(xfer).sides] == [
            anchor_id, None,
        ]


def test_a_matched_one_is_refused_and_nothing_is_written(app, seed_user):
    """Its match is undone first (ruling#563), so the match and the event stand.

    Finding BAL-532, ruling R-CC75 ("Same as a one-off").
    """
    with app.app_context():
        xfer = _transfer(seed_user)
        match = _matched(seed_user, xfer)
        before = event_of(xfer)

        with pytest.raises(MatchedToABankLine):
            transfer_service.delete_transfer(xfer.id, _owner(seed_user))
        db.session.rollback()

        assert event_of(xfer) == before
        assert matches() == (match,)
        assert db.session.get(Transfer, xfer.id).is_deleted is False
