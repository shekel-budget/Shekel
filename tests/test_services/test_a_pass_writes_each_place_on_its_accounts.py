"""A pass writes each occurrence of an item on the account the item is on that day.

step#5218's task#7041 and task#7044.  Rent of every paycheck was on Checking until the day
before its third and is on Savings since; a transfer into Savings came out of Checking for
its first two and comes out of Reserve since.  Whenever a pass makes those rows, or brings
them into line, the first two are on Checking.
"""

from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import accounts_on
from app.services.generation_schedule import GenerationSchedule
from app.services.use_the_template import sits_off_its_definitions_accounts
from tests._seed_owner_fixtures import SEED_USER_BOOTSTRAP_START, build_periods_today
from tests._test_helpers import (
    create_savings_account,
    make_expense_template,
    make_transfer_template,
)

#: Either pass makes a row where an occurrence has none: a schedule's extension, and an edit's.
_EITHER_PASS = pytest.mark.parametrize(
    "act", ["generate_for_template", "regenerate_for_template"],
)

#: The seed schedule's ten paychecks, one occurrence in each.
_PLACES = range(1, 11)


class _Accounts(NamedTuple):
    """The three accounts the items move between, by id."""

    checking: int
    savings: int
    reserve: int


@pytest.fixture(name="accounts")
def _three_accounts(seed_user):
    """Each open before the first paycheck, so no occurrence is one its opening counted."""
    savings, reserve = (
        create_savings_account(
            seed_user, db.session, name, Decimal("5000.00"),
            observed_on=SEED_USER_BOOTSTRAP_START,
        )
        for name in ("Savings", "Reserve")
    )
    db.session.commit()
    return _Accounts(seed_user["account"].id, savings.id, reserve.id)


@pytest.fixture(name="paychecks", autouse=True)
def _paychecks(seed_user, accounts):
    """Ten paychecks, today in the fifth, planned once the accounts are open."""
    del accounts
    return build_periods_today(db, seed_user)


@pytest.fixture(name="rent")
def _rent(seed_user, paychecks):
    """$1,200.00 of every paycheck, on Checking from its first."""
    del paychecks
    return make_expense_template(db.session, seed_user)


@pytest.fixture(name="put_by")
def _put_by(seed_user, accounts, paychecks):
    """$200.00 of every paycheck, from Checking to Savings from its first."""
    del paychecks
    savings = db.session.get(type(seed_user["account"]), accounts.savings)
    return make_transfer_template(db.session, seed_user, savings)


def _moved_from_the_third(item, accounts, paychecks):
    """Move *item* as an account change from its third paycheck's first day leaves it."""
    until_day = paychecks[2].start_date - timedelta(days=1)
    if hasattr(item, "newest_account_id"):
        item.newest_account_id = accounts.savings
        item.ended_accounts.append(
            BillEndedAccount(until_day=until_day, account_id=accounts.checking),
        )
    else:
        item.newest_from_account_id = accounts.reserve
        item.ended_accounts.append(TransferEndedAccounts(
            until_day=until_day, from_account_id=accounts.checking,
            to_account_id=accounts.savings,
        ))
    db.session.flush()


def _pass_over(item, paychecks, engine, act):
    """Run *engine*'s *act* for *item* over every paycheck."""
    schedule = GenerationSchedule.for_period_ids(
        BalanceContext.build(item.user_id), {period.id for period in paychecks},
    )
    getattr(engine, act)(item, schedule, schedule.ctx.scenario.id)
    db.session.flush()


def _by_place(model, link, item):
    """``{place: the accounts its row sits on}`` for *item*'s rows."""
    return {
        row.place_in_line: accounts_on(row).ids
        for row in db.session.query(model).filter(link == item.id)
    }


def _rows_of_rent(rent):
    """Where each of the rent's rows sits."""
    return _by_place(Transaction, Transaction.template_id, rent)


def _rows_put_by(put_by):
    """Which two accounts each of the transfers is between."""
    return _by_place(Transfer, Transfer.transfer_template_id, put_by)


class TestABill:
    """The rent, on Checking for two paychecks and on Savings for the eight since."""

    @staticmethod
    def _expected(accounts):
        """Where each of its ten rows belongs."""
        return {
            place: (accounts.checking if place <= 2 else accounts.savings,)
            for place in _PLACES
        }

    @_EITHER_PASS
    def test_new_rows_are_made_on_their_own(self, rent, accounts, paychecks, act):
        """A schedule planned after the move plans its older bills where they were due."""
        _moved_from_the_third(rent, accounts, paychecks)

        _pass_over(rent, paychecks, recurrence_engine, act)

        assert _rows_of_rent(rent) == self._expected(accounts)

    def test_rows_already_there_are_brought_to_their_own(self, rent, accounts, paychecks):
        """All ten were made on Checking; the eight from the third go to Savings."""
        _pass_over(rent, paychecks, recurrence_engine, "generate_for_template")
        assert set(_rows_of_rent(rent).values()) == {(accounts.checking,)}
        _moved_from_the_third(rent, accounts, paychecks)

        _pass_over(rent, paychecks, recurrence_engine, "regenerate_for_template")

        assert _rows_of_rent(rent) == self._expected(accounts)

    def test_an_answer_of_move_puts_a_row_on_its_own(self, rent, accounts, paychecks):
        """A row its owner put on Reserve: the second goes to Checking, the sixth to Savings."""
        _moved_from_the_third(rent, accounts, paychecks)
        _pass_over(rent, paychecks, recurrence_engine, "generate_for_template")
        moved = db.session.query(Transaction).filter(
            Transaction.template_id == rent.id, Transaction.place_in_line.in_((2, 6)),
        ).all()
        for row in moved:
            row.account_id = accounts.reserve
            row.is_override = True
        db.session.commit()

        recurrence_engine.resolve_conflicts(
            [row.id for row in moved], "move", BalanceContext.build(rent.user_id),
        )

        assert _rows_of_rent(rent) == self._expected(accounts)

    def test_a_row_on_the_account_its_item_left_is_not_off_it(
        self, rent, accounts, paychecks,
    ):
        """The first two are where they belong, and would not be asked about."""
        _pass_over(rent, paychecks, recurrence_engine, "generate_for_template")
        _moved_from_the_third(rent, accounts, paychecks)

        off = {
            row.place_in_line for row in db.session.query(Transaction).filter(
                Transaction.template_id == rent.id,
            ) if sits_off_its_definitions_accounts(row, row.day_off_a_card)
        }

        assert off == set(range(3, 11))


class TestATransfer:
    """Put by into Savings, from Checking for two paychecks and from Reserve since."""

    @staticmethod
    def _expected(accounts):
        """Which two accounts each of its ten transfers is between."""
        return {
            place: (
                accounts.checking if place <= 2 else accounts.reserve, accounts.savings,
            )
            for place in _PLACES
        }

    @_EITHER_PASS
    def test_new_ones_are_made_between_their_own(self, put_by, accounts, paychecks, act):
        """Both accounts are the day's, whichever of them the edit changed."""
        _moved_from_the_third(put_by, accounts, paychecks)

        _pass_over(put_by, paychecks, transfer_recurrence, act)

        assert _rows_put_by(put_by) == self._expected(accounts)

    def test_ones_already_there_are_brought_to_their_own(
        self, put_by, accounts, paychecks,
    ):
        """All ten were made from Checking; the eight from the third come from Reserve."""
        _pass_over(put_by, paychecks, transfer_recurrence, "generate_for_template")
        _moved_from_the_third(put_by, accounts, paychecks)

        _pass_over(put_by, paychecks, transfer_recurrence, "regenerate_for_template")

        assert _rows_put_by(put_by) == self._expected(accounts)

    def test_an_answer_of_move_puts_one_between_its_own(
        self, put_by, accounts, paychecks,
    ):
        """Its owner turned the second and the sixth round to come from the other account."""
        _moved_from_the_third(put_by, accounts, paychecks)
        _pass_over(put_by, paychecks, transfer_recurrence, "generate_for_template")
        moved = db.session.query(Transfer).filter(
            Transfer.transfer_template_id == put_by.id,
            Transfer.place_in_line.in_((2, 6)),
        ).all()
        for row in moved:
            row.from_account_id = (
                accounts.reserve if row.place_in_line == 2 else accounts.checking
            )
            row.is_override = True
        db.session.commit()

        transfer_recurrence.resolve_conflicts(
            [row.id for row in moved], "move", BalanceContext.build(put_by.user_id),
        )

        assert _rows_put_by(put_by) == self._expected(accounts)
