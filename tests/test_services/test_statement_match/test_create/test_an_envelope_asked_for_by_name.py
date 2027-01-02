"""A new envelope asked for by a name its owner has already is that item (step#6532).

One name is one item in each account and category (ruling#6571), so "a new envelope called
Lowe's" makes one only where there is none of that name, whatever there is of it: one that
repeats, one of another paycheck, one archived, one written in another letter case.

**The example**: a $31.41 Lowe's charge, filed under Groceries on checking.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import status_seam
from app.services.definition_accounts import NO_GOALS, accounts_of, write_accounts
from app.services.one_off import OneOffToPlace, place_one_off, place_row_of
from app.services.statement_match import NewEnvelope
from app.utils.by_day import ByDay
from tests._carried_envelopes import answer_from
from tests._empty import EMPTY_TUPLE
from tests._events import payments_of, purchases_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    a_later_period,
    create_account_of_type,
    derived_span,
    leftover_answer_for,
    make_expense_template,
    generate_row_of,
    resolved_amount,
    row_to_place,
)

from ._helpers import _record

_NAME = "Lowe's"


@pytest.fixture(name="charge")
def _charge(seed_user):
    """The $31.41 charge, five days into the first paycheck."""
    return a_bank_line(
        seed_user, an_import(seed_user), amount="-31.41",
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
        description="POINT OF SALE DEBIT L340 LOWES #00907 (Lowe's)",
    )


def _filed(seed_user, charge, name=_NAME):
    """File *charge* in a new envelope called *name*; the act, and the row it went in."""
    act = _record(seed_user, charge, new_envelope=NewEnvelope(
        name=name, category_id=seed_user["categories"]["Groceries"].id,
    ))
    db.session.flush()
    return act, db.session.get(Transaction, act.transaction_id)


def _repeating(seed_user, name=_NAME):
    """An envelope of $100.00 that repeats, with no row yet."""
    item = make_expense_template(
        db.session, seed_user, name=name, amount="100.00",
        category_key="Groceries", is_envelope=True,
    )
    db.session.flush()
    return item


def _one_time(seed_user, period, *, name=_NAME, is_envelope=True, amount="0.00"):
    """A one-time item's row in *period*."""
    row = place_one_off(
        OneOffToPlace(
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name=name, category_id=seed_user["categories"]["Groceries"].id,
            leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
        ),
        derived_span(period), row_to_place(amount), scenario_id=seed_user["scenario"].id,
    )
    db.session.flush()
    return row


def _items():
    """How many items there are."""
    return db.session.query(TransactionTemplate).count()


class TestAnItemThatRepeats:
    """Its open amount in the paycheck takes the purchase, or one is placed beside none."""

    def test_its_open_amount_takes_the_purchase(self, seed_user, charge):
        """$31.41 of this paycheck's $100.00, and no second Lowe's."""
        planned = generate_row_of(_repeating(seed_user), seed_user["bootstrap_period"])
        before = _items()

        act, row = _filed(seed_user, charge)

        assert (row.id, act.envelope_created) == (planned.id, False)
        assert [bought.amount for bought in purchases_of(row)] == [Decimal("31.41")]
        assert resolved_amount(row) == Decimal("100.00")
        assert _items() == before

    def test_where_its_schedule_wrote_none_one_is_placed_in_its_row(self, seed_user, charge):
        """A $0.00 amount of the same item, which is no bill of its schedule's."""
        item = _repeating(seed_user)
        before = _items()

        act, row = _filed(seed_user, charge)

        assert (row.template_id, act.envelope_created) == (item.id, True)
        assert (row.recurs, resolved_amount(row)) == (False, Decimal("0.00"))
        assert [bought.amount for bought in purchases_of(row)] == [Decimal("31.41")]
        assert _items() == before


class TestAOneTimeItem:
    """One of another paycheck, one archived, one in capitals: the same item."""

    def test_one_of_another_paycheck_is_the_item(self, seed_user, charge):
        """Lowe's two paychecks on has nothing here, so its row of this one is made."""
        later = _one_time(seed_user, a_later_period(seed_user))
        before = _items()

        act, row = _filed(seed_user, charge)

        assert (row.template_id, act.envelope_created) == (later.template_id, True)
        assert row.pay_period_id == seed_user["bootstrap_period"].id
        assert _items() == before

    def test_an_archived_one_takes_it_and_stays_archived(self, seed_user, charge):
        """It holds its name still, so what is filed under the name is its."""
        item = _one_time(seed_user, a_later_period(seed_user)).template
        item.archived_on = seed_user["bootstrap_period"].start_date
        db.session.flush()

        _act, row = _filed(seed_user, charge)

        assert row.template_id == item.id
        assert (item.is_active, row.is_deleted) == (False, False)

    def test_one_only_cancelled_in_the_paycheck_has_it_beside_it(self, seed_user, charge):
        """The cancelled $100.00 holds no money, so the $31.41 cannot be in it already."""
        cancelled = _one_time(seed_user, seed_user["bootstrap_period"], amount="100.00")
        status_seam.apply_status_change(
            cancelled, ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.flush()
        before = _items()

        act, row = _filed(seed_user, charge)

        assert act.envelope_created is True
        assert (row.template_id, row.pay_period_id) == (
            cancelled.template_id, cancelled.pay_period_id,
        )
        assert row.id != cancelled.id
        assert [bought.amount for bought in purchases_of(row)] == [Decimal("31.41")]
        assert purchases_of(cancelled) == EMPTY_TUPLE
        assert _items() == before

    @pytest.mark.parametrize("asked", ["LOWE'S", "  lowe's "])
    def test_letter_case_and_outer_spaces_are_no_other_name(self, seed_user, charge, asked):
        """The open envelope of this paycheck takes it, and keeps its own spelling."""
        here = _one_time(seed_user, seed_user["bootstrap_period"])

        act, row = _filed(seed_user, charge, name=asked)

        assert (row.id, row.name, act.envelope_created) == (here.id, _NAME, False)

    def test_a_bill_of_that_name_has_it_beside_it(self, seed_user, charge):
        """$40.00 planned at Lowe's holds no purchases, so the $31.41 is a plan of its own.

        More of it in ``test_a_line_under_a_bills_name.py``.
        """
        bill = _one_time(
            seed_user, seed_user["bootstrap_period"], is_envelope=False, amount="40.00",
        )
        before = _items()

        act, row = _filed(seed_user, charge)

        assert (row.template_id, act.envelope_created) == (bill.template_id, True)
        assert row.id != bill.id
        assert [one.amount for one in payments_of(row)] == [Decimal("31.41")]
        assert (resolved_amount(bill), payments_of(bill)) == (Decimal("40.00"), EMPTY_TUPLE)
        assert _items() == before

    def test_one_in_another_category_is_another_item(self, seed_user, charge):
        """Lowe's under Rent is not the Lowe's asked for under Groceries."""
        here = _one_time(seed_user, seed_user["bootstrap_period"])
        here.template.category_id = here.category_id = seed_user["categories"]["Rent"].id
        db.session.flush()

        act, row = _filed(seed_user, charge)

        assert act.envelope_created is True
        assert row.template_id != here.template_id


class TestWhatIsRefused:
    """Nothing is filed, and no second item is made to get round it."""

    @staticmethod
    def _refused(seed_user, charge):
        """What the door says, no item made."""
        before = _items()
        with pytest.raises(ValidationError) as said:
            _filed(seed_user, charge)
        assert _items() == before
        return str(said.value)

    def test_two_of_its_amounts_open_in_the_paycheck(self, seed_user, charge):
        """Which of the two it was bought from is the owner's to say."""
        here = _one_time(seed_user, seed_user["bootstrap_period"])
        place_row_of(
            here.template, derived_span(seed_user["bootstrap_period"]), row_to_place("0.00"),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.flush()

        assert _NAME in self._refused(seed_user, charge)

    def test_the_money_set_aside_for_one_time_expenses(self, seed_user, charge):
        """Shekel works that row out, so nothing is filed in it by name."""
        item = _repeating(seed_user)
        item.takes_one_time_expenses = True
        db.session.flush()

        assert "is the money set aside for one-time expenses" in self._refused(
            seed_user, charge,
        )

    def test_one_still_on_another_account_that_day(self, seed_user, charge):
        """Lowe's is on Joint up to the day of the charge, and on Checking from the next.

        Put in its row, the $31.41 Checking paid would leave Joint.
        """
        joint = create_account_of_type(
            seed_user, db.session, "Checking", "Joint",
            observed_on=seed_user["bootstrap_period"].start_date,
        )
        item = _repeating(seed_user)
        checking = accounts_of(item).newest
        write_accounts(item, ByDay(checking, (
            (charge.posted_on, checking._replace(account_id=joint.id)),
        )), NO_GOALS)
        db.session.flush()

        assert self._refused(seed_user, charge) == (
            f"In that paycheck {_NAME} is on Joint, so nothing can be added to it on "
            "Checking. Use another name.  Nothing was changed."
        )


def test_its_own_settings_stand(seed_user, charge):
    """A new envelope carries over; one of that name that goes back to checking still does."""
    item = _one_time(seed_user, a_later_period(seed_user)).template
    answer_from(item, LeftoverAnswerEnum.BACK_TO_CHECKING, seed_user["bootstrap_period"])

    _act, row = _filed(seed_user, charge)

    assert row.template_id == item.id
    assert row.leftover_answer_id == ref_cache.leftover_answer_id(
        LeftoverAnswerEnum.BACK_TO_CHECKING,
    )
