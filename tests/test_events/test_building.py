"""Each act of :mod:`tests._events` makes the state it is asked for, and says so when it cannot.

What an act built is read back by the package's own readings, which ``test_reading.py`` holds
to the stored columns, and compared with literals.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.enums import CardPaymentModeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import (
    BankDay,
    HowKnown,
    Kind,
    Match,
    Plan,
    Share,
    Side,
    WhoSaid,
    WrongDay,
    all_events,
    bought,
    event,
    event_of,
    events_of,
    in_balance,
    match_on,
    matched,
    paid,
    planted,
    purchases_of,
    reopened,
    shown,
    side_on,
    transferred,
)
from tests._test_helpers import create_transfer, freeze_today

from tests.test_services.test_card_payment_price import _card, _row, _spend, _works_out

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank line and a
# balance (``tests/_matched_payment.py`` imports them so too).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    an_assertion,
    an_import,
)

from ._plans import a_plan, day_of, savings_of


def _transfer(seed_user, to_account, *, due_date=None):
    """An open $500.00 transfer from checking to *to_account*."""
    return create_transfer(
        seed_user, seed_user["account"], to_account, seed_user["bootstrap_period"],
        amount=Decimal("500.00"), due_date=due_date,
    )


def _line(seed_user, amount, posted_on, account=None):
    """A bank line on *account*, checking unless said otherwise."""
    return a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount, posted_on=posted_on,
        description="THE BANK'S WORDS",
    )


class TestAPurchase:
    """``bought`` records a purchase or a refund."""

    def test_it_reads_back_as_asked(self, app, seed_user):
        """Every argument lands: the account, both days, the amount and the name."""
        del app
        savings = savings_of(seed_user)
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)

        made = bought(
            envelope, Decimal("40.25"), day_of(seed_user, 2), account=savings,
            bank_day=day_of(seed_user, 3), description="Kroger",
        )

        assert (made.kind, made.description, made.happened_on) == (
            Kind.PURCHASE, "Kroger", day_of(seed_user, 2),
        )
        assert made.sides == (
            Side(savings.id, None, BankDay(day_of(seed_user, 3), HowKnown.OWNER)),
        )
        assert made.shares == (Share(Plan(envelope.id), Decimal("40.25"), WhoSaid.OWNER),)
        assert events_of(envelope) == (made,)

    def test_a_refund_the_bank_has_not_shown(self, app, seed_user):
        """A negative amount is a refund, on the envelope's account, with no bank day."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)

        made = bought(envelope, Decimal("-7.10"), day_of(seed_user, 2))

        assert made.amount == Decimal("-7.10")
        assert made.side == Side(seed_user["account"].id, None, None)

    def test_on_a_card(self, app, seed_user):
        """A card is ticked CC, so the purchase is on it and still for the envelope."""
        del app
        card = add_card(seed_user)
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)

        made = bought(envelope, Decimal("40.25"), day_of(seed_user, 2), account=card)

        assert made.side == Side(card.id, None, None)
        assert made.shares == (Share(Plan(envelope.id), Decimal("40.25"), WhoSaid.OWNER),)

    def test_recorded_by_a_companion(self, app, seed_user, seed_companion):
        """The companion recorded it and the money is still the owner's."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)

        theirs = bought(
            envelope, Decimal("40.25"), day_of(seed_user, 2), by=seed_companion["user"],
        )
        own = bought(envelope, Decimal("12.00"), day_of(seed_user, 2))

        assert (theirs.record.owner_id, theirs.record.recorded_by_id) == (
            seed_user["user"].id, seed_companion["user"].id,
        )
        assert (own.record.owner_id, own.record.recorded_by_id) == (
            seed_user["user"].id, seed_user["user"].id,
        )


class TestPaid:
    """``paid`` closes a bill, a paycheck or an envelope."""

    def test_it_reads_back_as_asked(self, app, seed_user):
        """The owner's day, amount and account, each beside what the plan said."""
        del app
        savings = savings_of(seed_user)
        bill = a_plan(seed_user, "Electric", "120.00")

        made = paid(bill, on=day_of(seed_user, 1), amount=Decimal("118.40"), account=savings)

        assert (made.kind, made.description, made.happened_on) == (
            Kind.PAYMENT, "Electric", day_of(seed_user, 1),
        )
        assert made.side.account_id == savings.id
        assert made.shares == (Share(Plan(bill.id), Decimal("118.40"), WhoSaid.OWNER),)
        assert event_of(bill) == made

    def test_with_nothing_said_it_is_the_plan_today(self, app, seed_user):
        """A paycheck Received with no figure: what was planned, on today."""
        del app
        paycheck = a_plan(seed_user, "Salary", "2000.00", is_income=True)

        made = paid(paycheck)

        assert made.happened_on == display_today()
        assert made.side.account_id == seed_user["account"].id
        assert made.shares == (Share(Plan(paycheck.id), Decimal("2000.00"), WhoSaid.PLAN),)

    def test_closed_for_nothing_nothing_moved(self, app, seed_user):
        """A bill closed at $0.00 has no event."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")

        assert paid(bill, on=day_of(seed_user, 1), amount=Decimal("0.00")) is None
        assert bill.status.is_settled
        assert not events_of(bill)

    def test_an_envelope_closes_at_its_purchases(self, app, seed_user):
        """Its purchases are what moved, so closing it adds no event."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        made = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))

        assert paid(envelope, on=day_of(seed_user, 4)) is None
        assert envelope.status.is_settled
        assert events_of(envelope) == (made,)

    @pytest.mark.parametrize("what", ["amount", "account"])
    def test_what_an_envelope_with_purchases_drops_is_refused(self, app, seed_user, what):
        """Its purchases are the amount and name their accounts, and its door does not say so."""
        del app
        savings = savings_of(seed_user)
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        bought(envelope, Decimal("40.25"), day_of(seed_user, 2))

        with pytest.raises(AssertionError, match=f"did not close as asked: {what} "):
            paid(envelope, **{what: {"amount": Decimal("55.00"), "account": savings}[what]})

    def test_the_account_of_a_bill_closed_for_nothing_is_refused(self, app, seed_user):
        """Money that did not move left no account."""
        del app
        bill, savings = a_plan(seed_user, "Electric", "120.00"), savings_of(seed_user)

        with pytest.raises(AssertionError, match="did not close as asked: account "):
            paid(bill, amount=Decimal("0.00"), account=savings)

    def test_a_plan_already_paid_is_refused(self, app, seed_user):
        """The app ignores a second Paid, so a test asking for one is told."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")
        paid(bill, on=day_of(seed_user, 1))

        with pytest.raises(AssertionError, match="is paid already"):
            paid(bill, on=day_of(seed_user, 3))


class TestTransferred:
    """``transferred`` presses Paid on a transfer."""

    def test_it_reads_back_as_asked(self, app, seed_user):
        """The day and the amount, and both sides worked out from that day."""
        del app
        savings = savings_of(seed_user)
        transfer = _transfer(seed_user, savings)

        made = transferred(transfer, on=day_of(seed_user, 2), amount=Decimal("480.15"))

        worked_out = BankDay(day_of(seed_user, 2), HowKnown.WORKED_OUT)
        assert (made.kind, made.happened_on) == (Kind.TRANSFER, day_of(seed_user, 2))
        assert made.sides == (
            Side(seed_user["account"].id, None, worked_out), Side(savings.id, None, worked_out),
        )
        assert made.shares == (
            Share(Plan(transfer.id, is_transfer=True), Decimal("480.15"), WhoSaid.OWNER),
        )
        assert event_of(transfer) == made

    def test_with_nothing_said_it_is_the_plan_today(self, app, seed_user):
        """What was planned, on today."""
        del app
        transfer = _transfer(seed_user, savings_of(seed_user))

        made = transferred(transfer)

        assert made.happened_on == display_today()
        assert made.shares == (
            Share(Plan(transfer.id, is_transfer=True), Decimal("500.00"), WhoSaid.PLAN),
        )

    def test_a_card_counts_it_from_its_due_date(self, app, seed_user):
        """Due day 1 and sent day 4: it happened on day 4, and the card's side says day 1."""
        del app
        card = add_card(seed_user)
        transfer = _transfer(seed_user, card, due_date=day_of(seed_user, 1))

        made = transferred(transfer, on=day_of(seed_user, 4))

        assert made.happened_on == day_of(seed_user, 4)
        assert side_on(made, seed_user["account"]).bank_day == BankDay(
            day_of(seed_user, 4), HowKnown.WORKED_OUT,
        )
        assert side_on(made, card).bank_day == BankDay(
            day_of(seed_user, 1), HowKnown.WORKED_OUT,
        )

    def test_a_day_to_come_and_a_second_press_are_refused(self, app, seed_user):
        """Neither is a press the app would act on."""
        del app
        transfer = _transfer(seed_user, savings_of(seed_user))

        with pytest.raises(AssertionError, match="nobody can press Paid"):
            transferred(transfer, on=display_today() + timedelta(days=1))
        assert not events_of(transfer)

        transferred(transfer, on=day_of(seed_user, 2))
        with pytest.raises(AssertionError, match="is paid already"):
            transferred(transfer, on=day_of(seed_user, 3))


    def test_a_day_a_close_for_nothing_drops_is_refused(self, app, seed_user):
        """A transfer of $0.00 happened on no day."""
        del app
        transfer = _transfer(seed_user, savings_of(seed_user))

        with pytest.raises(AssertionError, match="did not close as asked: day "):
            transferred(transfer, on=day_of(seed_user, 2), amount=Decimal("0.00"))

    @pytest.mark.parametrize("asked", [date(2026, 1, 27), date(2026, 2, 2)])
    def test_one_repeating_on_a_cards_due_dates_happened_on_its_own(
        self, app, monkeypatch, seed_user, seed_periods, asked,
    ):
        """$800.00 due Jan 27, today Feb 2: a press today records Jan 27, so asking for today
        is refused, and asking for Jan 27 makes the same payment."""
        del app
        freeze_today(monkeypatch, date(2026, 2, 2))
        card = _card(seed_user)
        template = _works_out(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )
        _spend(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        due = _row(template, date(2026, 1, 27))

        if asked == date(2026, 2, 2):
            with pytest.raises(AssertionError, match="day 2026-02-02, and it is 2026-01-27"):
                transferred(due, on=asked)
        else:
            assert transferred(due, on=asked).amount == Decimal("800.00")
        assert event_of(due).happened_on == date(2026, 1, 27)


class TestReopened:
    """``reopened`` takes a paid plan's payment away and leaves the plan open."""

    def test_an_open_plan_is_refused(self, app, seed_user):
        """By the app itself: there is no payment to undo."""
        del app
        for plan in (
            a_plan(seed_user, "Electric", "120.00"), _transfer(seed_user, savings_of(seed_user)),
        ):
            with pytest.raises(ValidationError, match="there is no payment to undo"):
                reopened(plan)

    def test_a_bill_keeps_nothing_of_its_payment(self, app, seed_user):
        """Not the amount, the account or the day (step#6229)."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")
        made = paid(bill, on=day_of(seed_user, 1), amount=Decimal("118.40"))

        reopened(bill)

        assert not bill.status.is_settled
        assert not events_of(bill)
        assert event(made.ref) is None

    def test_a_bank_line_it_was_matched_to_is_free_again(self, app, seed_user):
        """The bank's -$120.00 waits to be matched once the payment it was is gone."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")
        line = _line(seed_user, "-120.00", day_of(seed_user, 4))
        matched(line, paid(bill, on=day_of(seed_user, 2)))

        reopened(bill)

        assert not events_of(bill)
        assert match_on(line.id) is None

    def test_a_transfer_keeps_nothing_on_either_side(self, app, seed_user):
        """One act, so both its sides go."""
        del app
        transfer = _transfer(seed_user, savings_of(seed_user))
        transferred(transfer, on=day_of(seed_user, 2))

        reopened(transfer)

        assert not transfer.status.is_settled
        assert not events_of(transfer)

    def test_an_envelope_keeps_its_purchases_alone(self, app, seed_user):
        """It never had a payment of its own."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        made = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))
        paid(envelope)

        reopened(envelope)

        assert not envelope.status.is_settled
        assert purchases_of(envelope) == (made,)


class TestMatched:
    """``matched`` says a bank line is one thing or several."""

    def test_a_purchase_and_a_payment_are_one_line(self, app, seed_user):
        """$40.25 and $120.00 are the bank's -$160.25, and both take its day."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        bill = a_plan(seed_user, "Electric", "120.00")
        purchase = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))
        payment = paid(bill, on=day_of(seed_user, 2))
        line = _line(seed_user, "-160.25", day_of(seed_user, 4))

        made = matched(line, purchase, payment)

        assert made == Match(
            account_id=seed_user["account"].id, line_ids=frozenset({line.id}),
            event_refs=frozenset({purchase.ref, payment.ref}), transfer_ids=frozenset(),
            filed_at_import=False,
        )
        took = BankDay(day_of(seed_user, 4), HowKnown.BANK)
        assert event_of(envelope).side.bank_day == took
        assert event_of(envelope).happened_on == day_of(seed_user, 2)
        assert event_of(bill).side.bank_day == took

    def test_an_open_bill_is_paid_by_its_line(self, app, seed_user):
        """The page offers the bill itself, and the match closes it on the bank's day."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")
        line = _line(seed_user, "-120.00", day_of(seed_user, 4))

        made = matched(line, bill)

        assert bill.status.is_settled
        assert made.event_refs == {event_of(bill).ref}
        assert event_of(bill).side.bank_day == BankDay(day_of(seed_user, 4), HowKnown.BANK)

    @pytest.mark.parametrize("sent_first", [True, False])
    def test_a_transfer_is_its_side_on_the_lines_account(self, app, seed_user, sent_first):
        """Checking's line is checking's side, whether the transfer was paid before or not."""
        del app
        savings = savings_of(seed_user)
        transfer = _transfer(seed_user, savings)
        what = transferred(transfer, on=day_of(seed_user, 2)) if sent_first else transfer

        made = matched(_line(seed_user, "-500.00", day_of(seed_user, 4)), what)

        assert (made.event_refs, made.transfer_ids) == (frozenset(), {transfer.id})
        moved = event_of(transfer)
        assert side_on(moved, seed_user["account"]).bank_day == BankDay(
            day_of(seed_user, 4), HowKnown.BANK,
        )
        assert side_on(moved, savings).bank_day.known is HowKnown.WORKED_OUT

    def test_a_transfer_is_its_side_on_the_account_it_reached(self, app, seed_user):
        """Savings' line is savings' side, and says nothing of when it left checking."""
        del app
        savings = savings_of(seed_user)
        transfer = _transfer(seed_user, savings)
        what = transferred(transfer, on=day_of(seed_user, 2))

        made = matched(_line(seed_user, "500.00", day_of(seed_user, 4), savings), what)

        assert (made.account_id, made.transfer_ids) == (savings.id, {transfer.id})
        moved = event_of(transfer)
        assert side_on(moved, savings).bank_day == BankDay(day_of(seed_user, 4), HowKnown.BANK)
        assert side_on(moved, seed_user["account"]).bank_day.known is HowKnown.WORKED_OUT

    def test_a_line_before_the_owners_day_moves_the_purchase(self, app, seed_user):
        """The owner said day 5 and the bank posted it on day 3, so it was made by day 3."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        purchase = bought(envelope, Decimal("40.25"), day_of(seed_user, 5))

        matched(_line(seed_user, "-40.25", day_of(seed_user, 3)), purchase)

        assert event_of(envelope).happened_on == day_of(seed_user, 3)
        assert event_of(envelope).side.bank_day == BankDay(day_of(seed_user, 3), HowKnown.BANK)


    def test_a_difference_agreed_to_is_the_banks_amount(self, app, seed_user):
        """$40.25 recorded, -$40.29 at the bank: 4 cents more left, so the purchase is $40.29."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        purchase = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))

        matched(
            _line(seed_user, "-40.29", day_of(seed_user, 3)), purchase,
            difference=Decimal("-0.04"),
        )

        [share] = event_of(envelope).shares
        assert (share.amount, share.said_by) == (Decimal("40.29"), WhoSaid.BANK)


class TestShown:
    """``shown`` makes the bank line and matches it in one."""

    def test_a_purchase_on_the_account_it_was_paid_from(self, app, seed_user):
        """The line is on savings, which paid, and not on the envelope's checking."""
        del app
        savings = savings_of(seed_user)
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        purchase = bought(
            envelope, Decimal("40.25"), day_of(seed_user, 2), account=savings,
        )

        made = shown(purchase, Decimal("-40.25"), day_of(seed_user, 4))

        assert (made.account_id, made.event_refs) == (savings.id, {purchase.ref})
        [line_id] = made.line_ids
        line = db.session.get(BankStatementLine, line_id)
        assert (line.account_id, line.amount, line.posted_on) == (
            savings.id, Decimal("-40.25"), day_of(seed_user, 4),
        )
        assert event_of(envelope).side.bank_day == BankDay(day_of(seed_user, 4), HowKnown.BANK)

    def test_an_open_bill_at_the_banks_amount(self, app, seed_user):
        """Planned at $120.00 and taken at $121.50: paid that day, at what the bank said."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")

        shown(bill, Decimal("-121.50"), day_of(seed_user, 4), difference=Decimal("-1.50"))

        assert bill.status.is_settled
        [share] = event_of(bill).shares
        assert (share.amount, share.said_by) == (Decimal("121.50"), WhoSaid.BANK)
        assert event_of(bill).side.bank_day == BankDay(day_of(seed_user, 4), HowKnown.BANK)

    def test_a_transfer_on_the_account_named(self, app, seed_user):
        """Savings' bank showed it, so checking's side is still worked out."""
        del app
        savings = savings_of(seed_user)
        transfer = _transfer(seed_user, savings)
        transferred(transfer, on=day_of(seed_user, 2))

        shown(transfer, Decimal("500.00"), day_of(seed_user, 4), account=savings)

        moved = event_of(transfer)
        assert side_on(moved, savings).bank_day == BankDay(day_of(seed_user, 4), HowKnown.BANK)
        assert side_on(moved, seed_user["account"]).bank_day.known is HowKnown.WORKED_OUT

    def test_a_transfer_with_no_account_named_fails(self, app, seed_user):
        """It has two, and only the test knows whose bank showed it."""
        del app
        transfer = _transfer(seed_user, savings_of(seed_user))

        with pytest.raises(AssertionError, match="say which account's bank showed"):
            shown(transfer, Decimal("500.00"), day_of(seed_user, 4))


class TestInBalance:
    """``in_balance`` ticks something on the list a typed balance opens."""

    def test_a_purchase_was_in_it(self, app, seed_user):
        """The purchase takes the balance's day and names it."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        purchase = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))

        made = in_balance(balance, purchase)

        assert made == event_of(envelope)
        assert made.ref == purchase.ref
        assert made.side == Side(
            seed_user["account"].id, balance.id,
            BankDay(day_of(seed_user, 5), HowKnown.BALANCE),
        )

    def test_an_open_bill_is_paid_by_its_tick(self, app, seed_user):
        """The tick closes it, inside the balance."""
        del app
        bill = a_plan(seed_user, "Electric", "120.00")
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))

        made = in_balance(balance, bill)

        assert bill.status.is_settled
        assert (made, made.kind, made.amount) == (
            event_of(bill), Kind.PAYMENT, Decimal("120.00"),
        )
        assert made.side == Side(
            seed_user["account"].id, balance.id,
            BankDay(day_of(seed_user, 5), HowKnown.BALANCE),
        )

    def test_an_open_transfer_is_paid_on_that_side(self, app, seed_user):
        """Checking's balance says when checking's money left, and nothing of savings'."""
        del app
        savings = savings_of(seed_user)
        transfer = _transfer(seed_user, savings)
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))

        made = in_balance(balance, transfer)

        assert made == event_of(transfer)
        assert side_on(made, seed_user["account"]) == Side(
            seed_user["account"].id, balance.id,
            BankDay(day_of(seed_user, 5), HowKnown.BALANCE),
        )
        assert side_on(made, savings) == Side(
            savings.id, None, BankDay(day_of(seed_user, 5), HowKnown.WORKED_OUT),
        )

    @pytest.mark.parametrize("what", ["a bill", "a purchase", "a payment into it"])
    def test_on_a_card_it_keeps_its_own_day(self, app, seed_user, what):
        """Dated day 2 and ticked on today's balance: the card had it on day 2, and the
        balance is how that is known.  The owner gave no day it was paid."""
        del app
        card = add_card(seed_user)
        ticked = None
        if what == "a purchase":
            plan = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
            ticked = bought(plan, Decimal("45.00"), day_of(seed_user, 2), account=card)
        elif what == "a bill":
            plan = a_plan(seed_user, "Gym", "45.00", account=card, due_date=day_of(seed_user, 2))
        else:
            plan = _transfer(seed_user, card, due_date=day_of(seed_user, 2))
        balance = an_assertion(seed_user, observed_on=display_today(), account=card)

        made = in_balance(balance, ticked or plan)

        assert made == event_of(plan)
        assert side_on(made, card) == Side(
            card.id, balance.id, BankDay(day_of(seed_user, 2), HowKnown.BALANCE),
        )
        if ticked:
            assert made.happened_on == day_of(seed_user, 2)
        else:
            with pytest.raises(WrongDay, match="ask the side's bank_day"):
                _ = made.happened_on

    def test_what_its_list_does_not_offer_is_refused(self, app, seed_user):
        """A purchase the bank had taken, and any older balance's list."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        taken = bought(
            envelope, Decimal("40.25"), day_of(seed_user, 2), bank_day=day_of(seed_user, 3),
        )
        waiting = bought(envelope, Decimal("8.40"), day_of(seed_user, 2))
        older = an_assertion(seed_user, observed_on=day_of(seed_user, 4))
        latest = an_assertion(seed_user, observed_on=day_of(seed_user, 5))

        with pytest.raises(AssertionError, match="does not offer"):
            in_balance(latest, taken)
        with pytest.raises(AssertionError, match="is not the last typed"):
            in_balance(older, waiting)
        assert purchases_of(envelope) == (taken, waiting)


class TestPlanted:
    """``planted`` writes what no door makes, and nothing else."""

    def test_a_purchase_on_a_paycheck_reads_back_as_asked(self, app, seed_user):
        """The door refuses it, and the tables hold it."""
        del app
        savings = savings_of(seed_user)
        paycheck = a_plan(seed_user, "Salary", "2000.00", is_income=True)
        with pytest.raises(ValidationError):
            bought(paycheck, Decimal("15.00"), day_of(seed_user, 2))
        assert not paycheck.entries

        made = planted(
            paycheck, Decimal("15.00"), day_of(seed_user, 2), account=savings,
            bank_day=day_of(seed_user, 3), description="Union dues",
            reason="a reader meets a purchase on an income row",
        )

        assert (made.kind, made.description, made.happened_on) == (
            Kind.PURCHASE, "Union dues", day_of(seed_user, 2),
        )
        assert made.sides == (
            Side(savings.id, None, BankDay(day_of(seed_user, 3), HowKnown.OWNER)),
        )
        assert made.shares == (Share(Plan(paycheck.id), Decimal("15.00"), WhoSaid.OWNER),)
        assert events_of(paycheck) == (made,), "and the plan's loaded list holds it"

    def test_what_the_door_takes_is_refused(self, app, seed_user):
        """A bare row the app could have written is sent to the app's door."""
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)

        with pytest.raises(AssertionError, match=r"record it with bought\(\)"):
            planted(envelope, Decimal("15.00"), day_of(seed_user, 2), reason="none")

    def test_no_reason_is_refused(self, app, seed_user):
        """An empty reason writes nothing."""
        del app
        paycheck = a_plan(seed_user, "Salary", "2000.00", is_income=True)

        with pytest.raises(AssertionError, match="say why"):
            planted(paycheck, Decimal("15.00"), day_of(seed_user, 2), reason=" ")
        assert not all_events()


def test_no_act_commits(app, seed_user):
    """What an act wrote goes with the transaction, so the test owns when it is kept.

    Four events: the purchase, the electric bill, the transfer and the planted one.  The rent's
    payment went with its undo.
    """
    del app
    savings = savings_of(seed_user)
    envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
    bill, rent = a_plan(seed_user, "Electric", "120.00"), a_plan(seed_user, "Rent", "900.00")
    paycheck = a_plan(seed_user, "Salary", "2000.00", is_income=True)
    transfer = _transfer(seed_user, savings)
    line = _line(seed_user, "-120.00", day_of(seed_user, 4))
    balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))
    db.session.commit()

    bought(envelope, Decimal("40.25"), day_of(seed_user, 2))
    matched(line, paid(bill, on=day_of(seed_user, 2)))
    in_balance(balance, rent)
    reopened(rent)
    transferred(transfer, on=day_of(seed_user, 2))
    planted(paycheck, Decimal("15.00"), day_of(seed_user, 2), reason="every act runs here")
    assert len(all_events()) == 4
    db.session.rollback()

    assert db.session.execute(
        text("SELECT count(*) FROM budget.transaction_entries"),
    ).scalar_one() == 0
