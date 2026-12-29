"""Plan step ``balance:X-bi-6-4c-3``: each side of a transfer keeps its own day.

Through the transfer service's verbs -- the ONE writer of a side's day
(``transfer_service._status.apply_status_to_all_three``) and the doors onto it
-- on real rows, covering movements and the ledger's lines.  The pure day function
is graded in ``test_transfer_side_days.py``; the evidence doors that state a
side (the statement matcher, the reconcile tick) in their own suites; the
popover's boxes in ``tests/test_routes/test_transfers/test_settle_day.py``.

Every case builds a Checking -> Savings transfer whose Savings books open
before any day used here, so the only refusal a day can meet is the one under
test.
"""

from datetime import timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.utils.dates import display_today
from tests._events import (
    BankDay,
    HowKnown,
    event_of,
    events_of,
    in_balance,
    reopened,
    shown,
    unmatched,
)
from tests._ledger_reads import (
    net_booked_by_day,
)
from tests._test_helpers import (
    an_entered_day,
    an_observed_day,
    create_savings_account,
    create_transfer,
    open_books_before_the_first_assertion,
    typed,
)
# Pylint: ``shekel-private-module-import`` -- the one way a test types a balance for a day
# (``tests/_matched_payment.py`` imports it so too).
# pylint: disable-next=shekel-private-module-import
from tests.test_services.test_statement_match._builders import an_assertion


def _borrowed(day):
    """Return *day* as a side holding no evidence of its own has it: worked out."""
    return BankDay(day, HowKnown.WORKED_OUT)


def _typed(day):
    """Return *day* as a side has it whose day the owner typed."""
    return BankDay(day, HowKnown.OWNER)


def _posted(day):
    """Return *day* as a side has it whose bank line shows it."""
    return BankDay(day, HowKnown.BANK)


def _transfer(seed_user, period):
    """Return a Projected $300.00 Checking -> Savings transfer, committed."""
    savings = create_savings_account(
        seed_user, db.session, "Savings", Decimal("0.00"),
    )
    open_books_before_the_first_assertion(db.session, savings)
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, period,
        amount=Decimal("300.00"),
    )
    db.session.commit()
    return xfer


def _days(xfer):
    """Return each side's bank day: the paying account's, then the receiving one's."""
    paying, receiving = event_of(xfer).sides
    return paying.bank_day, receiving.bank_day


class TestAPaidPress:
    """Declared change 1: Mark Paid states no day, so both sides borrow the press day."""

    def test_both_sides_borrow_the_day_paid_was_pressed(
        self, app, seed_user, seed_periods_today,
    ):
        """Both sides' days are the owner's today, worked out and shown by nothing."""
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])

            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                status_id=ref_cache.status_id(StatusEnum.DONE),
            )
            db.session.commit()

            today = _borrowed(display_today())
            assert _days(xfer) == (today, today)

    def test_a_revert_clears_both_and_a_second_press_borrows_again(
        self, app, seed_user, seed_periods_today,
    ):
        """A revert releases each side's day, evidence included; Paid again is a fresh guess."""
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])
            owner = seed_user["user"].id
            day = display_today() - timedelta(days=5)
            shown(xfer, Decimal("-300.00"), day, account=seed_user["account"])
            db.session.commit()

            reopened(xfer)
            db.session.commit()
            assert not events_of(xfer)

            transfer_service.settle_transfer(xfer.id, owner)
            db.session.commit()
            today = _borrowed(display_today())
            assert _days(xfer) == (today, today)


class TestACorrection:
    """Declared change 3: a day stated for one side re-dates that side only."""

    def test_a_borrowing_side_follows_and_the_ledger_with_it(
        self, app, seed_user, seed_periods_today,
    ):
        """Paid pressed today, Checking corrected: Savings follows, and so does the ledger."""
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])
            owner = seed_user["user"].id
            transfer_service.settle_transfer(xfer.id, owner)
            db.session.commit()
            corrected = display_today() - timedelta(days=4)

            transfer_service.update_transfer(
                xfer.id, owner,
                side_days=(transfer_service.SideDay(
                    xfer.from_account_id, an_entered_day(corrected),
                ),),
            )
            db.session.commit()

            assert _days(xfer) == (_typed(corrected), _borrowed(corrected))
            assert net_booked_by_day(db.session, xfer.scenario_id) == {
                corrected: Decimal("300.00"),
            }

    def test_sides_on_two_days_post_on_two_days(
        self, app, seed_user, seed_periods_today,
    ):
        """Each side's entry is filed under ITS day (R-BAL108's worked example).

        The money left Checking on one day and reached Savings on a later one;
        between them it is in transit, and the ledger books each side's
        movement on its own day rather than one day for the pair.
        """
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])
            left = display_today() - timedelta(days=6)
            arrived = display_today() - timedelta(days=4)

            shown(xfer, Decimal("-300.00"), left, account=seed_user["account"])
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                side_days=(transfer_service.SideDay(
                    xfer.to_account_id, an_entered_day(arrived),
                ),),
            )
            db.session.commit()

            assert _days(xfer) == (_posted(left), _typed(arrived))
            assert net_booked_by_day(db.session, xfer.scenario_id) == {
                left: Decimal("300.00"), arrived: Decimal("300.00"),
            }

    def test_typing_the_borrowed_day_makes_it_the_sides_own_to_its_movement(
        self, app, seed_user, seed_periods_today,
    ):
        """The same day, now the owner's: the side's record's label RISES (D4).

        Ruling **R-BAL164**: a borrowed side's box is empty, so any day typed
        there -- the borrowed one included -- is that side's own, ``entered``.
        The day does not move, so only the seam's equal-day arm can carry the
        new label onto the covering movement; it copies a raise, and a label
        over a movement holding no evidence is one.  The shadow's label was
        asserted beside the movement's until plan step balance:X-bi-6-4d-2;
        the side's record is its one home now (ruling R-BAL167 class 1).
        """
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])
            owner = seed_user["user"].id
            day = display_today() - timedelta(days=3)
            shown(xfer, Decimal("-300.00"), day, account=seed_user["account"])
            db.session.commit()
            assert _days(xfer)[1] == _borrowed(day)

            transfer_service.update_transfer(
                xfer.id, owner,
                side_days=(transfer_service.SideDay(
                    xfer.to_account_id, an_entered_day(day),
                ),),
            )
            db.session.commit()

            assert _days(xfer)[1] == _typed(day)


class TestAFigureCorrection:
    """Finding N-304: a figure correction states no day, so no side moves."""

    def test_each_side_keeps_its_own_day_and_its_link(
        self, app, seed_user, seed_periods_today,
    ):
        """Two sides on two days, Checking cleared by a statement; the Actual box re-typed.

        The bank's line gives the amount while it is matched (ruling#563), so its match is
        undone first, which gives back the day of the balance it was ticked in (step#7252).

        Until plan step ``balance:X-bi-6-4c-3`` a figure correction ran the
        pair-day repair, re-dating a leg whose day differed from its sibling's
        and releasing its clearing link (finding **N-304**).  The tick links
        the Checking side's RECORD, its one home since plan step
        balance:X-bi-6-4d-2, where it linked the side's shadow and its
        movement until then (ruling R-BAL167 class 1).
        """
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])
            owner = seed_user["user"].id
            left = display_today() - timedelta(days=6)
            arrived = display_today() - timedelta(days=4)
            # Ticked on a balance typed that day, and then the bank showed it.
            anchor = an_assertion(seed_user, observed_on=left, balance="700.00")
            in_balance(anchor, xfer)
            line = shown(xfer, Decimal("-300.00"), left, account=seed_user["account"])
            transfer_service.update_transfer(
                xfer.id, owner,
                side_days=(transfer_service.SideDay(
                    xfer.to_account_id, an_entered_day(arrived),
                ),),
            )
            db.session.commit()
            assert event_of(xfer).sides[0].in_balance_id == anchor.id
            unmatched(line)

            transfer_service.update_transfer(
                xfer.id, owner, figure=typed(Decimal("310.00")),
            )
            db.session.commit()

            assert _days(xfer) == (BankDay(left, HowKnown.BALANCE), _typed(arrived))
            assert event_of(xfer).sides[0].in_balance_id == anchor.id


class TestASettleOverASettledTransfer:
    """A settle pressed again over money already recorded moves no day.

    A side of a paid transfer that had lost its day was repaired here (ledger
    row BAL-578) until the database refused the state: at commit from plan step
    ``balance:X-bi-6-4d-2``, and in any write since step#6229.
    """

    def test_an_in_band_side_ignores_a_stated_day(
        self, app, seed_user, seed_periods_today,
    ):
        """A settle is idempotent over money already recorded: an in-band side keeps its day."""
        with app.app_context():
            xfer = _transfer(seed_user, seed_periods_today[3])
            owner = seed_user["user"].id
            day = display_today() - timedelta(days=6)
            shown(xfer, Decimal("-300.00"), day, account=seed_user["account"])
            db.session.commit()

            assert transfer_service.settle_transfer(
                xfer.id, owner,
                side_days=(transfer_service.SideDay(
                    xfer.from_account_id,
                    an_observed_day(display_today() - timedelta(days=1)),
                ),),
            ) is False
            db.session.commit()

            assert _days(xfer) == (_posted(day), _borrowed(day))
