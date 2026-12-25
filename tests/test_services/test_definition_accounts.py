"""Which account an item is on now, and which each of its occurrences is on.

step#5218's task#7041: :mod:`app.services.definition_accounts`, the one place either
question is answered.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import (
    LineAccounts,
    MoneyAccounts,
    accounts_of,
    accounts_on,
    as_the_item_holds_them,
    newest_account_columns,
    row_account_columns,
)
from app.services.recurring_definition import UnsavedDefinition
from tests._test_helpers import (
    bare_expense_template,
    create_savings_account,
    generate_row_of,
    make_expense_template,
    make_transfer_template,
)


class TestTheAccountsOfOnePlace:
    """``LineAccounts.at``: the first set that had not ended by the place, else the newest."""

    #: On account 7 for its first two, on 8 for the next three, and on 9 since.
    _MOVED_TWICE = LineAccounts(
        MoneyAccounts(account_id=9),
        ((2, MoneyAccounts(account_id=7)), (5, MoneyAccounts(account_id=8))),
    )

    @pytest.mark.parametrize("place, account_id", [
        (1, 7), (2, 7), (3, 8), (5, 8), (6, 9), (400, 9),
    ])
    def test_each_place_is_on_the_set_that_held_it(self, place, account_id):
        """A set holds its last place itself, and the next set the one after it."""
        assert self._MOVED_TWICE.at(place) == MoneyAccounts(account_id=account_id)

    def test_a_row_with_no_place_goes_with_the_item(self):
        """An item's row its schedule does not name was never one of an earlier set's."""
        assert self._MOVED_TWICE.at(None) == MoneyAccounts(account_id=9)

    def test_an_item_never_moved_is_on_one_account_throughout(self):
        """No ended set, so its first place reads as its newest does."""
        still = LineAccounts(MoneyAccounts(from_account_id=1, to_account_id=2))

        assert still.at(1) == still.at(None) == still.newest


class TestWhatMoneyAccountsSay:
    """The ids a reader compares, and the one a card would count the money on."""

    def test_a_transfer_names_its_source_first_and_goes_to_its_destination(self):
        """Checking 1 to a card 2: the card counts it."""
        accounts = MoneyAccounts(from_account_id=1, to_account_id=2)

        assert accounts.ids == (1, 2)
        assert accounts.destination_id == 2

    def test_a_bill_is_its_own_destination(self):
        """A charge on a card 3 is counted by it."""
        accounts = MoneyAccounts(account_id=3)

        assert accounts.ids == (3,)
        assert accounts.destination_id == 3

    def test_a_blank_form_names_none(self):
        """Nothing chosen yet, so nothing to open its books on."""
        assert MoneyAccounts().ids == ()
        assert MoneyAccounts().destination_id is None


class TestWhatAnItemAndARowAreReadBy:
    """Off the item's own columns and its schedule's ended sets; off a row's own columns."""

    def test_a_bill_moved_from_its_third(
        self, seed_user, seed_periods,
    ):
        """$1,200.00 of rent, on Checking for two and on Savings since.

        The set is read before the save that adds it is loaded again, when the later of two
        still stands first.
        """
        del seed_periods
        checking = seed_user["account"].id
        savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
        reserve = create_savings_account(seed_user, db.session, "Reserve", Decimal("0.00"))
        rent = make_expense_template(db.session, seed_user, account=savings)
        rent.recurrence_rule.bill_ended_accounts.extend([
            BillEndedAccount(until_place=5, account_id=reserve.id),
            BillEndedAccount(until_place=2, account_id=checking),
        ])
        db.session.flush()

        accounts = accounts_of(rent)

        assert accounts.newest == MoneyAccounts(account_id=savings.id)
        assert [accounts.at(place).account_id for place in (1, 2, 3, 5, 6)] == [
            checking, checking, reserve.id, reserve.id, savings.id,
        ]

    def test_a_transfer_moved_from_its_second(self, seed_user, seed_periods):
        """Both accounts are the set's, though the edit changed one of them."""
        del seed_periods
        checking = seed_user["account"].id
        savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
        reserve = create_savings_account(seed_user, db.session, "Reserve", Decimal("0.00"))
        put_by = make_transfer_template(db.session, seed_user, savings)
        put_by.newest_from_account_id = reserve.id
        put_by.recurrence_rule.transfer_ended_accounts.append(TransferEndedAccounts(
            until_place=1, from_account_id=checking, to_account_id=savings.id,
        ))
        db.session.flush()

        accounts = accounts_of(put_by)

        assert accounts.at(1).ids == (checking, savings.id)
        assert accounts.at(2).ids == (reserve.id, savings.id)

    def test_an_item_that_does_not_repeat_has_the_one_it_is_on(self, seed_user):
        """No schedule, so no place it could have left an account at."""
        one_off = bare_expense_template(db.session, seed_user)

        assert accounts_of(one_off) == LineAccounts(
            MoneyAccounts(account_id=seed_user["account"].id),
        )

    def test_a_form_not_saved_and_nothing_at_all(self):
        """The preview's item is read as a saved one, and a payroll line names no account."""
        assert accounts_of(UnsavedDefinition(
            newest_to_account_id=2, newest_from_account_id=1,
        )).newest.ids == (1, 2)
        assert accounts_of(None) == LineAccounts(MoneyAccounts())

    def test_a_row_says_where_it_sits(self, seed_user, seed_periods):
        """Whatever its item says: the row's column is the one the balance counts."""
        savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
        rent = make_expense_template(db.session, seed_user)
        row = generate_row_of(rent, seed_periods[0])
        rent.newest_account_id = savings.id

        assert accounts_on(row) == MoneyAccounts(account_id=seed_user["account"].id)

    def test_the_columns_of_each_table(self):
        """One for a bill and its rows, two for a transfer and its rows."""
        assert newest_account_columns(TransactionTemplate) == (
            TransactionTemplate.newest_account_id,
        )
        assert newest_account_columns(TransferTemplate) == (
            TransferTemplate.newest_from_account_id, TransferTemplate.newest_to_account_id,
        )
        assert row_account_columns(Transaction) == (Transaction.account_id,)
        assert row_account_columns(Transfer) == (
            Transfer.from_account_id, Transfer.to_account_id,
        )


def test_what_a_form_posts_takes_the_items_names():
    """Each account under its ``newest_`` name, and every other field as it was."""
    assert as_the_item_holds_them({
        "name": "Rent", "account_id": 3, "from_account_id": 1, "to_account_id": 2,
    }) == {
        "name": "Rent", "newest_account_id": 3, "newest_from_account_id": 1,
        "newest_to_account_id": 2,
    }
