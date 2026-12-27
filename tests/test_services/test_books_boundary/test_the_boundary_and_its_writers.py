"""The books boundary itself, the writer of a day that asks it, and Reconcile asking first."""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatusEnum, TxnTypeEnum

from app.exceptions import ValidationError
from app import ref_cache
from app.services import money_writer, status_seam
from app.services.cash_ledger import (
    AnchorPoint,
    cash_anchor_facts,
    reject_movement_before_books_open,
)
from app.services.pay_calendar import calendar_for
from app.services.reconcile_service import Statement, record_settled_days
from tests._events import bought, event, paid, payment_of, purchases_of, reopened
from tests._test_helpers import (
    account_never_asserted,
    add_txn,
    an_entered_day,
    create_account_of_type,
    create_settled_cash_transaction,
    one_off_row_of,
)

from ._helpers import _ONE_DAY, _books_open_on


class TestTheBoundaryItself:
    """The predicate, pinned from BOTH sides of the day it turns on.

    Asserted at the boundary rather than at an arbitrary depth so the comparison
    direction is what the tests measure: a ``<`` written where the code has
    ``<=`` moves exactly the opening day across the line and fails
    :meth:`test_the_opening_day_itself_is_refused` while every other case here
    still passes.
    """

    def test_a_day_before_the_books_open_is_refused(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The day before the opening raises, naming both dates."""
        with app.app_context():
            account = create_account_of_type(
                seed_user, db.session, "Checking", "Bounded",
                anchor_balance=Decimal("1000.00"),
            )
            opened_on = _books_open_on(account)
            with pytest.raises(ValidationError) as exc:
                reject_movement_before_books_open(
                    account.id, opened_on - _ONE_DAY,
                )
            message = str(exc.value)
            assert (opened_on - _ONE_DAY).isoformat() in message
            assert opened_on.isoformat() in message

    def test_the_opening_day_itself_is_refused(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """**The `<=` half of the rule, and the whole of R-HG.**

        The opening equity is the CLOSING balance for its own day, so money that
        moved that day is inside it.  Paired with the case below so neither can
        pass while the comparison is off by one in either direction.
        """
        with app.app_context():
            account = create_account_of_type(
                seed_user, db.session, "Checking", "Bounded",
                anchor_balance=Decimal("1000.00"),
            )
            opened_on = _books_open_on(account)
            with pytest.raises(ValidationError, match=r"books open on"):
                reject_movement_before_books_open(account.id, opened_on)

    def test_the_day_after_the_books_open_is_accepted(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """One day past the opening is the first recordable day."""
        with app.app_context():
            account = create_account_of_type(
                seed_user, db.session, "Checking", "Bounded",
                anchor_balance=Decimal("1000.00"),
            )
            reject_movement_before_books_open(
                account.id, _books_open_on(account) + _ONE_DAY,
            )

    def test_an_account_with_no_opening_record_RAISES_rather_than_permitting(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A broken invariant fails loud instead of reading as "anything goes".

        The alternative -- treating a missing record as an unbounded account --
        is the fabrication ``account_opening_fact`` exists to refuse on the read
        side, arriving through the write side instead.
        """
        with app.app_context():
            # **Built rather than emptied** (plan step X-f3c-2c).
            # ``budget.account_openings`` is append-only at the database tier,
            # so nothing may remove an account's opening record; the only route
            # to an account that has none is one the factory never touched --
            # which is what ``account_opening_fact``'s own message tells a
            # reader to go looking for.
            account = account_never_asserted(
                seed_user, db.session, name="Bounded",
            )
            db.session.flush()
            with pytest.raises(RuntimeError, match="zero"):
                reject_movement_before_books_open(account.id, date(2030, 1, 1))


class TestTheWriterOfADay:
    """It asks before it writes, so every door inherits the refusal.

    ``money_writer`` writes the day on all money that moved, which is why the rule is asked
    there and not at each door.
    """

    def test_a_payment_cannot_be_moved_to_the_opening_day(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """And the payment is left UNTOUCHED: the day, and how it is known."""
        with app.app_context():
            account = seed_user["account"]
            opened_on = _books_open_on(account)
            row = create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("25.00"),
                settled_on=opened_on + _ONE_DAY, name="dated-probe",
            )
            payment = payment_of(row)
            with pytest.raises(ValidationError, match=r"books open on"):
                money_writer.state_bank_day({payment.ref: an_entered_day(opened_on)})
            assert payment_of(row) == payment

    def test_a_purchase_cannot_be_settled_on_the_opening_day(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A purchase carries the same rule: the balance reads it as it reads a payment
        (ruling **R-FM**).
        """
        with app.app_context():
            opened_on = _books_open_on(seed_user["account"])
            envelope = add_txn(
                db.session, seed_user, seed_periods[0], "envelope", "40.00",
                is_envelope=True,
            )
            purchase = bought(envelope, Decimal("10.00"), opened_on - _ONE_DAY)
            with pytest.raises(ValidationError, match=r"books open on"):
                money_writer.state_bank_day({purchase.ref: an_entered_day(opened_on)})
            assert purchases_of(envelope) == (purchase,)

    def test_taking_a_payment_back_is_never_bounded(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """An undo withdraws an assertion and states nothing about when.

        The same carve-out ``settle_day_for_status`` makes for the schedule
        floor (ruling **R-EG**'s unlock path).
        """
        with app.app_context():
            account = seed_user["account"]
            row = create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("25.00"),
                settled_on=_books_open_on(account) + _ONE_DAY, name="revert-probe",
            )
            reopened(row)
            assert payment_of(row) is None
            assert row.closed_on is None

    def test_a_plan_closed_at_nothing_may_close_on_any_day(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """No money moved, so the opening has nothing of it inside (step#6236's Decision).

        Its day was refused too while the row's own column carried it.
        """
        with app.app_context():
            opened_on = _books_open_on(seed_user["account"])
            row = add_txn(
                db.session, seed_user, seed_periods[0], "Never came", "40.00",
            )
            paid(row, on=opened_on, amount=Decimal("0.00"))
            db.session.commit()
            assert row.closed_on == opened_on

    def test_the_seam_refuses_it_for_every_caller(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """``apply_status_change`` inherits it, so a programmatic caller does too.

        The bound is a SEAM invariant and not a door policy, which is the
        difference from the schedule floor (ruling **R-EL**): a pre-schedule
        settle is absorbed by an assertion and is correct, where a pre-opening
        one is counted twice and never is.
        """
        with app.app_context():
            account = seed_user["account"]
            row = one_off_row_of(
                seed_periods[0],
                name="seam-probe",
                amount=Decimal("25.00"),
                user_id=seed_periods[0].user_id,
                account_id=account.id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                category_id=seed_user["categories"]["Rent"].id,
            )
            db.session.flush()
            done = ref_cache.status_id(StatusEnum.DONE)
            with pytest.raises(ValidationError, match=r"books open on"):
                status_seam.apply_status_change(
                    row, done,
                    settle_day=an_entered_day(_books_open_on(account)),
                    settlement=status_seam.Settlement.from_settle(
                        Decimal("10.00"), None,
                    ),
                )


class TestReconcileAsksFirst:
    """``reconcile_service.record_settled_days`` asks of the statement's own day.

    Before it reads what was ticked, so the refusal names that day whatever is on the
    list.  The writer it then calls asks again of each purchase's day.

    **Reachable rather than theoretical.**  An assertion's ``observed_on`` is
    bounded below only by ``pay_period_service.earliest_recordable_day``, which
    on the developer's own data is 2026-03-26 -- the very day Checking's books
    open after this step's migration -- so a statement recorded for that day
    would stamp every ticked purchase inside the opening equity.
    """

    def test_a_statement_dated_inside_the_opening_stamps_NOTHING(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The whole act is refused, and no entry is written.

        Refused per ACT rather than per entry, because the day being stamped is
        the STATEMENT's: either every tick lands inside the opening equity or
        none does.  Asserted on the purchase as stored after the refusal, so a
        version that raised after it wrote would fail here.
        """
        with app.app_context():
            account = seed_user["account"]
            opened_on = _books_open_on(account)
            parent = add_txn(
                db.session, seed_user, seed_periods[0], "envelope", "40.00",
                is_envelope=True,
            )
            ticked = bought(
                parent, Decimal("10.00"), opened_on - _ONE_DAY,
                account=account, description="ticked purchase",
            )

            governing = cash_anchor_facts(account.id)[0]
            statement = Statement(
                calendar_for(seed_user["user"].id),
                account.id,
                AnchorPoint(
                    anchor_id=governing.anchor_id,
                    balance=governing.anchor_balance,
                    observed_on=opened_on,
                    created_at=governing.asserted_at,
                ),
                seed_user["scenario"].id,
            )
            with pytest.raises(ValidationError, match=r"books open on"):
                record_settled_days(statement, {ticked.ref})
            side = event(ticked.ref).side
            assert side.bank_day is None
            assert side.in_balance_id is None
