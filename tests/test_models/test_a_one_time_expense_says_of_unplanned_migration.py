"""What is stored of the money set aside for one-time expenses, and its revision (step#6129).

Revision ``a7c4e19d5b26`` lets one recurring expense of an owner's take his one-time expenses,
and each of those say whether it comes out of that money and of which ended paycheck's.  On
this test's own clone:

* what the tables refuse: a second such item, a paycheck of another owner's, and a paycheck
  named by a row that says nothing;
* that a deleted paycheck leaves the row its answer alone;
* what the way up answers for the expenses there are, by the owner's clock, and which rows it
  leaves unanswered; and that the way down takes all of it off and the way up puts it back.
"""

from datetime import date, datetime, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import CardItemKindEnum, OneTimeAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.one_time_answer import NOT_ASKED, OneTimeTerms, state_terms, terms_of
from tests._card_items import charged_under
from tests._test_helpers import (
    constraint_name_from,
    create_account_of_type,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    one_off_row_of,
    run_migration_callable,
)

_MIGRATION = load_migration_module("a7c4e19d5b26_a_one_time_expense_says_of_unplanned.py")

_COMES_OUT = OneTimeAnswerEnum.COMES_OUT
_ON_TOP = OneTimeAnswerEnum.ON_TOP

#: Each part of the schema the revision adds, by where PostgreSQL lists it.
_ADDED = """
SELECT table_name || '.' || column_name FROM information_schema.columns
 WHERE table_schema IN ('budget', 'ref')
   AND (column_name IN ('takes_one_time_expenses', 'one_time_answer_id',
                        'comes_out_of_period_id') OR table_name = 'one_time_answers')
UNION ALL
SELECT conname FROM pg_constraint
 WHERE conname IN ('fk_transactions_one_time_answer', 'fk_transactions_comes_out_of_period',
                   'ck_transactions_comes_out_of_needs_an_answer')
UNION ALL
SELECT indexname FROM pg_indexes
 WHERE indexname IN ('uq_transaction_templates_one_takes_one_time_expenses',
                     'idx_transactions_comes_out_of_period')
"""


def _bought(seed_user, period, name="Tire", kind=TxnTypeEnum.EXPENSE):
    """A one-time row of $140.00 in *period*, committed."""
    row = one_off_row_of(
        period, name=name, amount="140.00",
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        category_id=seed_user["categories"]["Groceries"].id,
        transaction_type_id=ref_cache.txn_type_id(kind),
    )
    db.session.commit()
    return row


def _added():
    """The names of what the revision adds that the database holds now."""
    return set(db.session.scalars(sa.text(_ADDED)))


def _refused_by():
    """Flush what is staged, expecting a refusal; the name of what refused it."""
    with pytest.raises(IntegrityError) as refused:
        db.session.flush()
    db.session.rollback()
    return constraint_name_from(refused.value)


class TestWhatTheTablesRefuse:
    """The three states no door may leave, held by the database as well."""

    def test_a_second_live_item_of_one_owner(self, seed_user):
        """Unplanned and Surprises at once: refused.  Another owner's is his own."""
        for name in ("Unplanned", "Surprises"):
            item = make_expense_template(db.session, seed_user, name=name, is_envelope=True)
            item.takes_one_time_expenses = True
            if name == "Unplanned":
                db.session.commit()

        assert _refused_by() == "uq_transaction_templates_one_takes_one_time_expenses"

    def test_each_owner_may_have_one(self, seed_user, second_user):
        """The other person's budget has its own."""
        for owner in (seed_user, second_user):
            item = make_expense_template(db.session, owner, is_envelope=True)
            item.takes_one_time_expenses = True
        db.session.commit()

        assert db.session.query(TransactionTemplate).filter(
            TransactionTemplate.takes_one_time_expenses.is_(True),
        ).count() == 2

    def test_another_owners_paycheck(self, seed_user, second_user):
        """An expense comes out of its own owner's money."""
        row = _bought(seed_user, seed_user["bootstrap_period"])
        state_terms(row, OneTimeTerms(_COMES_OUT, second_user["bootstrap_period"].id))

        assert _refused_by() == "fk_transactions_comes_out_of_period"

    def test_a_paycheck_with_no_answer(self, seed_user, seed_periods):
        """A row that says nothing names no paycheck."""
        row = _bought(seed_user, seed_periods[1])
        state_terms(row, OneTimeTerms(None, seed_periods[0].id))

        assert _refused_by() == "ck_transactions_comes_out_of_needs_an_answer"


def test_a_deleted_paycheck_leaves_the_answer(seed_user, seed_periods):
    """The expense then comes out of the paycheck it is in, and is still there."""
    row = _bought(seed_user, seed_periods[1])
    state_terms(row, OneTimeTerms(_COMES_OUT, seed_periods[0].id))
    db.session.commit()

    db.session.execute(
        sa.text("DELETE FROM budget.pay_periods WHERE id = :id"), {"id": seed_periods[0].id},
    )
    db.session.commit()

    db.session.expire_all()
    assert terms_of(row) == OneTimeTerms(_COMES_OUT)
    assert (row.pay_period_id, row.user_id) == (seed_periods[1].id, seed_user["user"].id)


#: Paycheck 2's first day, and two moments beside its start.  At 11:30 PM Eastern the night
#: before it is already Jan 30 in UTC, so a rule reading that clock would call an expense typed
#: then late.
_BEGINS = date(2026, 1, 30)
_THE_NIGHT_BEFORE = datetime(2026, 1, 30, 4, 30, tzinfo=timezone.utc)
_THAT_MORNING = datetime(2026, 1, 30, 5, 30, tzinfo=timezone.utc)


def _typed_at(row, moment):
    """Store *moment* as when *row* was made, committed."""
    db.session.execute(
        sa.text("UPDATE budget.transactions SET created_at = :at WHERE id = :id"),
        {"at": moment, "id": row.id},
    )
    db.session.commit()
    return row.id


def _a_row_of_each(seed_user, periods):
    """One row for each thing the way up tells apart, and what it must say of it."""
    assert periods[2].start_date == _BEGINS
    before, after = _THE_NIGHT_BEFORE, _THAT_MORNING
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        observed_on=periods[0].start_date,
    )
    db.session.commit()
    fee = charged_under(
        seed_user, periods, card, CardItemKindEnum.FEE,
        ("35.00", periods[2].start_date, None),
    )
    rent = generate_row_of(make_expense_template(db.session, seed_user), periods[2])
    db.session.commit()
    return {
        _typed_at(_bought(seed_user, periods[2], "Trip"), before): _ON_TOP,
        _typed_at(_bought(seed_user, periods[2], "Tire"), after): _COMES_OUT,
        _typed_at(_bought(
            seed_user, periods[2], "Gift", TxnTypeEnum.INCOME,
        ), before): None,
        _typed_at(fee, after): None,
        _typed_at(rent, before): None,
    }


def test_the_way_down_takes_it_off_and_the_way_up_answers_again(
    seed_user, seed_periods,
):
    """All of it goes, and each row comes back with what one typed then would say."""
    expected = _a_row_of_each(seed_user, seed_periods)
    item = make_expense_template(
        db.session, seed_user, name="Unplanned", is_envelope=True,
    )
    item.takes_one_time_expenses = True
    db.session.commit()
    every_part = _added()
    assert len(every_part) == 10

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert _added() == set()

    run_migration_callable(_MIGRATION.upgrade, db.session)

    db.session.expire_all()
    assert _added() == every_part
    assert {
        row_id: terms_of(db.session.get(Transaction, row_id)) for row_id in expected
    } == {
        row_id: NOT_ASKED if answer is None else OneTimeTerms(answer)
        for row_id, answer in expected.items()
    }
    assert item.takes_one_time_expenses is False
