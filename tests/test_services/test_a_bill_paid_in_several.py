"""
Shekel Budget App -- a bill paid in several payments: each is corrected and taken back by itself

step#6239.  A bill holds as many payments as it was paid in, and is finished when its owner says
so.  Everything that took a paid bill to hold one payment is asked here of one that holds two.
What a bill paid in part still comes to is ``test_a_bill_paid_in_part``'s.

**The example**: Electric, ``$120.00``, due Jan 16, with ``$70.00`` of it paid on Jan 17 and the
``$50.00`` left on Jan 20; read on Jan 20.  **The calendar** is ``seed_periods``': paydays Jan 2,
Jan 16, Jan 30 and fortnightly on.  Checking starts at $1,000.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum, TxnTypeEnum
from app.exceptions import PayPeriodLocked, ValidationError
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transaction import Transaction
from app.services import (
    pay_period_admin,
    spending_analysis,
    status_seam,
    transaction_service,
)
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.grid_view_service import drawn_status
from app.services.leftover_setting_service import AnswerSave, save_answer
from tests._card_terms import a_visa
from tests._cards import DRAWN_CREDIT, DRAWN_PAID, add_savings
from tests._carried_envelopes import press_carry_forward
from tests._electric_in_parts import (
    FIFTY,
    JAN_16,
    JAN_17,
    JAN_20,
    JAN_29,
    SEVENTY,
    electric_planned,
    held,
    left_of,
    paychecks_end,
    read_pass,
    seventy_paid,
    stands_at,
)
from tests._events import (
    bought,
    in_balance,
    match_on,
    matched,
    paid,
    paid_in_part,
    payments_of,
    reopened,
    taken_back,
    unmatched,
)
from tests._reconcile_ticks import balance_typed_for
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    freeze_today,
    generate_row_of,
    make_expense_template,
    make_income_template,
)

_JAN_19 = date(2026, 1, 19)

_NOTHING = Decimal("0.00")


@pytest.fixture(name="part_paid")
def _part_paid(seed_user, seed_periods, monkeypatch):
    """Electric with $70.00 of its $120.00 paid on Jan 17, read on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    return seventy_paid(electric_planned(seed_user, seed_periods))


@pytest.fixture(name="in_two")
def _in_two(part_paid):
    """Electric paid in full: $70.00 on Jan 17, and Paid pressed on Jan 20 for the $50.00."""
    paid(part_paid, on=JAN_20)
    db.session.commit()
    return part_paid


def _save(row, day=None, **stated):
    """Save paid *row*'s popup, stating *day* and what else the record is to say."""
    transaction_service.apply_requested_status(
        row, row.status_id, settle_day=None if day is None else an_entered_day(day),
        stated=transaction_service.StatedRecord(**stated),
    )
    db.session.commit()


class TestPaid:
    """Paid records what remains, beside what was paid before, and finishes the bill."""

    def test_it_adds_the_fifty_that_was_left(self, in_two):
        """$70.00 on Jan 17 stays, $50.00 joins it on Jan 20: 1000 - 70 - 50 = $880.00."""
        assert held(in_two) == [(JAN_17, SEVENTY), (JAN_20, FIFTY)]
        assert stands_at(in_two, StatusEnum.DONE)
        assert (left_of(in_two), paychecks_end(in_two)) == (_NOTHING, Decimal("880.00"))
        assert in_two.closed_on is None
        assert status_seam.day_on_record(in_two).day == JAN_20, "the day it was paid in full"

    def test_a_figure_typed_is_what_this_payment_was(self, part_paid):
        """$64.10 typed for the last part: it cost $134.10 in all, 1000 - 134.10 = $865.90."""
        paid(part_paid, on=JAN_20, amount=Decimal("64.10"))
        db.session.commit()

        assert held(part_paid) == [(JAN_17, SEVENTY), (JAN_20, Decimal("64.10"))]
        assert paychecks_end(part_paid) == Decimal("865.90")

    def test_with_nothing_left_it_records_nothing_and_says_the_day(self, part_paid):
        """$120.00 paid by Jan 19, marked Paid on Jan 20: closed that day, on what it holds.

        Reopened, both payments stay and $880.00 stands throughout (comment 6984).
        """
        paid_in_part(part_paid, FIFTY, on=_JAN_19)
        db.session.commit()
        both = [(JAN_17, SEVENTY), (_JAN_19, FIFTY)]

        assert paid(part_paid, on=JAN_20) is None
        db.session.commit()

        assert (held(part_paid), part_paid.closed_on) == (both, JAN_20)
        assert status_seam.day_on_record(part_paid).day == JAN_20
        assert paychecks_end(part_paid) == Decimal("880.00")

        reopened(part_paid)
        db.session.commit()

        assert (held(part_paid), part_paid.closed_on) == (both, None)
        assert stands_at(part_paid, StatusEnum.PROJECTED)
        assert (left_of(part_paid), paychecks_end(part_paid)) == (_NOTHING, Decimal("880.00"))


def _by_paid(_seed_user, row):
    """Paid, naming no account."""
    transaction_service.settle_transaction(row)


def _by_paid_from_checking(seed_user, row):
    """Paid with "Paid from" as the popup opens it, on the bill's own account."""
    transaction_service.settle_transaction(row, tender_account_id=seed_user["account"].id)


def _by_a_bank_line(seed_user, row):
    """Checking's own statement shows the $50.00."""
    matched(a_bank_line(
        seed_user, an_import(seed_user), amount="-50.00", posted_on=_JAN_19,
        description="CITY ELECTRIC",
    ), row)


def _by_a_tick(seed_user, row):
    """The balance typed for checking on Jan 20 has it."""
    typed = balance_typed_for(seed_user["account"].id, JAN_20)
    in_balance(db.session.get(AccountAnchorHistory, typed.anchor_id), row)


class TestTheFirstPartFromElsewhere:
    """What is left comes out of the bill's own account, wherever the first part came from."""

    @pytest.mark.parametrize("press", [
        _by_paid, _by_paid_from_checking, _by_a_bank_line, _by_a_tick,
    ])
    @pytest.mark.parametrize("other", [add_savings, a_visa])
    def test_the_rest_leaves_checking(
        self, seed_user, seed_periods, monkeypatch, other, press,
    ):
        """$70.00 from savings, or on the Visa, and $50.00 left of a bill on checking.

        Checking was to end at 1000 - 50 = $950.00, and does: the $1,000.00 typed for the tick
        checks the records and moves nothing (ruling#5020).  It reads Paid, since the bill is not
        all on the card, and the other account's balance does not move.
        """
        freeze_today(monkeypatch, JAN_20)
        first_from = other(seed_user)
        row = electric_planned(seed_user, seed_periods)
        paid_in_part(row, SEVENTY, on=JAN_17, account=first_from)
        db.session.commit()
        assert paychecks_end(row) == Decimal("950.00"), "precondition: the forecast"
        before = cash_balance_at(first_from, read_pass(row), JAN_29)

        press(seed_user, row)
        db.session.commit()

        assert [
            (one.side.account_id, abs(one.amount)) for one in payments_of(row)
        ] == [(first_from.id, SEVENTY), (seed_user["account"].id, FIFTY)]
        assert stands_at(row, StatusEnum.DONE)
        assert drawn_status(row) == DRAWN_PAID
        assert paychecks_end(row) == Decimal("950.00")
        assert cash_balance_at(first_from, read_pass(row), JAN_29) == before

    def test_the_rest_of_a_bill_on_the_card_keeps_its_day(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$70.00 of a bill on the Visa came from checking: the $50.00 is the Visa's from Jan 16.

        A charge counts from the bill's own date, as Credit's does, and not from today.
        """
        freeze_today(monkeypatch, JAN_20)
        card = a_visa(seed_user)
        row = add_txn(
            db.session, seed_user, seed_periods[1], "Electric", "120.00", due_date=JAN_16,
            account=card,
        )
        paid_in_part(row, SEVENTY, on=JAN_17, account=seed_user["account"])

        transaction_service.settle_transaction(row)
        db.session.commit()

        assert {
            (one.side.account_id, abs(one.amount), one.happened_on) for one in payments_of(row)
        } == {
            (seed_user["account"].id, SEVENTY, JAN_17), (card.id, FIFTY, JAN_16),
        }


class TestOnACard:
    """A bill reads Credit only when all of it went on one card (comment 6985)."""

    def test_the_rest_put_on_a_card_reads_paid(self, seed_user, part_paid):
        """$70.00 from checking, $50.00 on the Visa: checking 1000 - 70 = $930.00, the Visa -50."""
        card = a_visa(seed_user)
        transaction_service.mark_as_credit(part_paid)
        db.session.commit()

        assert [
            (one.side.account_id, abs(one.amount)) for one in payments_of(part_paid)
        ] == [(seed_user["account"].id, SEVENTY), (card.id, FIFTY)]
        assert drawn_status(part_paid) == DRAWN_PAID
        ctx = read_pass(part_paid)
        assert cash_balance_at(seed_user["account"], ctx, JAN_20) == Decimal("930.00")
        assert cash_balance_at(card, ctx, JAN_20) == -FIFTY

    def test_all_of_it_on_one_card_reads_credit(self, seed_user, seed_periods, monkeypatch):
        """$70.00 and $50.00 on the Visa, and none of checking's."""
        freeze_today(monkeypatch, JAN_20)
        card = a_visa(seed_user)
        row = add_txn(
            db.session, seed_user, seed_periods[1], "Electric", "120.00", due_date=JAN_16,
        )
        paid_in_part(row, SEVENTY, on=JAN_17, account=card)
        transaction_service.mark_as_credit(row)
        db.session.commit()

        assert drawn_status(row) == DRAWN_CREDIT
        assert paychecks_end(row) == Decimal("1000.00")


class TestCorrectingOne:
    """A day, a figure or an account is one payment's."""

    def test_the_one_named_changes_and_the_other_stays(self, in_two):
        """The $70.00 was $65.00 on Jan 16: 1000 - 65 - 50 = $885.00, and it is still Paid."""
        first, _second = payments_of(in_two)

        _save(in_two, JAN_16, figure=Decimal("65.00"), payment_id=first.ref)

        assert held(in_two) == [(JAN_16, Decimal("65.00")), (JAN_20, FIFTY)]
        assert stands_at(in_two, StatusEnum.DONE)
        assert paychecks_end(in_two) == Decimal("885.00")

    @pytest.mark.parametrize(("day", "figure"), [
        (_JAN_19, None), (None, Decimal("65.00")),
    ], ids=["day", "figure"])
    def test_with_none_named_it_is_refused(self, in_two, day, figure):
        """A page that means the whole bill would put one day, or one figure, on each."""
        with pytest.raises(ValidationError, match=r"Electric holds 2 payments\. Open it and pick"):
            _save(in_two, day, figure=figure)
        db.session.rollback()

        assert held(in_two) == [(JAN_17, SEVENTY), (JAN_20, FIFTY)]

    def test_a_save_that_states_nothing_of_the_money_changes_none(self, in_two):
        """Its name saved again, say: both days stand and its version does not move."""
        before = in_two.version_id

        _save(in_two)

        assert held(in_two) == [(JAN_17, SEVENTY), (JAN_20, FIFTY)]
        assert in_two.version_id == before

    def test_one_of_several_cannot_be_nothing(self, in_two):
        """The bill would stay Paid with $50.00 of it owed to nobody."""
        with pytest.raises(ValidationError) as refused:
            _save(in_two, figure=_NOTHING, payment_id=payments_of(in_two)[1].ref)
        db.session.rollback()

        assert str(refused.value) == (
            "Electric holds another payment, so its amount cannot be $0.00. If no money moved, "
            "undo the payment; if it did, type what it was."
        )
        assert held(in_two) == [(JAN_17, SEVENTY), (JAN_20, FIFTY)]

    def test_one_already_gone_is_said_to_be(self, in_two):
        """A page that names a payment another tab took back."""
        first, _second = payments_of(in_two)
        taken_back(first)
        paid(in_two, on=JAN_20)
        db.session.commit()

        with pytest.raises(ValidationError, match="Electric no longer holds that payment"):
            _save(in_two, _JAN_19, payment_id=first.ref)


class TestTakingOneBack:
    """Any payment taken back opens the bill, and the others stay (comment 6930)."""

    @pytest.mark.parametrize(("which", "stays"), [
        (0, (JAN_20, FIFTY)), (1, (JAN_17, SEVENTY)),
    ], ids=["the-first", "the-last"])
    def test_the_bill_waits_for_it_again(self, in_two, which, stays):
        """What stays has left checking and the rest is to come: $880.00 either way."""
        gone = payments_of(in_two)[which]

        taken_back(gone)
        db.session.commit()

        assert held(in_two) == [stays]
        assert stands_at(in_two, StatusEnum.PROJECTED)
        assert (left_of(in_two), paychecks_end(in_two)) == (
            abs(gone.amount), Decimal("880.00"),
        )

    def test_one_of_an_open_bill(self, part_paid):
        """The $70.00 did not happen: $120.00 is to come, and a page drawn before is told."""
        before = part_paid.version_id

        taken_back(payments_of(part_paid)[0])
        db.session.commit()

        assert not held(part_paid)
        assert left_of(part_paid) == Decimal("120.00")
        assert part_paid.version_id > before

    def test_with_none_named_of_two_it_is_refused(self, in_two):
        """Undo pressed on a page that drew one payment, on a bill that holds two."""
        with pytest.raises(ValidationError, match=r"Electric holds 2 payments\."):
            reopened(in_two)
        db.session.rollback()

        assert held(in_two) == [(JAN_17, SEVENTY), (JAN_20, FIFTY)]

    def test_with_none_named_of_an_open_bill_it_is_refused(self, part_paid):
        """It is not paid, so there is no paying to undo."""
        with pytest.raises(ValidationError):
            reopened(part_paid)
        db.session.rollback()

        assert held(part_paid) == [(JAN_17, SEVENTY)]


def test_a_tick_in_a_balance_is_of_the_payment_it_makes(seed_user, part_paid):
    """$50.00 ticked in the balance typed for Jan 20: the $70.00 of Jan 17 is not in it too."""
    typed = balance_typed_for(seed_user["account"].id, JAN_20)
    in_balance(db.session.get(AccountAnchorHistory, typed.anchor_id), part_paid)
    db.session.commit()

    assert [
        (abs(one.amount), one.side.in_balance_id) for one in payments_of(part_paid)
    ] == [(SEVENTY, None), (FIFTY, typed.anchor_id)]


class TestAMatch:
    """A bank line is one payment of the bill, and undoing it is about that one."""

    @staticmethod
    def _line(seed_user, amount, on):
        """A line of checking's own statement."""
        return a_bank_line(
            seed_user, an_import(seed_user), amount=amount, posted_on=on,
            description="CITY ELECTRIC",
        )

    def test_undoing_the_one_that_finished_a_bill_opens_it(self, seed_user, part_paid):
        """finding#6439: the bank's $50.00 finished it, so without it $50.00 is owed again.

        The $70.00 typed by hand stays.  Left Paid, the bill would have held $70.00 of $120.00
        and the forecast read $930.00, $50.00 too high.
        """
        line = self._line(seed_user, "-50.00", _JAN_19)
        match = matched(line, part_paid)
        db.session.commit()
        assert [abs(one.amount) for one in payments_of(part_paid)] == [SEVENTY, FIFTY]
        assert match.event_refs == {payments_of(part_paid)[1].ref}
        assert stands_at(part_paid, StatusEnum.DONE)

        unmatched(match)
        db.session.commit()

        assert match_on(line.id) is None
        assert held(part_paid) == [(JAN_17, SEVENTY)]
        assert stands_at(part_paid, StatusEnum.PROJECTED)
        assert (left_of(part_paid), paychecks_end(part_paid)) == (FIFTY, Decimal("880.00"))

    @pytest.mark.parametrize("finished", [False, True], ids=["open", "paid"])
    def test_undoing_one_of_a_payment_he_typed_leaves_it_and_the_bill(
        self, seed_user, part_paid, finished,
    ):
        """The $70.00 is his own word with or without the line, so nothing becomes unpaid."""
        if finished:
            paid(part_paid, on=JAN_20)
        before = (held(part_paid), part_paid.status_id)
        match = matched(self._line(seed_user, "-70.00", _JAN_19), payments_of(part_paid)[0])
        db.session.commit()
        assert part_paid.status_id == before[1]

        unmatched(match)
        db.session.commit()

        assert (held(part_paid), part_paid.status_id) == before
        assert paychecks_end(part_paid) == Decimal("880.00")


class TestOnTime:
    """A bill is paid on the day of its last payment, once it is finished (comment 6986)."""

    def test_it_is_timed_by_its_last_payment(self, in_two):
        """Due Jan 16, $50.00 on Jan 20: one bill, 4 days late, whatever the $70.00 was."""
        assert spending_analysis.payment_timeliness_from_txns([in_two]) == {
            "total_bills_paid": 1, "paid_on_time": 0, "paid_late": 1,
            "avg_days_before_due": Decimal("-4.00"),
        }

    def test_one_not_finished_is_not_counted(self, part_paid):
        """$70.00 of it is no bill paid."""
        assert spending_analysis.payment_timeliness_from_txns([part_paid]) is None


class TestWhatWouldLoseThePayment:
    """An open bill can hold money, so what was refused for a purchase is for a payment."""

    def test_it_is_not_cancelled(self, part_paid):
        """$70.00 left the bank, whatever becomes of the other $50.00."""
        with pytest.raises(ValidationError) as refused:
            transaction_service.apply_requested_status(
                part_paid, ref_cache.status_id(StatusEnum.CANCELLED),
            )
        db.session.rollback()

        assert str(refused.value) == (
            "Electric has $70.00 paid toward it, so it cannot be cancelled. If that did not "
            "happen, take it back, then cancel. If it did and nothing more is to come, change "
            "its amount to $70.00 and mark it paid."
        )
        assert stands_at(part_paid, StatusEnum.PROJECTED)

    def test_nor_is_a_deposit(self, seed_user, seed_periods, monkeypatch):
        """The same of $70.00 received of $120.00, in a deposit's words."""
        freeze_today(monkeypatch, JAN_20)
        refund = add_txn(
            db.session, seed_user, seed_periods[1], "Refund", "120.00", is_income=True,
        )
        paid_in_part(refund, SEVENTY, on=JAN_17)
        db.session.commit()

        with pytest.raises(ValidationError) as refused:
            transaction_service.apply_requested_status(
                refund, ref_cache.status_id(StatusEnum.CANCELLED),
            )
        db.session.rollback()

        assert str(refused.value) == (
            "Refund has $70.00 received toward it, so it cannot be cancelled. If that did not "
            "happen, take it back, then cancel. If it did and nothing more is to come, change "
            "its amount to $70.00 and mark it received."
        )
        assert stands_at(refund, StatusEnum.PROJECTED)

    def test_a_delete_names_it(self, part_paid):
        """Refused where the page named nothing; gone with its $70.00 where it named it."""
        going = transaction_service.preview_deletion(part_paid)
        assert [(one.amount, one.moved_on) for one in going.payments] == [(SEVENTY, JAN_17)]

        with pytest.raises(ValidationError) as refused:
            transaction_service.delete_transaction(part_paid, part_paid.user_id)
        db.session.rollback()
        assert "Electric now holds 1 payment the page did not name (1/17)." in str(refused.value)

        row_id, checking = part_paid.id, part_paid.account
        transaction_service.delete_transaction(
            part_paid, part_paid.user_id, named=going.named,
        )
        db.session.commit()

        assert db.session.get(Transaction, row_id) is None
        assert cash_balance_at(
            checking, BalanceContext.build(checking.user_id), JAN_29,
        ) == Decimal("1000.00")

    def test_its_paycheck_is_not_rebuilt(self, seed_user, seed_periods, part_paid):
        """The refusal names the payment as one, in ruling R-PC116's words."""
        with pytest.raises(PayPeriodLocked) as refused:
            pay_period_admin.truncate_pay_periods(
                seed_user["user"].id, seed_periods[0].id, confirm_discard=True,
            )
        db.session.rollback()

        assert str(refused.value) == (
            "The 2026-01-16 paycheck holds 1 payment you entered (Electric's payment, $70.00). "
            "Remove or move it first."
        )
        assert held(part_paid) == [(JAN_17, SEVENTY)]

    def test_nor_is_one_with_a_purchase_beside_it(self, seed_user, seed_periods, part_paid):
        """Both kinds in one paycheck are "payments or purchases", the ruling's own words."""
        groceries = add_txn(
            db.session, seed_user, seed_periods[1], "Groceries", "300.00", is_envelope=True,
        )
        bought(groceries, Decimal("87.43"), JAN_17, description="Kroger")
        db.session.commit()

        with pytest.raises(PayPeriodLocked) as refused:
            pay_period_admin.truncate_pay_periods(
                seed_user["user"].id, seed_periods[0].id, confirm_discard=True,
            )
        db.session.rollback()

        assert str(refused.value) == (
            "The 2026-01-16 paycheck holds 2 payments or purchases you entered (Electric's "
            "payment, $70.00; Kroger, $87.43, in Groceries). Remove or move them first."
        )
        assert held(part_paid) == [(JAN_17, SEVENTY)]


class TestARepeatingBill:
    """The same of a bill that repeats, whose item can be changed under it."""

    @pytest.fixture(name="monthly")
    def _monthly(self, seed_user, seed_periods, monkeypatch):
        """Internet, $120.00 every paycheck, $70.00 of the Jan 16 one paid on Jan 17."""
        freeze_today(monkeypatch, JAN_20)
        row = generate_row_of(
            make_expense_template(db.session, seed_user, amount="120.00", name="Internet"),
            seed_periods[1],
        )
        paid_in_part(row, SEVENTY, on=JAN_17)
        db.session.commit()
        return row

    @staticmethod
    def _becomes(item, type_, answer):
        """Save *item* as *type_* from the Jan 16 paycheck on."""
        save_answer(item, AnswerSave(
            answer_id=ref_cache.leftover_answer_id(answer), type_id=ref_cache.txn_type_id(type_),
            payday=JAN_16,
        ))
        db.session.commit()

    def test_it_does_not_become_income(self, monthly):
        """Its $70.00 paid would read as $70.00 received: checking $140.00 too high."""
        with pytest.raises(ValidationError) as refused:
            self._becomes(
                monthly.template, TxnTypeEnum.INCOME, LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
            )
        db.session.rollback()

        assert str(refused.value) == (
            '"Internet" holds a payment in the Jan 16 paycheck, so it can\'t become income. '
            "Add the income as an item of its own."
        )
        assert monthly.template.transaction_type_id == monthly.transaction_type_id
        assert monthly.is_expense

    def test_nor_does_a_deposit_become_a_bill(self, seed_user, seed_periods, monkeypatch):
        """$70.00 received of $120.00 would read as $70.00 paid."""
        freeze_today(monkeypatch, JAN_20)
        row = generate_row_of(
            make_income_template(db.session, seed_user, amount="120.00", name="Side work"),
            seed_periods[1],
        )
        paid_in_part(row, SEVENTY, on=JAN_17)
        db.session.commit()

        with pytest.raises(ValidationError) as refused:
            self._becomes(
                row.template, TxnTypeEnum.EXPENSE, LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
            )
        db.session.rollback()

        assert str(refused.value) == (
            '"Side work" holds a deposit in the Jan 16 paycheck, so it can\'t become an expense. '
            "Add the expense as an item of its own."
        )
        assert row.is_income

    def test_a_paid_one_keeps_the_type_it_was_paid_as(self, monthly):
        """Paid, it holds nothing the item's new type reaches: the $120.00 stays money out.

        Checking on Jan 29: 1000 - 70 - 50 = $880.00, before the item is income and after.
        """
        paid(monthly, on=JAN_20)
        db.session.commit()
        assert cash_balance_at(monthly.account, read_pass(monthly), JAN_29) == Decimal("880.00")

        self._becomes(monthly.template, TxnTypeEnum.INCOME, LeftoverAnswerEnum.UNPAID_UNTIL_PAID)

        assert monthly.template.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.INCOME)
        assert monthly.is_expense
        assert cash_balance_at(monthly.account, read_pass(monthly), JAN_29) == Decimal("880.00")

    def test_carried_forward_it_goes_with_what_is_left(self, seed_user, seed_periods, monthly):
        """$50.00 moves to the Jan 30 paycheck; the $70.00 stays spent on Jan 17.

        Checking on Jan 29: 1000 - 70 = $930.00.  On Feb 12, the end of the next paycheck, the
        $50.00 has gone too: $880.00.
        """
        assert press_carry_forward(seed_user, seed_periods[1], seed_periods[2]) == 1

        assert monthly.pay_period_id == seed_periods[2].id
        assert (held(monthly), left_of(monthly)) == ([(JAN_17, SEVENTY)], FIFTY)
        ctx = read_pass(monthly)
        assert [
            cash_balance_at(monthly.account, ctx, day) for day in (JAN_29, date(2026, 2, 12))
        ] == [Decimal("930.00"), Decimal("880.00")]
