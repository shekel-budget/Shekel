"""An opening names the balance its owner typed: the schema, and its revision (step#7251).

Revision ``b41f7e29d6c8`` lets an opening name one of its account's typed balances in place of a
day and a figure of its own, and names one for each governing opening its owner stated that has
one of the same day and figure.  Graded on this test's own clone:

* what the table refuses: a row that names a balance and states anything itself, one that does
  neither, and one naming another account's balance;
* the way down, which gives each named row its balance's day and figure back, and the way up,
  which names it again;
* which openings the way up names, and which it leaves as they are;
* that no account's day or figure moves in either direction.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import AccountOpeningSourceEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.account_opening import AccountOpening
from app.services.cash_ledger import account_opening_fact
from tests._statement_rows import an_import
from tests._test_helpers import (
    account_never_asserted,
    append_balance_assertion,
    constraint_name_from,
    create_account_via_service,
    load_migration_module,
    run_migration_callable,
    settle_instant_on,
)

_MIGRATION = load_migration_module("b41f7e29d6c8_an_opening_names_the_balance_he_typed.py")

_OPENED = date(2026, 1, 9)

#: Each opening's row as the older code reads it, on either side of the revision.
_STATED = (
    "SELECT id, account_id, opened_on, opening_equity FROM budget.account_openings "
    "ORDER BY id"
)

_DAY_IN_SQL = "SELECT budget.account_books_opened_on(:a)"

_NAMES_A_BALANCE = (
    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'budget' "
    "AND table_name = 'account_openings' AND column_name = 'balance_id'"
)


def _account(seed_user, name, figure="500.00", kind="Savings"):
    """An account added as the app adds one, holding *figure* at the close of :data:`_OPENED`."""
    account = create_account_via_service(
        seed_user, db.session, kind, name, Decimal(figure), _OPENED,
    )
    db.session.commit()
    return account


def _stating(account, source, figure="500.00", rewards=None):
    """Append an opening that states *figure* on :data:`_OPENED` itself, as older ones do."""
    row = AccountOpening(
        account_id=account.id, opened_on=_OPENED, opening_equity=Decimal(figure),
        source_id=ref_cache.account_opening_source_id(source),
        opening_rewards=rewards,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _never_typed(seed_user, name, figure="500.00"):
    """An account its owner stated an opening for, with no balance ever typed."""
    account = account_never_asserted(seed_user, db.session, name=name)
    _stating(account, AccountOpeningSourceEnum.USER_DECLARED, figure)
    return account


def _said(account):
    """What *account*'s books opened with, as every reader is told: its day and its figure."""
    db.session.expire_all()
    fact = account_opening_fact(account.id)
    in_sql = db.session.execute(sa.text(_DAY_IN_SQL), {"a": account.id}).scalar()
    assert in_sql == fact.opened_on
    return fact.opened_on, fact.opening_equity


def _down():
    """The revision's downgrade, on this clone."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _up():
    """The revision's upgrade, on this clone."""
    run_migration_callable(_MIGRATION.upgrade, db.session)


@pytest.mark.usefixtures("seed_periods")
class TestWhatTheTableRefuses:
    """A row names a balance of its own account, or states both, and never half of either."""

    @pytest.mark.parametrize(("names_one", "day", "figure"), [
        pytest.param(True, _OPENED, Decimal("500.00"), id="both"),
        pytest.param(True, _OPENED, None, id="a name and a day"),
        pytest.param(True, None, Decimal("500.00"), id="a name and a figure"),
        pytest.param(False, _OPENED, None, id="a day alone"),
        pytest.param(False, None, Decimal("500.00"), id="a figure alone"),
        pytest.param(False, None, None, id="neither"),
    ])
    def test_a_row_names_one_or_states_both(self, seed_user, names_one, day, figure):
        """Six ways to do both or half: each refused by the one check."""
        account = _account(seed_user, "Halves")
        standing = account_opening_fact(account.id)
        db.session.add(AccountOpening(
            account_id=account.id, source_id=standing.source_id,
            balance_id=standing.balance_id if names_one else None,
            opened_on=day, opening_equity=figure,
        ))

        with pytest.raises(IntegrityError) as refused:
            db.session.flush()

        assert constraint_name_from(refused.value) == "ck_account_openings_named_or_stated"
        db.session.rollback()

    def test_another_accounts_balance_is_refused(self, seed_user):
        """Savings' opening may not be what Checking was typed to hold."""
        savings, checking = _account(seed_user, "Mine"), _account(seed_user, "Other")
        db.session.add(AccountOpening(
            account_id=savings.id,
            source_id=account_opening_fact(savings.id).source_id,
            balance_id=account_opening_fact(checking.id).balance_id,
        ))

        with pytest.raises(IntegrityError) as refused:
            db.session.flush()

        assert constraint_name_from(refused.value) == "fk_account_openings_balance"
        db.session.rollback()


@pytest.mark.usefixtures("seed_periods")
class TestDownAndUpAgain:
    """The revision's two steps over openings of every kind."""

    def test_a_named_balance_is_written_back_and_named_again(self, seed_user):
        """$500.00 on Jan 9: named, then the row's own, then named, and never another figure."""
        account = _account(seed_user, "Round trip")
        balance_id = account_opening_fact(account.id).balance_id
        assert _said(account) == (_OPENED, Decimal("500.00"))

        _down()

        assert db.session.execute(sa.text(_NAMES_A_BALANCE)).scalar() == 0
        assert [
            (row.opened_on, row.opening_equity)
            for row in db.session.execute(sa.text(_STATED))
            if row.account_id == account.id
        ] == [(_OPENED, Decimal("500.00"))]
        assert db.session.execute(
            sa.text(_DAY_IN_SQL), {"a": account.id},
        ).scalar() == _OPENED

        _up()

        assert account_opening_fact(account.id).balance_id == balance_id
        assert _said(account) == (_OPENED, Decimal("500.00"))

    def test_the_older_rule_that_none_is_rewritten_stands_after_it(self, seed_user):
        """The way down lifts the append-only rule for one statement, and puts it back."""
        account = _account(seed_user, "Fixed")
        _down()

        with pytest.raises(sa.exc.DBAPIError, match="append-only"):
            db.session.execute(sa.text(
                "UPDATE budget.account_openings SET opening_equity = 1 WHERE account_id = :a"
            ), {"a": account.id})
        db.session.rollback()
        _up()

    def test_only_an_opening_he_stated_and_typed_is_named(self, seed_user):
        """One of five gains a row; the other four stand as they were.

        * *Typed*: he stated $500.00 for a day he typed $500.00 for.  Named.
        * *Worked out*: the app worked the same figure out.
        * *Another figure*: he stated $450.00, and typed $500.00.
        * *Never typed*: he stated $500.00 and typed no balance.
        * *From the bank*: the only $500.00 of that day is a statement's.
        """
        typed = _account(seed_user, "Typed")
        _stating(typed, AccountOpeningSourceEnum.USER_DECLARED)
        worked_out = _account(seed_user, "Worked out")
        _stating(worked_out, AccountOpeningSourceEnum.MIGRATION_DERIVED)
        another = _account(seed_user, "Another figure")
        _stating(another, AccountOpeningSourceEnum.USER_DECLARED, "450.00")
        never = _never_typed(seed_user, "Never typed")
        from_the_bank = _never_typed(seed_user, "From the bank")
        statement = an_import(seed_user, from_the_bank)
        statement.stated_balance, statement.stated_balance_on = Decimal("500.00"), _OPENED
        db.session.flush()
        db.session.add(AccountAnchorHistory(
            account_id=from_the_bank.id, anchor_balance=Decimal("500.00"),
            observed_on=_OPENED, statement_import_id=statement.id,
        ))
        db.session.commit()
        every = [typed, worked_out, another, never, from_the_bank]
        before = {account.id: _said(account) for account in every}

        _down()
        stood = {row.id for row in db.session.execute(sa.text(_STATED))}
        _up()

        assert {account.id: _said(account) for account in every} == before
        assert account_opening_fact(typed.id).balance_id is not None
        for account in (worked_out, another, never, from_the_bank):
            assert account_opening_fact(account.id).balance_id is None, account.name
        added = db.session.query(AccountOpening).filter(AccountOpening.id.notin_(stood))
        assert {row.account_id for row in added} & {account.id for account in every} == {
            typed.id,
        }

    def test_the_row_it_adds_keeps_what_he_said_and_when(self, seed_user):
        """A card's $6.37 of cash back and the moment he typed it come across with the name."""
        card = _account(seed_user, "Visa", "-250.00", kind="Credit Card")
        _stating(
            card, AccountOpeningSourceEnum.USER_DECLARED, "-250.00", Decimal("6.37"),
        )
        before = account_opening_fact(card.id)

        _down()
        _up()

        db.session.expire_all()
        after = account_opening_fact(card.id)
        assert after.opening_id > before.opening_id
        assert (after.opening_rewards, after.recorded_at, after.source_id) == (
            Decimal("6.37"), before.recorded_at, before.source_id,
        )

    def test_of_two_equal_balances_the_first_is_named(self, seed_user):
        """$500.00 typed for the day, $480.00, then $500.00 again: the first of them is named.

        So none of the three is left before the account's own first balance.
        """
        account = _account(seed_user, "Thrice")
        first = account_opening_fact(account.id).balance_id
        noon = settle_instant_on(_OPENED)
        for hours, figure in ((1, "480.00"), (2, "500.00")):
            append_balance_assertion(
                db.session, account, Decimal(figure), noon,
                recorded_at=db.session.get(AccountAnchorHistory, first).created_at
                + timedelta(hours=hours),
            )
        db.session.commit()

        _down()
        _up()

        assert account_opening_fact(account.id).balance_id == first
