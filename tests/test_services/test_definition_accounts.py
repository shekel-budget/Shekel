"""Which account an item is on now, which each of its bills is on, and what a save leaves.

step#5218's task#7041 and task#7044: :mod:`app.services.definition_accounts`, the one place any
of the three is answered.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import (
    NO_GOALS,
    MoneyAccounts,
    accounts_of,
    accounts_on,
    as_the_item_holds_them,
    ended_sets,
    moved,
    moves_money_in,
    newest_account_columns,
    pays_its_account_from,
    row_account_columns,
    write_accounts,
)
from app.services.recurring_definition import UnsavedDefinition
from app.utils.by_day import ByDay
from tests._empty import EMPTY_TUPLE
from tests._test_helpers import (
    bare_expense_template,
    create_savings_account,
    generate_row_of,
    make_expense_template,
)


_FEB_9, _FEB_10 = date(2026, 2, 9), date(2026, 2, 10)
_FEB_28, _MAR_1 = date(2026, 2, 28), date(2026, 3, 1)
_MAR_11, _MAR_12 = date(2026, 3, 11), date(2026, 3, 12)
_APR_30, _MAY_1 = date(2026, 4, 30), date(2026, 5, 1)

#: The accounts the made-up items move between, by id.
_CHECKING, _SAVINGS, _CREDIT_UNION, _HOUSE_FUND = 1, 2, 3, 4


def _bill(account_id):
    """The accounts of a bill on *account_id*."""
    return MoneyAccounts(account_id=account_id)


def _between(source, destination):
    """The accounts of a transfer from *source* to *destination*."""
    return MoneyAccounts(from_account_id=source, to_account_id=destination)


class TestWhatASaveLeavesABillOn:
    """:func:`moved`: with a day typed the bills from it on, and with none every one."""

    def test_no_day_typed_moves_every_one(self):
        """**ruling#5375**: nothing is kept of the account it was on, nor of a change waiting."""
        waiting = ByDay(_bill(_SAVINGS), ((_FEB_28, _bill(_CHECKING)),))

        assert moved(ByDay(_bill(_CHECKING)), _bill(_SAVINGS), None) == ByDay(_bill(_SAVINGS))
        assert moved(waiting, _bill(_CREDIT_UNION), None) == ByDay(_bill(_CREDIT_UNION))

    def test_a_day_typed_keeps_the_ones_before_it(self):
        """**ruling#5374**: from Mar 1, so Feb 28's is on Checking and Mar 1's on Savings."""
        left = moved(ByDay(_bill(_CHECKING)), _bill(_SAVINGS), _MAR_1)

        assert left == ByDay(_bill(_SAVINGS), ((_FEB_28, _bill(_CHECKING)),))
        assert left.on(_FEB_28) == _bill(_CHECKING)
        assert left.on(_MAR_1) == _bill(_SAVINGS)

    def test_a_day_before_a_change_waiting_keeps_the_one_in_force(self):
        """Savings from Mar 12, then Credit union from Feb 10: Checking until Feb 9.

        The item's own account by then is Savings, which held no bill before Feb 10.
        """
        waiting = moved(ByDay(_bill(_CHECKING)), _bill(_SAVINGS), _MAR_12)

        assert moved(waiting, _bill(_CREDIT_UNION), _FEB_10) == ByDay(
            _bill(_CREDIT_UNION), ((_FEB_9, _bill(_CHECKING)),),
        )

    def test_a_day_after_an_earlier_change_keeps_both(self):
        """Savings from Feb 10, then Credit union from Mar 12: three accounts in turn."""
        once = moved(ByDay(_bill(_CHECKING)), _bill(_SAVINGS), _FEB_10)

        assert moved(once, _bill(_CREDIT_UNION), _MAR_12) == ByDay(
            _bill(_CREDIT_UNION),
            ((_FEB_9, _bill(_CHECKING)), (_MAR_11, _bill(_SAVINGS))),
        )

    def test_back_from_the_same_day_leaves_no_trace(self):
        """Savings from Mar 1, then Checking from Mar 1: it never moved."""
        once = moved(ByDay(_bill(_CHECKING)), _bill(_SAVINGS), _MAR_1)

        assert moved(once, _bill(_CHECKING), _MAR_1) == ByDay(_bill(_CHECKING))

    @pytest.mark.parametrize("starts", [None, _FEB_10, _MAY_1])
    def test_a_save_that_changes_no_account_changes_no_day(self, starts):
        """A rename, or a new amount from a day of its own, leaves a change waiting alone."""
        waiting = ByDay(_bill(_SAVINGS), ((_FEB_28, _bill(_CHECKING)),))

        assert moved(waiting, _bill(_SAVINGS), starts) is waiting


class TestWhatASaveLeavesATransferOn:
    """Only the side its owner changed is changed, in every stretch the save reaches."""

    #: $200.00 from Checking to Savings, to leave Credit union instead from May 1.
    _WAITING = ByDay(
        _between(_CREDIT_UNION, _SAVINGS), ((_APR_30, _between(_CHECKING, _SAVINGS)),),
    )

    def test_a_new_destination_keeps_the_source_still_to_change(self):
        """To House fund with no day typed: Checking pays it until Apr 30 all the same."""
        assert moved(self._WAITING, _between(_CREDIT_UNION, _HOUSE_FUND), None) == ByDay(
            _between(_CREDIT_UNION, _HOUSE_FUND),
            ((_APR_30, _between(_CHECKING, _HOUSE_FUND)),),
        )

    def test_and_from_a_day_between_the_two(self):
        """To House fund from Mar 1: three stretches, one change at each end of the middle."""
        assert moved(self._WAITING, _between(_CREDIT_UNION, _HOUSE_FUND), _MAR_1) == ByDay(
            _between(_CREDIT_UNION, _HOUSE_FUND),
            (
                (_FEB_28, _between(_CHECKING, _SAVINGS)),
                (_APR_30, _between(_CHECKING, _HOUSE_FUND)),
            ),
        )

    def test_both_sides_changed_at_once(self):
        """Every one of them, both sides, so the change waiting is written over."""
        assert moved(self._WAITING, _between(_SAVINGS, _HOUSE_FUND), None) == ByDay(
            _between(_SAVINGS, _HOUSE_FUND),
        )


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
        assert MoneyAccounts().ids == EMPTY_TUPLE
        assert MoneyAccounts().destination_id is None


class TestWhatAnItemAndARowAreReadBy:
    """Off the item's own columns and its ended sets; off a row's own columns."""

    def test_a_bill_moved_twice(self, seed_user):
        """$1,200.00 of rent, on Checking until Feb 9, on Reserve until Feb 28, on Savings since.

        The sets are read before the save that adds them is loaded again, when the later of
        two still stands first.
        """
        checking = seed_user["account"].id
        savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
        reserve = create_savings_account(seed_user, db.session, "Reserve", Decimal("0.00"))
        rent = bare_expense_template(db.session, seed_user)
        rent.newest_account_id = savings.id
        rent.ended_accounts.extend([
            BillEndedAccount(until_day=_FEB_28, account_id=reserve.id),
            BillEndedAccount(until_day=_FEB_9, account_id=checking),
        ])
        db.session.flush()

        accounts = accounts_of(rent)

        assert accounts.newest == MoneyAccounts(account_id=savings.id)
        assert [
            accounts.on(day).account_id for day in (_FEB_9, _FEB_10, _FEB_28, _MAR_1)
        ] == [checking, reserve.id, reserve.id, savings.id]

    def test_an_item_never_moved_has_the_one_it_is_on(self, seed_user):
        """Whichever day is asked."""
        bill = bare_expense_template(db.session, seed_user)

        assert accounts_of(bill) == ByDay(
            MoneyAccounts(account_id=seed_user["account"].id),
        )

    def test_a_form_not_saved_and_nothing_at_all(self):
        """The preview's item is read as a saved one, and a payroll line names no account."""
        assert accounts_of(UnsavedDefinition(
            newest_to_account_id=2, newest_from_account_id=1,
        )).newest.ids == (1, 2)
        assert accounts_of(None) == ByDay(MoneyAccounts())

    def test_a_form_that_would_move_a_saved_one(self):
        """What the save would leave is read back as the save would write it."""
        left = moved(
            ByDay(_between(_CHECKING, _SAVINGS)), _between(_CHECKING, _HOUSE_FUND), _MAR_1,
        )

        assert accounts_of(UnsavedDefinition(
            newest_to_account_id=_HOUSE_FUND, newest_from_account_id=_CHECKING,
            ended_accounts=ended_sets(left),
        )) == left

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


class TestTheOneWriter:
    """:func:`write_accounts` stores what a save leaves, and a second save writes over it."""

    def test_a_bill_moved_and_moved_again(self, seed_user):
        """Each save reads back as it was worked out, the set under one day written in place."""
        savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
        reserve = create_savings_account(seed_user, db.session, "Reserve", Decimal("0.00"))
        bill = bare_expense_template(db.session, seed_user)
        checking = seed_user["account"].id
        for to, starts, until in (
            (savings.id, _MAR_1, [(_FEB_28, checking)]),
            (reserve.id, _MAR_12, [(_FEB_28, checking), (_MAR_11, savings.id)]),
            (savings.id, _MAR_12, [(_FEB_28, checking)]),
            (reserve.id, None, []),
        ):
            write_accounts(bill, moved(accounts_of(bill), _bill(to), starts), NO_GOALS)
            db.session.commit()

            assert bill.newest_account_id == to
            assert [
                (ended.until_day, ended.account_id) for ended in bill.ended_accounts
            ] == until

    def test_a_set_under_the_same_day_changes_its_account(self, seed_user):
        """A transfer's source, still to change on May 1, and then its destination for all."""
        savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
        reserve = create_savings_account(seed_user, db.session, "Reserve", Decimal("0.00"))
        house = create_savings_account(seed_user, db.session, "House", Decimal("0.00"))
        checking = seed_user["account"].id
        put_by = TransferTemplate(
            user_id=seed_user["user"].id, name="Put by",
            newest_from_account_id=checking, newest_to_account_id=savings.id,
        )
        db.session.add(put_by)
        write_accounts(put_by, moved(
            accounts_of(put_by), _between(reserve.id, savings.id), _MAY_1,
        ), NO_GOALS)
        db.session.commit()

        write_accounts(put_by, moved(
            accounts_of(put_by), _between(reserve.id, house.id), None,
        ), NO_GOALS)
        db.session.commit()

        assert accounts_of(put_by) == ByDay(
            _between(reserve.id, house.id), ((_APR_30, _between(checking, house.id)),),
        )


def test_the_items_with_a_bill_on_an_account(seed_user):
    """One on it, one that was up to a day, and neither of a third that never was."""
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    on_it, left_it, never = (
        bare_expense_template(db.session, seed_user, name=name)
        for name in ("On it", "Left it", "Never")
    )
    write_accounts(on_it, ByDay(_bill(savings.id)), NO_GOALS)
    write_accounts(
        left_it, moved(ByDay(_bill(savings.id)), accounts_of(left_it).newest, _MAR_1), NO_GOALS,
    )
    db.session.commit()

    assert {
        one.id for one in db.session.query(TransactionTemplate).filter(
            moves_money_in(TransactionTemplate, savings.id),
        )
    } == {on_it.id, left_it.id}
    assert never.newest_account_id == seed_user["account"].id


@pytest.mark.parametrize("before, begins", [
    ((_CHECKING, _CREDIT_UNION), _MAR_1),
    ((_HOUSE_FUND, _SAVINGS), _FEB_10),
])
def test_when_a_transfer_begins_to_pay_its_account(before, begins):
    """A move of where it goes is waited for, and one of where it comes from is not."""
    source, destination = before
    transfer = TransferTemplate(
        newest_from_account_id=_CHECKING, newest_to_account_id=_SAVINGS,
        ended_accounts=[TransferEndedAccounts(
            until_day=_FEB_28, from_account_id=source, to_account_id=destination,
        )],
    )

    assert pays_its_account_from(transfer, _FEB_10) == begins
    assert pays_its_account_from(transfer, _MAR_11) == _MAR_11


def test_what_a_form_posts_takes_the_items_names():
    """Each account under its ``newest_`` name, and every other field as it was."""
    assert as_the_item_holds_them({
        "name": "Rent", "account_id": 3, "from_account_id": 1, "to_account_id": 2,
    }) == {
        "name": "Rent", "newest_account_id": 3, "newest_from_account_id": 1,
        "newest_to_account_id": 2,
    }
