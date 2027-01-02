"""Two items of one name made one row: which stays, what it says, and what stops it (step#6532).

ruling#8003 ("4B"), and the Decisions on step#6532 that fill it in.

**The example**: Reader, $9.99 each paycheck from the current one on, a bill or spending money;
and a one-time Kobo row of purchases, renamed Reader, in the same category and account.  The
fixture's paychecks are ten, and today is in the fifth (``paychecks[4]``).
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.item_join import join_for
from app.services.item_of_a_name import ItemName
from app.utils.dates import day_with_year_if_not_this
from app.utils.leftover import LeftoverChange, LeftoverSetting
from tests._cards import add_card
from tests._carried_envelopes import answer_from, press_carry_forward, spend_on_payday
from tests._events import bought, events_of, paid
from tests._every_balance import every_balance
from tests._plans import savings_of
from tests._recurring_items import moved_to
from tests._statement_rows import a_rule
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    resolved_amount,
)

BILL = LeftoverAnswerEnum.UNPAID_UNTIL_PAID
BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
CARRIES = LeftoverAnswerEnum.CARRIES_OVER


@pytest.fixture(name="paychecks")
def _paychecks(seed_periods_today):
    """The ten, today in the fifth."""
    return seed_periods_today


@pytest.fixture(name="add")
def _add(seed_user):
    """Adds a purchase by itself: its paycheck, its amount, and the row it goes in."""
    def add(period, amount, name="Kobo", **item):
        row = one_off_row_of(
            period, name=name, amount=amount, user_id=seed_user["user"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            **{
                "account_id": seed_user["account"].id,
                "category_id": seed_user["categories"]["Groceries"].id, **item,
            },
        )
        db.session.commit()
        return row
    return add


def _reader(seed_user, *periods, **item):
    """The Reader that repeats, with a row in each of *periods*."""
    reader = make_expense_template(
        db.session, seed_user, name="Reader", amount="9.99", category_key="Groceries", **item,
    )
    for period in periods:
        generate_row_of(reader, period)
    db.session.commit()
    return reader


def _joining(saved, there, paychecks):
    """The join that saving *saved* under *there*'s name asks for."""
    join = join_for(saved, ItemName.of(there), this_payday=paychecks[4].start_date)
    assert (join.saved, join.there) == (saved, there)
    return join


def _said(period):
    """A paycheck, as a sentence names it."""
    return f"the {day_with_year_if_not_this(period.start_date)} paycheck"


def _rows_of(item_id):
    """What an item's rows read, by paycheck."""
    db.session.expire_all()
    return [
        (row.name, resolved_amount(row)) for row in
        db.session.query(Transaction).filter_by(template_id=item_id)
        .order_by(Transaction.pay_period_id, Transaction.id)
    ]


class TestWhichStays:
    """The one that repeats, else the one that had the name."""

    def test_one_that_repeats_whichever_is_saved(self, seed_user, paychecks, add):
        """Renamed to a bill's name or a bill given its name, the one-time row goes."""
        reader, kobo = _reader(seed_user, paychecks[4]), add(paychecks[4], "12.99").template

        for saved, there in ((kobo, reader), (reader, kobo)):
            join = _joining(saved, there, paychecks)
            assert (join.stays, join.goes, join.refusal()) == (reader, kobo, None)

    def test_neither_repeats(self, paychecks, add):
        """The row that had the name stays, though the other is newer."""
        books, kobo = add(paychecks[4], "20.00", "Books"), add(paychecks[4], "12.99")

        join = _joining(kobo.template, books.template, paychecks)

        assert (join.stays, join.goes) == (books.template, kobo.template)

    def test_a_name_nothing_else_has(self, paychecks, add):
        """Its own is no other's."""
        kobo = add(paychecks[4], "12.99").template

        assert join_for(
            kobo, ItemName.of(kobo), this_payday=paychecks[4].start_date,
        ) is None


class TestTheJoinedRow:
    """Every purchase is in it as it was, and the other row is gone."""

    def test_each_purchase_is_as_it_was(self, seed_user, paychecks, add):
        """$12.99 paid and $25.00 to pay beside the $9.99 bill: no balance moves."""
        reader = _reader(seed_user, paychecks[4])
        was_paid, waiting = add(paychecks[2], "12.99"), add(paychecks[4], "25.00")
        paid(was_paid, on=paychecks[2].start_date)
        db.session.commit()
        kobo_id, drawn_at = was_paid.template_id, waiting.version_id
        payment, balances = events_of(was_paid), every_balance(seed_user, paychecks)

        _joining(was_paid.template, reader, paychecks).make()
        db.session.commit()

        assert _rows_of(reader.id) == [
            ("Reader", Decimal("12.99")), ("Reader", Decimal("9.99")),
            ("Reader", Decimal("25.00")),
        ]
        assert db.session.get(TransactionTemplate, kobo_id) is None
        assert events_of(was_paid) == payment
        assert every_balance(seed_user, paychecks) == balances
        assert waiting.changed_since(drawn_at)

    def test_money_carried_from_one_to_the_other_goes_with_them(self, seed_user, paychecks, add):
        """$40.00 with $12.99 spent: the next paycheck's $27.01 is still what was left of it."""
        reader = _reader(seed_user, paychecks[4], is_envelope=True)
        first = add(paychecks[3], "40.00", is_envelope=True)
        spend_on_payday(first, "12.99")
        assert press_carry_forward(seed_user, paychecks[3], paychecks[4]) == 1
        holds, balances = first.rolled_into, every_balance(seed_user, paychecks)
        assert resolved_amount(holds) == Decimal("27.01")

        _joining(first.template, reader, paychecks).make()
        db.session.commit()

        assert first.template_id == holds.template_id == reader.id
        assert first.rolled_into is holds
        assert resolved_amount(holds) == Decimal("27.01")
        assert every_balance(seed_user, paychecks) == balances

    def test_spent_and_closed_beside_an_open_amount(self, seed_user, paychecks, add):
        """Spending money of each in one paycheck stays two amounts, and no balance moves."""
        reader = _reader(seed_user, paychecks[4], is_envelope=True)
        kobo = add(paychecks[4], "30.00", is_envelope=True)
        bought(kobo, Decimal("35.00"), paychecks[4].start_date)
        db.session.commit()
        balances = every_balance(seed_user, paychecks)

        _joining(kobo.template, reader, paychecks).make()
        db.session.commit()

        assert every_balance(seed_user, paychecks) == balances
        assert len(_rows_of(reader.id)) == 2

    @pytest.mark.parametrize("is_paid", [True, False])
    def test_a_bill_in_a_row_of_spending_money(self, seed_user, paychecks, add, is_paid):
        """$12.99 paid whole, or still to pay, where the joined row is spending money."""
        reader = _reader(seed_user, paychecks[4], is_envelope=True)
        kobo = add(paychecks[4], "12.99")
        if is_paid:
            paid(kobo, on=paychecks[4].start_date)
            db.session.commit()
        balances = every_balance(seed_user, paychecks)

        _joining(kobo.template, reader, paychecks).make()
        db.session.commit()

        assert every_balance(seed_user, paychecks) == balances
        assert kobo.tracks_purchases

    def test_an_unpaid_one_on_a_card_is_dated_as_it_turns(self, seed_user, paychecks, add):
        """Spending money no card counts by its day is a bill from now on: on the card today."""
        card = add_card(seed_user)
        reader = _reader(seed_user, paychecks[4], account=card)
        kobo = add(paychecks[4], "12.99", is_envelope=True, account_id=card.id)
        assert kobo.on_card_from is None

        _joining(kobo.template, reader, paychecks).make()
        db.session.commit()

        assert not kobo.tracks_purchases
        assert kobo.on_card_from is not None

    def test_a_merchants_answer_follows(self, seed_user, paychecks, add):
        """Its lines went to Kobo, and go to Reader."""
        reader = _reader(seed_user, paychecks[4], is_envelope=True)
        kobo = add(paychecks[4], "12.99", is_envelope=True).template
        rule_id = a_rule(seed_user, "KOBO US", template_id=kobo.id).id
        db.session.commit()

        _joining(kobo, reader, paychecks).make()
        db.session.commit()

        assert db.session.get(MerchantRule, rule_id).template_id == reader.id

    def test_an_archived_row_takes_them_and_stays_archived(self, paychecks, add):
        """Books was put away; what is renamed to it is counted still."""
        books, kobo = add(paychecks[2], "20.00", "Books"), add(paychecks[4], "12.99")
        paid(books, on=paychecks[2].start_date)
        books.template.archive(paychecks[3].start_date)
        db.session.commit()

        _joining(kobo.template, books.template, paychecks).make()
        db.session.commit()

        assert kobo.template is books.template
        assert not books.template.is_active
        assert not kobo.is_deleted


class TestWhatItSaysOfMoneyLeftOver:
    """The one that stays speaks from the first paycheck it has anything in."""

    def _setting(self, *changes, first):
        """A setting, each change ``(paycheck, answer)``."""
        return LeftoverSetting(ref_cache.leftover_answer_id(first), tuple(
            LeftoverChange(period.start_date, ref_cache.leftover_answer_id(answer))
            for period, answer in changes
        ))

    def test_earlier_paychecks_keep_what_they_said(self, seed_user, paychecks, add):
        """Purchases in the third paycheck's spending money; a bill from the fourth on."""
        reader = _reader(seed_user, *paychecks[3:5])
        kobo = add(paychecks[2], "30.00", is_envelope=True)
        bought(kobo, Decimal("12.99"), paychecks[2].start_date)
        db.session.commit()
        was = kobo.template.leftover_setting

        join = _joining(kobo.template, reader, paychecks)
        assert join.refusal() is None
        join.make()
        db.session.commit()

        assert reader.leftover_setting == LeftoverSetting(was.first, (
            LeftoverChange(paychecks[3].start_date, ref_cache.leftover_answer_id(BILL)),
        ))
        assert kobo.tracks_purchases

    def test_no_change_is_made_up_where_they_agree(self, seed_user, paychecks, add):
        """Both bills: its history shows nothing nobody did, and its counter stands.

        What Kobo says from the fourth paycheck on it holds nothing by, so it is no history.
        """
        reader = _reader(seed_user, paychecks[4])
        kobo = add(paychecks[2], "12.99")
        answer_from(kobo.template, BACK, paychecks[3])
        drawn_at = reader.version_id

        _joining(kobo.template, reader, paychecks).make()
        db.session.commit()

        assert reader.leftover_setting == self._setting(first=BILL)
        assert not reader.changed_since(drawn_at)

    def test_each_ones_own_changes_stand_on_its_side(self, seed_user, paychecks, add):
        """Kobo's before the fifth paycheck, Reader's after it, and neither's past the line.

        Reader was spending money until the fourth, and nothing of it is left from before the
        fifth.
        """
        reader = _reader(seed_user, *paychecks[2:5], paychecks[6], is_envelope=True)
        answer_from(reader, BILL, paychecks[3])
        answer_from(reader, CARRIES, paychecks[6])
        for row in db.session.query(Transaction).filter(
            Transaction.template_id == reader.id,
            Transaction.pay_period_id.in_([period.id for period in paychecks[2:4]]),
        ):
            db.session.delete(row)
        db.session.flush()
        kobo = add(paychecks[1], "5.00")
        add(paychecks[2], "30.00")
        answer_from(kobo.template, CARRIES, paychecks[2])
        add(paychecks[5], "8.00")
        answer_from(kobo.template, BACK, paychecks[5])
        db.session.commit()

        assert _joining(kobo.template, reader, paychecks).setting == self._setting(
            (paychecks[2], CARRIES), (paychecks[4], BILL), (paychecks[6], CARRIES), first=BILL,
        )

    def test_none_is_made_where_the_two_come_to_agree(self, seed_user, paychecks, add):
        """Kobo was a bill already from the fourth: the fifth, Reader's first, changes nothing."""
        reader = _reader(seed_user, paychecks[4])
        kobo = add(paychecks[2], "30.00", is_envelope=True)
        answer_from(kobo.template, BILL, paychecks[3])
        db.session.commit()

        assert _joining(kobo.template, reader, paychecks).setting == self._setting(
            (paychecks[3], BILL), first=CARRIES,
        )

    def test_one_with_nothing_yet_speaks_from_the_current_paycheck(
        self, seed_user, paychecks, add,
    ):
        """A schedule that has written no bill: last paycheck's spending money is as it was."""
        reader = _reader(seed_user)
        kobo = add(paychecks[3], "30.00", is_envelope=True)
        bought(kobo, Decimal("12.99"), paychecks[3].start_date)
        db.session.commit()

        join = _joining(reader, kobo.template, paychecks)

        assert (join.since, join.refusal()) == (paychecks[4].start_date, None)


class TestWhatStopsIt:
    """Said in words, and nothing is changed."""

    def test_both_repeat(self, seed_user, paychecks):
        """$20.00 a month and $139.00 a year are two things he owes."""
        reader = _reader(seed_user, paychecks[4])
        other = make_expense_template(
            db.session, seed_user, name="Kobo", amount="139.00", category_key="Groceries",
        )

        assert _joining(other, reader, paychecks).refusal() == (
            "Both repeat, and a row has one schedule, so they can't be joined."
        )

    @pytest.mark.parametrize("it_is_saved", [True, False])
    def test_one_shekel_runs(self, seed_user, paychecks, add, it_is_saved):
        """The money set aside for one-time expenses, whichever of the two it is."""
        set_aside = _reader(seed_user, paychecks[4], is_envelope=True)
        set_aside.takes_one_time_expenses = True
        kobo = add(paychecks[4], "12.99").template
        pair = (set_aside, kobo) if it_is_saved else (kobo, set_aside)

        assert _joining(*pair, paychecks).refusal() == (
            "Reader is the money set aside for one-time expenses, so nothing else can go in "
            "that row. Use another name, or rename that row first."
        )

    def test_an_archived_row_with_something_unpaid(self, seed_user, paychecks, add):
        """Its $12.99 is hidden: joined, it would wait there and come back a year later."""
        reader = _reader(seed_user, paychecks[4])
        kobo = add(paychecks[4], "12.99")
        kobo.template.archive(paychecks[4].start_date)
        kobo.is_deleted = True
        db.session.commit()

        assert _joining(reader, kobo.template, paychecks).refusal() == (
            "The Kobo row you already have is in the Archived list with something unpaid in "
            "it. Bring it back or delete it on the Recurring page first."
        )

    def test_an_archived_row_with_nothing_unpaid_is_joined(self, seed_user, paychecks, add):
        """All it holds is paid."""
        reader = _reader(seed_user, paychecks[4])
        kobo = add(paychecks[2], "12.99")
        paid(kobo, on=paychecks[2].start_date)
        kobo.template.archive(paychecks[4].start_date)
        db.session.commit()

        assert _joining(reader, kobo.template, paychecks).refusal() is None

    @pytest.mark.parametrize("renamed, says", [
        (True, "Kobo holds purchases in {paycheck}, but the Reader row you already have is a "
               "bill then, and a bill can't hold any."),
        (False, "The Kobo row you already have holds purchases in {paycheck}, but the one you "
                "are saving is a bill then, and a bill can't hold any."),
    ])
    def test_purchases_where_the_other_is_a_bill(
        self, seed_user, paychecks, add, renamed, says,
    ):
        """$12.99 bought out of spending money in a paycheck that has the bill too."""
        reader = _reader(seed_user, paychecks[4])
        kobo = add(paychecks[4], "30.00", is_envelope=True)
        bought(kobo, Decimal("12.99"), paychecks[4].start_date)
        db.session.commit()
        pair = (kobo.template, reader) if renamed else (reader, kobo.template)

        assert _joining(*pair, paychecks).refusal() == says.format(
            paycheck=_said(paychecks[4]),
        )

    @pytest.mark.parametrize("is_paid", [True, False])
    def test_one_on_another_account_then(self, seed_user, paychecks, add, is_paid):
        """Reader moves to checking next paycheck; Kobo's $12.99 of this one is on checking now.

        A paid one stays on the account it was paid from, as in any row.
        """
        checking, savings = seed_user["account"], savings_of(seed_user)
        reader = _reader(seed_user, paychecks[4], account=savings)
        moved_to(reader, checking, since=paychecks[5].start_date)
        kobo = add(paychecks[4], "12.99")
        if is_paid:
            paid(kobo, on=paychecks[4].start_date)
        db.session.commit()

        assert _joining(kobo.template, reader, paychecks).refusal() == (
            None if is_paid else
            f"Kobo has something unpaid on {checking.name} in {_said(paychecks[4])}, but the "
            "Reader row you already have is on another account then."
        )
