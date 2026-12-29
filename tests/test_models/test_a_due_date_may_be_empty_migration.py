"""
Shekel Budget App -- migration ``e5a91c7d3f28`` clears the due dates the app chose (step#6536)

The upgrade empties ``due_date`` and ``occurs_on`` on a one-time item's row whose day the
APP put there, its paycheck's first day, and keeps every day somebody gave
(ruling#6883).  Which is which is read off the change log, the item's own kind and the
account it is on, so each case writes the history the reader has to tell apart.

Every case starts BELOW the revision, where each row states a day: a row made at head
with none is given its payday by the downgrade, as the older app gave it.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import StatementSourceEnum, TxnTypeEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from app.services.statement_match import IncomeCreation, accept_match
from tests._empty import EMPTY_LIST
from tests._filed_lines import add_income
from tests._made_transfers import a_transfer_line, make_transfer, transfers_of
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    constraint_name_from,
    create_account_of_type,
    create_savings_account,
    create_transfer,
    generate_row_of,
    generate_transfer_of,
    load_migration_module,
    make_expense_template,
    make_transfer_template,
    one_off_row_of,
    require_a_due_date_again,
    run_migration_callable,
)

M = load_migration_module("e5a91c7d3f28_a_due_date_may_be_empty.py")

_NONE = (None, None)


@pytest.fixture(name="items")
def _items(app, seed_user, seed_periods):
    """Makes one-time items of the seeded owner's; the app context for the case."""
    with app.app_context():
        yield _Items(seed_user, seed_periods, create_savings_account(
            seed_user, db.session, "Rainy Day", Decimal("0.00"),
        ))


class _Items:
    """One-time rows and transfers in the owner's first paycheck."""

    def __init__(self, seed_user, periods, savings):
        """Make the rows for this owner, in *periods*, with *savings* a transfer's other side."""
        self.seed_user = seed_user
        self.periods = periods
        self.savings = savings

    def bill(self, name="Tires", *, period=0, **given):
        """A $100.00 one-time bill on checking."""
        return one_off_row_of(
            self.periods[period], name=name, amount=Decimal("100.00"),
            user_id=self.seed_user["user"].id,
            account_id=self.seed_user["account"].id,
            scenario_id=self.seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=self.seed_user["categories"]["Rent"].id, **given,
        )

    def transfer(self, into, *, by_hand=True):
        """A $100.00 one-time transfer from checking *into* an account, on its payday.

        One added *by_hand* has a category, which the form requires; one a bank line or a
        card's statement made has none.
        """
        owner_id = self.seed_user["user"].id
        period = calendar_for(owner_id).period_by_id(self.periods[0].id)
        return place_one_time_transfer(
            OneTimeTransferToPlace(
                user_id=owner_id, from_account_id=self.seed_user["account"].id,
                to_account_id=into.id, name="Extra", amount=Decimal("100.00"),
                category_id=(
                    self.seed_user["categories"]["Rent"].id if by_hand else None
                ),
            ),
            period, scenario_id=self.seed_user["scenario"].id,
            due_date=period.start_date,
        )

    def card(self):
        """The owner's credit card."""
        return create_account_of_type(
            self.seed_user, db.session, "Credit Card", "Everyday Card",
        )

    def _line(self, account, source, amount, merchant, *, offset=0):
        """A line of *merchant*'s on *account*'s statement, posted *offset* days in."""
        line = a_bank_line(
            self.seed_user, an_import(self.seed_user, account, source=source),
            amount=amount, description=merchant, merchant=merchant,
            posted_on=self.periods[0].start_date + timedelta(days=offset),
        )
        db.session.commit()
        return line

    def from_a_bank_line(self, account, merchant, source, *, offset=0):
        """The row a line of $15.00 coming in on *account* makes, *offset* days in."""
        line = self._line(account, source, "15.00", merchant, offset=offset)
        recorded = add_income(
            self.seed_user, IncomeCreation(line_id=line.id), account=account,
        )
        db.session.commit()
        return db.session.get(Transaction, recorded.transaction_id)

    def the_difference_a_card_line_made(self, card):
        """The $0.05 row a $200.05 charge makes, matched to two $100.00 bills, on a payday."""
        bills = [self.bill("Tires"), self.bill("Wipers")]
        for bill in bills:
            bill.template.newest_account_id = bill.account_id = card.id
        line = self._line(
            card, StatementSourceEnum.CAPITAL_ONE_CARD_OFX, "-200.05", "Corner Market",
        )
        scope = a_scope(self.seed_user, card)
        accept_match(
            a_submission(scope, lines=[line], transactions=bills, residual="-0.05"),
            scope,
        )
        db.session.commit()
        return db.session.query(Transaction).filter(
            Transaction.account_id == card.id,
            Transaction.id.not_in([bill.id for bill in bills]),
        ).one()

    def act(self, row, *steps, by_a_person=True):
        """Write *steps*, each some columns of *row*, as one act; a person's or a migration's."""
        if by_a_person:
            db.session.execute(
                text("SELECT set_config('app.current_user_id', :uid, true)"),
                {"uid": str(self.seed_user["user"].id)},
            )
        for step in steps:
            sets = ", ".join(f"{column} = :{column}" for column in step)
            db.session.execute(
                text(f"UPDATE budget.{row.__tablename__} SET {sets} WHERE id = :id"),
                {**step, "id": row.id},
            )
        db.session.commit()


def _below():
    """Step down to where every row of a definition states a due date."""
    require_a_due_date_again(db.session)


def _upgrade():
    """Run the shipped ``upgrade`` over the test's own database."""
    run_migration_callable(M.upgrade, db.session)


def _stored(row):
    """``(due_date, occurs_on)`` as the columns hold them."""
    return tuple(db.session.execute(
        text(
            f"SELECT due_date, occurs_on FROM budget.{row.__tablename__} WHERE id = :id"
        ), {"id": row.id},
    ).one())


def _indexes_on_the_date_alone():
    """Return the definition of every index of ``budget.transactions`` keyed on its date."""
    return db.session.execute(db.text(
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'budget' "
        "AND tablename = 'transactions' AND indexdef LIKE '%(due_date)%'"
    )).scalars().all()


class TestTheRevision:
    """Where the revision sits in the chain."""

    def test_revision_and_down_revision(self):
        """It follows step#6530's last."""
        assert (M.revision, M.down_revision) == ("e5a91c7d3f28", "f2a7c5e1d843")


class TestADayTheAppChoseIsCleared:
    """Each way the older app put a paycheck's first day on a one-time item."""

    def test_at_the_save(self, items):
        """A bill and a transfer added with no date: empty, and due where they were."""
        rows = [items.bill(), items.transfer(items.savings)]
        _below()
        payday = items.periods[0].start_date
        assert [_stored(row) for row in rows] == [(payday, payday)] * 2

        _upgrade()

        assert [_stored(row) for row in rows] == [_NONE, _NONE]
        assert [row.due_date for row in rows] == [payday, payday]

    @pytest.mark.parametrize("statements", ["one", "two"])
    def test_at_a_move(self, items, statements):
        """The app wrote the new paycheck and its first day, in one statement or in two."""
        bill = items.bill()
        _below()
        there = items.periods[1]
        paycheck = {"pay_period_id": there.id}
        day = {"due_date": there.start_date, "occurs_on": there.start_date}
        steps = [{**paycheck, **day}] if statements == "one" else [paycheck, day]
        items.act(bill, *steps)

        _upgrade()

        assert _stored(bill) == _NONE
        assert bill.due_date == there.start_date

    def test_at_a_move_after_a_payday_was_typed(self, items):
        """The older app took a typed payday for its own, and moved it: the move is the last
        word.
        """
        bill = items.bill(due_date=items.periods[0].start_date + timedelta(days=3))
        _below()
        payday, there = items.periods[0].start_date, items.periods[1]
        items.act(bill, {"due_date": payday, "occurs_on": payday})
        items.act(bill, {
            "pay_period_id": there.id,
            "due_date": there.start_date, "occurs_on": there.start_date,
        })

        _upgrade()

        assert _stored(bill) == _NONE

    def test_at_a_move_of_a_payment_toward_a_statement(self, items):
        """It was made with a day, which the move replaced (ruling#2976)."""
        transfer = items.transfer(items.card(), by_hand=False)
        _below()
        there = items.periods[1]
        items.act(transfer, {
            "pay_period_id": there.id,
            "due_date": there.start_date, "occurs_on": there.start_date,
        })

        _upgrade()

        assert _stored(transfer) == _NONE
        assert transfer.due_date == there.start_date

    def test_on_a_transfer_into_a_card_added_by_hand(self, items):
        """Its form asks for a category and offers no due date."""
        transfer = items.transfer(items.card())
        _below()

        _upgrade()

        assert _stored(transfer) == _NONE
        assert transfer.due_date == items.periods[0].start_date

    def test_by_a_migration(self, items):
        """No person changed the date, so nobody gave it."""
        bill = items.bill(due_date=items.periods[0].start_date + timedelta(days=3))
        _below()
        payday = items.periods[0].start_date
        items.act(bill, {"due_date": payday, "occurs_on": payday}, by_a_person=False)

        _upgrade()

        assert _stored(bill) == _NONE

    def test_on_a_deleted_row(self, items):
        """A row brought back later is a one-time item like any other."""
        bill = items.bill()
        _below()
        items.act(bill, {"is_deleted": True})

        _upgrade()

        assert _stored(bill) == _NONE

    def test_beside_a_deleted_row_of_the_item(self, items):
        """A deleted row of the same item in the paycheck changes nothing for either."""
        bill = items.bill()
        _below()
        items.act(bill, {"is_deleted": True})
        payday = items.periods[0].start_date
        second = _sibling(bill, stated_due_date=payday, occurs_on=payday)

        _upgrade()

        assert [_stored(bill), _stored(second)] == [_NONE, _NONE]

    def test_beside_a_row_of_the_item_with_a_day_of_its_own(self, items):
        """Only the row the app dated is cleared, and both show the days they did."""
        bill = items.bill()
        day = items.periods[0].start_date + timedelta(days=3)
        second = _sibling(bill, stated_due_date=day, occurs_on=day)
        _below()

        _upgrade()

        assert [_stored(bill), _stored(second)] == [_NONE, (day, day)]
        assert bill.due_date == items.periods[0].start_date

    def test_on_a_cards_cash_back_row(self, items):
        """A bank line made it, and passed it no day."""
        card = items.card()
        row = items.from_a_bank_line(
            card, "CREDIT-CASH BACK REWARD", StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
            offset=5,
        )
        _below()

        _upgrade()

        assert row.account_id == card.id
        assert _stored(row) == _NONE

    def test_on_a_card_bill_a_bank_line_paid(self, items):
        """The line paid the two bills and made the row beside them: only that one is its."""
        card = items.card()
        made = items.the_difference_a_card_line_made(card)
        paid = db.session.query(Transaction).filter(
            Transaction.account_id == card.id, Transaction.id != made.id,
        ).all()
        _below()

        _upgrade()

        assert [_stored(row) for row in paid] == [_NONE, _NONE]

    def test_on_a_deposit_a_bank_line_made_on_checking(self, items):
        """Off a card the line's day is the payment's, never the row's due date."""
        row = items.from_a_bank_line(
            items.seed_user["account"], "ACH CREDIT REFUND",
            StatementSourceEnum.SECU_CHECKING_CSV,
        )
        _below()

        _upgrade()

        assert _stored(row) == _NONE


class TestADaySomebodyGaveIsKept:
    """Each is its paycheck's first day too, so only its history tells it apart."""

    def test_a_payday_typed_on_the_item(self, items):
        """A person changed the date and moved nothing."""
        bill = items.bill(due_date=items.periods[0].start_date + timedelta(days=3))
        _below()
        payday = items.periods[0].start_date
        items.act(bill, {"due_date": payday, "occurs_on": payday})

        _upgrade()

        assert _stored(bill) == (payday, payday)

    def test_a_later_payday_typed_before_the_item_moved_there(self, items):
        """Typed while in the first paycheck, then moved with the date left alone."""
        bill = items.bill()
        _below()
        there = items.periods[1]
        items.act(bill, {"due_date": there.start_date, "occurs_on": there.start_date})
        items.act(bill, {"pay_period_id": there.id})

        _upgrade()

        assert _stored(bill) == (there.start_date, there.start_date)

    def test_a_later_payday_typed_in_the_save_that_moved_it_short_of_there(self, items):
        """One save moves it to the second paycheck and types the third's first day."""
        bill = items.bill()
        _below()
        typed = items.periods[2].start_date
        items.act(bill, {
            "pay_period_id": items.periods[1].id, "due_date": typed, "occurs_on": typed,
        })
        items.act(bill, {"pay_period_id": items.periods[2].id})

        _upgrade()

        assert _stored(bill) == (typed, typed)

    def test_a_payday_typed_in_the_save_that_moved_a_card_bill_there(self, items):
        """The log reads it as the move's own date, and cleared it would show another day.

        Moved to the second paycheck three days into it, its first day typed in the same
        save: due that payday, on a card that counts it from the day it came.
        """
        bill = items.bill()
        bill.template.newest_account_id = bill.account_id = items.card().id
        db.session.commit()
        there = items.periods[1]
        _below()
        items.act(bill, {
            "pay_period_id": there.id, "due_date": there.start_date,
            "occurs_on": there.start_date,
            "on_card_from": there.start_date + timedelta(days=3),
        })

        _upgrade()

        assert _stored(bill) == (there.start_date, there.start_date)

    def test_a_charge_a_bank_line_made_on_a_card(self, items):
        """The bank gave the day it posted, which is a payday here."""
        row = items.the_difference_a_card_line_made(items.card())
        payday = items.periods[0].start_date
        _below()

        _upgrade()

        assert _stored(row) == (payday, payday)

    def test_a_transfer_into_a_card_made_with_no_category(self, items):
        """Its day is a bank line's, or the due date of the statement it pays."""
        payday = items.periods[0].start_date
        transfer = items.transfer(items.card(), by_hand=False)
        _below()

        _upgrade()

        assert _stored(transfer) == (payday, payday)

    def test_a_transfer_into_a_card_older_than_the_log(self, items):
        """Nothing says how it was made, so its date is left alone."""
        payday = items.periods[0].start_date
        transfer = items.transfer(items.card())
        _below()
        db.session.execute(
            text(
                "DELETE FROM system.audit_log WHERE table_name = 'transfer_templates' "
                "AND operation = 'INSERT' AND row_id = :id"
            ), {"id": transfer.transfer_template_id},
        )
        db.session.commit()

        _upgrade()

        assert _stored(transfer) == (payday, payday)

    def test_a_transfer_to_savings_a_bank_line_made(self, items):
        """The bank gave the day it posted."""
        payday = items.periods[0].start_date
        make_transfer(
            items.seed_user, a_transfer_line(items.seed_user, posted_on=payday), items.savings,
        )
        db.session.commit()
        (transfer,) = transfers_of(items.seed_user)
        _below()

        _upgrade()

        assert _stored(transfer) == (payday, payday)

    def test_a_day_that_is_not_the_payday(self, items):
        """THE CONTROL: no reader of the log is asked about it."""
        day = items.periods[0].start_date + timedelta(days=3)
        bill = items.bill(due_date=day)
        _below()

        _upgrade()

        assert _stored(bill) == (day, day)

    def test_a_repeating_items_rows(self, items):
        """The schedule gave the day, on a bill and on a transfer."""
        rows = [
            generate_row_of(
                make_expense_template(db.session, items.seed_user), items.periods[0],
            ),
            generate_transfer_of(
                make_transfer_template(db.session, items.seed_user, items.savings),
                items.periods[0],
            ),
        ]
        payday = items.periods[0].start_date
        _below()

        _upgrade()

        assert [_stored(row) for row in rows] == [(payday, payday)] * 2


def test_a_transfer_that_once_repeated_keeps_the_occurrence_it_answered(items):
    """The due date is cleared; putting the repeat back must still find the row's date."""
    template = make_transfer_template(db.session, items.seed_user, items.savings)
    transfer = generate_transfer_of(template, items.periods[0])
    template.recurrence_rule = None
    db.session.commit()
    _below()
    payday = items.periods[0].start_date

    _upgrade()

    assert _stored(transfer) == (None, payday)
    assert transfer.due_date == payday


def _sibling(row, **fields):
    """A second row of *row*'s item in its paycheck, committed."""
    second = Transaction(**{
        "user_id": row.user_id, "template_id": row.template_id,
        "pay_period_id": row.pay_period_id, "scenario_id": row.scenario_id,
        "account_id": row.account_id, "status_id": row.status_id, "name": row.name,
        "category_id": row.category_id, "series_number": row.series_number,
        "transaction_type_id": row.transaction_type_id,
        "amount_ownership": row.amount_ownership,
        **fields,
    })
    db.session.add(second)
    db.session.commit()
    return second


class TestTheDowngrade:
    """The day each row shows, in both columns, and both rules back."""

    def test_a_row_off_a_card_takes_its_payday(self, items):
        """In the paycheck it is in, not the one it was added to."""
        bill = items.bill()
        _below()
        _upgrade()
        items.act(bill, {"pay_period_id": items.periods[2].id})

        _below()

        there = items.periods[2].start_date
        assert _stored(bill) == (there, there)

    def test_a_row_on_a_card_takes_the_later_of_the_two(self, items):
        """Added three days into its paycheck, and once a week before it began."""
        payday = items.periods[1].start_date
        late, early = items.bill("Late", period=1), items.bill("Early", period=1)
        _below()
        _upgrade()
        items.act(late, {"on_card_from": payday + timedelta(days=3)})
        items.act(early, {"on_card_from": payday - timedelta(days=7)})

        _below()

        assert _stored(late) == (payday + timedelta(days=3),) * 2
        assert _stored(early) == (payday, payday)

    def test_two_rows_showing_one_day_answer_no_occurrence(self, items):
        """One occurrence has one row below; both keep the day they show."""
        first = items.bill()
        _below()
        _upgrade()
        second = _sibling(first, pay_period_id=items.periods[1].id)
        came_on = items.periods[1].start_date + timedelta(days=3)
        items.act(first, {"on_card_from": came_on})
        items.act(second, {"on_card_from": came_on})

        _below()

        assert [_stored(first), _stored(second)] == [(came_on, None)] * 2

    @pytest.mark.parametrize("model", [Transaction, Transfer])
    def test_a_row_must_state_a_day_again(self, items, model):
        """Both rules bind."""
        row = items.bill() if model is Transaction else items.transfer(items.savings)
        _below()

        with pytest.raises(IntegrityError, match="due_date|needs_due_date"):
            items.act(row, {"due_date": None})
        db.session.rollback()

    def test_a_search_by_the_stored_day_has_its_index_again(self, items):
        """The upgrade drops it, since no search asks for the stored day any more."""
        assert items.seed_user is not None
        _below()
        there = _indexes_on_the_date_alone()
        _upgrade()

        assert len(there) == 1
        assert there[0].endswith("(due_date) WHERE (due_date IS NOT NULL)")
        assert _indexes_on_the_date_alone() == EMPTY_LIST

    def test_a_transfer_naming_no_definition_stays_as_it_was(self, items):
        """Its empty date is its loan's monthly day, which no paycheck answers."""
        transfer = create_transfer(
            items.seed_user, items.seed_user["account"], items.savings, items.periods[0],
        )

        _below()

        assert _stored(transfer) == _NONE


class TestOneRowWithNoDatePerPaycheck:
    """``idx_transactions_template_scenario_undated`` at head."""

    def test_a_second_is_refused_though_it_has_its_own_figure(self, items):
        """A one-time item's row is known by its paycheck, whoever priced it."""
        bill = items.bill()
        _below()
        _upgrade()

        with pytest.raises(IntegrityError) as refused:
            _sibling(
                bill, is_override=True,
                amount_ownership=AmountOwnership.own(Decimal("40.00")),
            )

        assert constraint_name_from(refused.value) == (
            "idx_transactions_template_scenario_undated"
        )

    def test_a_dated_row_carried_in_beside_the_items_own_is_not(self, items):
        """What the exemption for a row the owner changed is left for."""
        bill = items.bill()
        _below()
        _upgrade()
        day = items.periods[0].start_date

        carried = _sibling(
            bill, stated_due_date=day, is_override=True,
            amount_ownership=AmountOwnership.own(Decimal("40.00")),
        )

        assert _stored(bill) == _NONE
        assert _stored(carried) == (day, None)
