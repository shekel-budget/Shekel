"""What is still unpaid has one answer, and it says what the schedules say (step#5219).

:func:`app.services.balance_at.unpaid` is what every screen, balance and check asks for the
owner's unpaid bills, income and transfers.  These cases pin which items it answers, what each
says of itself, what one account sees of it, and that one load serves the whole owner.  The last
class grades the comparison step#5221 rests on (``agreement.py``): it is empty where rows and
schedules agree, and names each way they can part.

**The schedule every case reads**, the ``seed_periods`` fixture: ten saved biweekly paychecks
from 2026-01-02 (01-02, 01-16, 01-30, 02-13, 02-27, 03-13, 03-27, 04-10, 04-24, 05-08).  A
definition here repeats every paycheck, so its first place is due on 01-02 and its third on
01-30.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext, cash_balance_at, unpaid
from app.services.balance_at._plan import loan_plan
from app.services.cash_ledger import planned_deltas
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.transfer_legs import leg_of
from app.services.unpaid_item import ItemKey, key_of
from tests._another_paycheck import unpaid_items_wait_one_paycheck
from tests._cards import add_card
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import paid
from tests._test_helpers import (
    cancelled_by_hand,
    capture_sql_statements,
    create_loan_account,
    create_savings_account,
    create_transfer,
    generate_row_of,
    generate_transfer_of,
    LoanSpec,
    make_expense_template,
    make_income_template,
    make_transfer_template,
    one_off_row_of,
)
from tests.test_services.test_balance_at.agreement import (
    NO_ROW,
    NOT_NAMED,
    disagreements,
    with_no_row,
)

_AS_OF = date(2026, 3, 1)

_PAYDAYS = [date(2026, 1, 2) + timedelta(days=14 * n) for n in range(10)]


def _pass(seed_user):
    """Commit what the case wrote and return a new read pass over it."""
    db.session.commit()
    return BalanceContext.build(seed_user["user"].id, _AS_OF)


def _savings(seed_user):
    """Return a savings account of the owner's, holding nothing."""
    return create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))


class TestWhichItemsAreUnpaid:
    """Every live row still Projected, whatever it is, and no other."""

    def test_a_bill_an_income_a_transfer_and_two_one_time_items(self, seed_user, seed_periods):
        """Five items, the rows first and the transfers after, each known by what it is.

        A repeating item is known by its place (the third paycheck is its third), a one-time
        bill and a one-time transfer by their rows.
        """
        savings = _savings(seed_user)
        rent = make_expense_template(db.session, seed_user)
        pay = make_income_template(db.session, seed_user, name="Pay")
        saving = make_transfer_template(db.session, seed_user, savings)
        generate_row_of(rent, seed_periods[2])
        generate_row_of(pay, seed_periods[2])
        generate_transfer_of(saving, seed_periods[2])
        gift = one_off_row_of(
            seed_periods[2], name="Gift", amount="25.00", user_id=seed_user["user"].id,
            account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        )
        moved = create_transfer(seed_user, seed_user["account"], savings, seed_periods[2])

        items = unpaid(_pass(seed_user)).items

        assert [item.key for item in items] == [
            ItemKey("transactions", rent.id, 3, None),
            ItemKey("transactions", pay.id, 3, None),
            ItemKey("transactions", gift.template_id, None, gift.id),
            ItemKey("transfers", saving.id, 3, None),
            ItemKey("transfers", moved.transfer_template_id, None, moved.id),
        ]
        assert [item.definition for item in items] == [
            rent, pay, gift.template, saving, moved.template,
        ]
        assert {period.start_date for item in items for period in item.paychecks} == {_PAYDAYS[2]}

    def test_one_paid_deleted_or_cancelled_is_not_unpaid(self, seed_user, seed_periods):
        """Four bills, one of each: the one left alone is the only one unpaid."""
        rent = make_expense_template(db.session, seed_user)
        rows = [generate_row_of(rent, period) for period in seed_periods[:4]]
        paid(rows[0], on=_PAYDAYS[0])
        rows[1].is_deleted = True
        cancelled_by_hand(db.session, rows[2])

        assert [item.record for item in unpaid(_pass(seed_user)).items] == [rows[3]]

    def test_another_owners_are_not_there(self, seed_user, seed_second_user, seed_periods):
        """The second owner has one bill of theirs, and the first owner's pass answers none."""
        generate_row_of(make_expense_template(db.session, seed_user), seed_periods[0])
        db.session.commit()

        theirs = BalanceContext.build(seed_second_user["user"].id, _AS_OF)

        assert unpaid(theirs).items == EMPTY_TUPLE
        assert len(unpaid(_pass(seed_user)).items) == 1


class TestWhatAnItemSays:
    """Each answer is its row's own, wherever its owner or its card has moved it."""

    def test_one_a_card_dated_later_is_due_then_and_priced_on_its_own_day(
        self, seed_user, seed_periods,
    ):
        """A card's bill of 01-30 that came onto it on 02-05 is due 02-05, at 01-30's price.

        Its money moves the day it is due too: a card counts it from then (step#1253).
        """
        bill = generate_row_of(
            make_expense_template(db.session, seed_user, account=add_card(seed_user)),
            seed_periods[2],
        )
        bill.stated_due_date = bill.on_card_from = date(2026, 2, 5)

        (item,) = unpaid(_pass(seed_user)).items

        assert item.days == (
            _PAYDAYS[2], date(2026, 2, 5), _PAYDAYS[2], date(2026, 2, 5),
        )

    def test_one_moved_to_another_account_and_paycheck_is_still_that_one(
        self, seed_user, seed_periods,
    ):
        """Moved off checking into the fifth paycheck, it is savings' one item, its place its own.

        Its place is answered, so it is not told of again as one with no row.
        """
        savings = _savings(seed_user)
        rent = make_expense_template(db.session, seed_user)
        for period in seed_periods:
            generate_row_of(rent, period)
        moved = db.session.get(type(rent), rent.id).transactions[2]
        moved.account = savings
        moved.pay_period_id = seed_periods[4].id
        moved.is_override = True
        ctx = _pass(seed_user)

        (side,) = unpaid(ctx).on(savings.id)

        assert side.item.key == ItemKey("transactions", rent.id, 3, None)
        assert [period.start_date for period in side.item.paychecks] == [_PAYDAYS[4]] * 2
        assert len(unpaid(ctx).on(rent.newest_account_id)) == 9
        assert with_no_row(ctx) == EMPTY_TUPLE

    def test_it_is_an_envelope_by_the_paycheck_it_was_planned_for(
        self, monkeypatch, seed_user, seed_periods,
    ):
        """Groceries carry over until the 01-30 paycheck, and are a bill from 02-13's on.

        The one planned for 01-30 waits in the 02-13 paycheck, and is still an envelope.
        """
        groceries = make_expense_template(db.session, seed_user, is_envelope=True)
        generate_row_of(groceries, seed_periods[2])
        save_answer(groceries, AnswerSave(
            ref_cache.leftover_answer_id(LeftoverAnswerEnum.UNPAID_UNTIL_PAID),
            groceries.transaction_type_id, _PAYDAYS[3],
        ))
        unpaid_items_wait_one_paycheck(monkeypatch, seed_user["user"].id)

        (item,) = unpaid(_pass(seed_user)).items

        assert [period.start_date for period in item.paychecks] == _PAYDAYS[2:4]
        assert item.tracks_purchases

    def test_its_name_is_its_rows(self, seed_user, seed_periods):
        """A bill its owner renamed on the row alone is called what the row says."""
        row = generate_row_of(make_expense_template(db.session, seed_user), seed_periods[0])
        row.name = "Rent, January"

        items = unpaid(_pass(seed_user)).items

        assert [item.name for item in items] == ["Rent, January"]

    def test_only_a_bill_kept_as_an_envelope_takes_purchases(self, seed_user, seed_periods):
        """Of an envelope, a plain bill and a transfer, the envelope alone does."""
        for name, is_envelope in (("Groceries", True), ("Rent", False)):
            generate_row_of(
                make_expense_template(
                    db.session, seed_user, name=name, is_envelope=is_envelope,
                ),
                seed_periods[0],
            )
        generate_transfer_of(
            make_transfer_template(db.session, seed_user, _savings(seed_user)), seed_periods[0],
        )

        items = unpaid(_pass(seed_user)).items

        assert [(item.is_transfer, item.tracks_purchases) for item in items] == [
            (False, True), (False, False), (True, False),
        ]

    def test_a_row_its_owner_deleted_is_not_the_one_that_took_its_place(
        self, seed_user, seed_periods,
    ):
        """The first paycheck's bill is known by its place, and once deleted by its own row."""
        row = generate_row_of(make_expense_template(db.session, seed_user), seed_periods[0])
        place = ItemKey("transactions", row.template_id, 1, None)
        assert key_of(row) == place

        row.is_deleted = True

        assert key_of(row) == ItemKey("transactions", row.template_id, None, row.id)


class TestWhatOneAccountSees:
    """A bill has one side, and a transfer two."""

    def test_a_transfer_leaves_one_account_and_reaches_the_other(self, seed_user, seed_periods):
        """Checking sees the money leave and savings sees it arrive, each its own leg."""
        savings = _savings(seed_user)
        moved = create_transfer(seed_user, seed_user["account"], savings, seed_periods[0])
        found = unpaid(_pass(seed_user))

        (leaves,), (arrives,) = found.on(moved.from_account_id), found.on(savings.id)

        assert (leaves.is_income, arrives.is_income) == (False, True)
        assert leaves.item is arrives.item
        assert (leaves.name, arrives.name) == (
            leg_of(moved, moved.from_account_id).name, leg_of(moved, savings.id).name,
        )
        assert leaves.name != arrives.name
        assert (leaves.plan.cell_key, arrives.plan.cell_key) == (
            (moved.id, moved.from_account_id), (moved.id, savings.id),
        )

    def test_a_bill_goes_out_and_income_comes_in(self, seed_user, seed_periods):
        """Each on its own account, and each side's plan is the row itself."""
        rows = [
            generate_row_of(make_expense_template(db.session, seed_user), seed_periods[0]),
            generate_row_of(
                make_income_template(db.session, seed_user, name="Pay"), seed_periods[0],
            ),
        ]

        sides = unpaid(_pass(seed_user)).on(seed_user["account"].id)

        assert [(side.plan, side.is_income) for side in sides] == [
            (rows[0], False), (rows[1], True),
        ]

    def test_the_transfers_into_an_account_come_by_payday(self, seed_user, seed_periods):
        """Two into savings, the later one saved first, and one out of it: the two, by payday."""
        savings = _savings(seed_user)
        later = create_transfer(seed_user, seed_user["account"], savings, seed_periods[3])
        sooner = create_transfer(seed_user, seed_user["account"], savings, seed_periods[1])
        create_transfer(seed_user, savings, seed_user["account"], seed_periods[2])

        found = unpaid(_pass(seed_user)).transfers_into(savings.id)

        assert [side.item.record for side in found] == [sooner, later]
        assert later.id < sooner.id

    @pytest.mark.usefixtures("seed_periods")
    def test_an_account_with_nothing_unpaid(self, seed_user):
        """Nothing is planned, so checking has none."""
        assert unpaid(_pass(seed_user)).on(seed_user["account"].id) == EMPTY_TUPLE


class TestAPlaceNoRowAnswers:
    """What a schedule names in a saved paycheck and nothing saved answers, told apart."""

    def test_each_is_named_as_its_row_would_be(self, seed_user, seed_periods):
        """Ten paychecks, a row in the first and a deleted one in the second: eight have none.

        A deleted one answers its place: its owner said it is not coming.
        """
        rent = make_expense_template(db.session, seed_user)
        generate_row_of(rent, seed_periods[0])
        generate_row_of(rent, seed_periods[1]).is_deleted = True
        ctx = _pass(seed_user)

        missing = with_no_row(ctx)

        assert [item.key for item in missing] == [
            ItemKey("transactions", rent.id, place, None) for place in range(3, 11)
        ]
        assert [item.days.due_date for item in missing] == _PAYDAYS[2:]
        assert len(unpaid(ctx).items) == 1

    def test_it_has_no_row_to_act_on(self, seed_user, seed_periods):
        """Asked for its row, or for the plan's price of it, it refuses by name."""
        rent = make_expense_template(db.session, seed_user)
        generate_row_of(rent, seed_periods[0])
        ctx = _pass(seed_user)
        (side,) = with_no_row(ctx)[0].sides()

        with pytest.raises(ValueError, match="has no saved row"):
            _ = side.plan
        with pytest.raises(ValueError, match="has no saved row"):
            planned_deltas([side], ctx.amounts())

    def test_a_loans_plan_counts_it_and_the_account_paying_it_does_not(
        self, seed_user, seed_periods,
    ):
        """$200.00 to a loan each paycheck, with an unpaid row in each from 03-13 on but 03-27's.

        Read on 03-01, so five paychecks are left with four rows: checking goes down by
        4 x 200.00 = $800.00 by 05-08, and the loan's plan pays it on all five.  Which of the
        two is right is step#5221's to settle, in one place (a Decision on step#5219).
        """
        loan = create_loan_account(seed_user, db.session, LoanSpec(
            name="Car", principal=Decimal("50000.00"), rate=Decimal("0.05000"), term=60,
            origination_date=date(2026, 2, 1), payment_day=1,
        ))
        payment = make_transfer_template(db.session, seed_user, loan)
        for period in [*seed_periods[3:6], *seed_periods[7:]]:
            row = generate_transfer_of(payment, period)
            if period.start_date < _AS_OF:
                row.is_deleted = True
        ctx = _pass(seed_user)

        assert cash_balance_at(seed_user["account"], ctx, _AS_OF) - cash_balance_at(
            seed_user["account"], ctx, _PAYDAYS[9],
        ) == Decimal("800.00")
        assert [
            (paid_in.due_date, paid_in.cash, paid_in.is_estimated)
            for paid_in in loan_plan(loan, ctx).payments if paid_in.due_date <= _PAYDAYS[9]
        ] == [(day, Decimal("200.00"), day == _PAYDAYS[6]) for day in _PAYDAYS[5:]]


def test_a_second_account_and_more_items_run_no_more_statements(seed_user, seed_periods):
    """Two accounts over two items of each kind, then over ten: the same statements."""
    savings_id = _savings(seed_user).id
    rent = make_expense_template(db.session, seed_user)
    saving = make_transfer_template(
        db.session, seed_user, db.session.get(type(seed_user["account"]), savings_id),
    )

    def read():
        ctx = _pass(seed_user)
        db.session.expire_all()
        ctx.calendar()
        held, statements = capture_sql_statements(lambda: [
            len(unpaid(ctx).on(account_id))
            for account_id in (rent.newest_account_id, savings_id)
        ])
        return held, len(statements)

    for period in seed_periods[:2]:
        generate_row_of(rent, period)
        generate_transfer_of(saving, period)
    few, few_statements = read()
    for period in seed_periods[2:]:
        generate_row_of(rent, period)
        generate_transfer_of(saving, period)
    many, many_statements = read()

    assert (few, many) == ([4, 2], [20, 10])
    assert many_statements == few_statements


class TestTheRowsAgreeWithTheSchedules:
    """The comparison: empty where they agree, and it names each way they part."""

    @staticmethod
    def _planned(seed_user, seed_periods):
        """Plan rent and a transfer to savings in all ten paychecks.

        Returns rent's ten rows and the savings account.
        """
        savings = _savings(seed_user)
        rent = make_expense_template(db.session, seed_user)
        saving = make_transfer_template(db.session, seed_user, savings)
        rows = [generate_row_of(rent, period) for period in seed_periods]
        for period in seed_periods:
            generate_transfer_of(saving, period)
        return rows, savings

    def test_rows_nobody_touched_agree(self, seed_user, seed_periods):
        """Ten bills and ten transfers, each compared with its price, and nothing differs."""
        self._planned(seed_user, seed_periods)

        compared = disagreements(_pass(seed_user))

        assert compared == (EMPTY_LIST, 20, 20)

    def test_one_its_owner_priced_is_theirs_and_not_compared(self, seed_user, seed_periods):
        """An amount typed on the row is a fact its schedule never says, so nineteen are left."""
        row = self._planned(seed_user, seed_periods)[0][2]
        state_own_amount(row, Decimal("900.00"))
        row.is_override = True

        assert disagreements(_pass(seed_user)) == (EMPTY_LIST, 19, 19)

    @pytest.mark.parametrize(("change", "fields"), [
        (lambda row, _periods, _savings: db.session.delete(row), [NO_ROW]),
        (lambda row, _periods, savings: setattr(row, "account", savings), ["accounts"]),
        (
            lambda row, periods, _savings: setattr(row, "pay_period_id", periods[4].id),
            ["paycheck"],
        ),
        (
            lambda row, _periods, _savings: setattr(row, "stated_due_date", date(2026, 2, 3)),
            ["due_date", "priced_on", "money_day"],
        ),
        (lambda row, _periods, _savings: state_own_amount(row, Decimal("900.00")), ["price"]),
        (lambda row, _periods, _savings: setattr(row, "name", "Old name"), ["name"]),
        (lambda row, _periods, _savings: setattr(row, "category_id", None), ["category_id"]),
        (lambda row, _periods, _savings: setattr(row, "place_in_line", 40), [NO_ROW, NOT_NAMED]),
    ])
    def test_each_way_they_part_is_named(self, seed_user, seed_periods, change, fields):
        """One row of twenty is changed past every door: the comparison names that and no more.

        A day given to a row is the day its price is read on and its money moves too
        (step#1253), so it parts on all three.
        """
        rows, savings = self._planned(seed_user, seed_periods)
        change(rows[2], seed_periods, savings)

        found = disagreements(_pass(seed_user)).disagreements

        assert [one.what for one in found] == fields
