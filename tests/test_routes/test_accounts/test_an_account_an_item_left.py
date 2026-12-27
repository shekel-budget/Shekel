"""Archiving and deleting an account that an item was moved off.

step#5218's task#7041 and task#7044.  The item keeps the account for its earlier
occurrences.  While one of them is still to come the item is in use there, and either door
refuses as it does for an item on the account today.  Once they are all in paychecks that
have ended they are its history: it is archived, and a delete archives it instead.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.account import Account
from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transfer_template import TransferTemplate
from app.utils.dates import display_today
from tests._test_helpers import (
    create_savings_account,
    make_expense_template,
    make_transfer_template,
)

from ._helpers import _add_card, _flashes, _reload

#: Today is in the fifth paycheck, so an item of every paycheck has four occurrences in
#: paychecks that have ended.
_LAST_ENDED = 4

_NOT_ARCHIVED = (
    "Cannot archive this account -- it is used by active recurring transfers. Archive "
    "those recurring transfers first."
)
_NOT_DELETED = (
    "Cannot delete this account -- it is used by recurring transfers. Delete those "
    "recurring transfers first."
)
_HOLDS_BILLS = (
    "Cannot delete this account -- it has recurring transactions. Delete those recurring "
    "transactions first."
)
_ARCHIVED_INSTEAD = (
    "'Old' has transaction history and cannot be permanently deleted. It has been "
    "archived instead."
)


@pytest.fixture(name="day_before", autouse=True)
def _the_day_before_a_paycheck(seed_periods_today):
    """``n -> the last day before the paycheck after the n-th``, so an item left after n."""
    return lambda n: seed_periods_today[n].start_date - timedelta(days=1)


@pytest.fixture(name="old")
def _old_account(seed_user):
    """The account the item was moved off, which nothing else has ever used."""
    account = create_savings_account(seed_user, db.session, "Old", Decimal("0.00"))
    db.session.commit()
    return account


def _a_transfer_that_left(old, seed_user, until_day):
    """Every paycheck's $200.00, out of *old* through *until_day* and Checking since."""
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    transfer = make_transfer_template(db.session, seed_user, savings)
    transfer.ended_accounts.append(TransferEndedAccounts(
        until_day=until_day, from_account_id=old.id, to_account_id=savings.id,
    ))
    db.session.commit()
    return transfer


def _a_bill_that_left(old, seed_user, until_day):
    """Every paycheck's $1,200.00, on *old* through *until_day* and on Checking since."""
    bill = make_expense_template(db.session, seed_user)
    bill.ended_accounts.append(
        BillEndedAccount(until_day=until_day, account_id=old.id),
    )
    db.session.commit()
    return bill


class TestATransferWithOneStillToCome:
    """Its fifth, in the paycheck today is in, still comes out of the old account."""

    def test_the_archive_is_refused(self, auth_client, seed_user, old, day_before):
        """Archived, the account would go on being written payments."""
        _a_transfer_that_left(old, seed_user, day_before(_LAST_ENDED + 1))

        auth_client.post(f"/accounts/{old.id}/archive")

        assert _flashes(auth_client) == [_NOT_ARCHIVED]
        assert _reload(Account, old.id).is_active is True

    def test_the_archive_is_refused_of_one_that_left_twice(
        self, auth_client, seed_user, old, day_before,
    ):
        """Its first came out of the old account too, and that one has gone by."""
        transfer = _a_transfer_that_left(old, seed_user, day_before(_LAST_ENDED + 1))
        for last, source in ((1, old), (2, seed_user["account"])):
            transfer.ended_accounts.append(TransferEndedAccounts(
                until_day=day_before(last), from_account_id=source.id,
                to_account_id=transfer.newest_to_account_id,
            ))
        db.session.commit()

        auth_client.post(f"/accounts/{old.id}/archive")

        assert _flashes(auth_client) == [_NOT_ARCHIVED]

    def test_the_delete_is_refused(self, auth_client, seed_user, old, day_before):
        """As it is for one on the account today."""
        _a_transfer_that_left(old, seed_user, day_before(_LAST_ENDED + 1))

        auth_client.post(f"/accounts/{old.id}/hard-delete")

        assert _flashes(auth_client) == [_NOT_DELETED]
        assert _reload(Account, old.id).is_active is True

    def test_an_archived_one_does_not_hold_the_archive(
        self, auth_client, seed_user, old, day_before,
    ):
        """It writes nothing, wherever its occurrences are."""
        transfer = _a_transfer_that_left(old, seed_user, day_before(_LAST_ENDED + 1))
        transfer.archive(display_today())
        db.session.commit()

        auth_client.post(f"/accounts/{old.id}/archive")

        assert _reload(Account, old.id).is_active is False


class TestATransferThatHasLeft:
    """Its last four came out of the old account, in paychecks that have ended."""

    def test_the_account_is_archived(self, auth_client, seed_user, old, day_before):
        """An item moved off an account for good never holds up closing it."""
        _a_transfer_that_left(old, seed_user, day_before(_LAST_ENDED))

        auth_client.post(f"/accounts/{old.id}/archive")

        assert _flashes(auth_client) == ["Account 'Old' archived."]
        assert _reload(Account, old.id).is_active is False

    def test_a_delete_archives_it_instead(self, auth_client, seed_user, old, day_before):
        """It still says where those four came from."""
        transfer = _a_transfer_that_left(old, seed_user, day_before(_LAST_ENDED))

        auth_client.post(f"/accounts/{old.id}/hard-delete")

        assert _flashes(auth_client) == [_ARCHIVED_INSTEAD]
        assert _reload(Account, old.id).is_active is False
        ended, = _reload(TransferTemplate, transfer.id).ended_accounts
        assert ended.from_account_id == old.id

    @pytest.mark.parametrize("days_before", [1, 0])
    def test_one_that_left_before_the_first_payday(
        self, auth_client, seed_user, old, day_before, days_before,
    ):
        """Moved "from" the first payday, or the day before it: no paycheck has one there."""
        _a_transfer_that_left(old, seed_user, day_before(0) - timedelta(days=days_before))

        auth_client.post(f"/accounts/{old.id}/archive")

        assert _flashes(auth_client) == ["Account 'Old' archived."]
        assert _reload(Account, old.id).is_active is False


class TestABillThatLeft:
    """A bill on the old account through its fourth, or its fifth."""

    def test_a_delete_is_refused_with_one_still_to_come(
        self, auth_client, seed_user, old, day_before,
    ):
        """As it is for a bill on the account today."""
        _a_bill_that_left(old, seed_user, day_before(_LAST_ENDED + 1))

        auth_client.post(f"/accounts/{old.id}/hard-delete")

        assert _flashes(auth_client) == [_HOLDS_BILLS]
        assert _reload(Account, old.id).is_active is True

    def test_a_delete_archives_it_once_they_have_all_gone_by(
        self, auth_client, seed_user, old, day_before,
    ):
        """Four bills were due there, so the account has a history to keep."""
        _a_bill_that_left(old, seed_user, day_before(_LAST_ENDED))

        auth_client.post(f"/accounts/{old.id}/hard-delete")

        assert _flashes(auth_client) == [_ARCHIVED_INSTEAD]
        assert _reload(Account, old.id).is_active is False


def test_an_unused_account_is_still_deleted(auth_client, old):
    """CONTROL: with no item that left it, the account goes."""
    old_id = old.id

    auth_client.post(f"/accounts/{old_id}/hard-delete")

    assert _reload(Account, old_id) is None


def test_a_cards_own_payment_leaves_with_it_whatever_it_was_paid_from(
    app, auth_client, seed_user, old,
):
    """The payment's accounts are the card's plan, and go with the card.

    The account it used to be paid from keeps them as its history until then.
    """
    with app.app_context():
        card, payment = _add_card(auth_client, seed_user)
        card_id, payment_id = card.id, payment.id
        payment.ended_accounts.append(TransferEndedAccounts(
            until_day=date(2020, 1, 1), from_account_id=old.id, to_account_id=card_id,
        ))
        db.session.commit()
        _flashes(auth_client)

        auth_client.post(f"/accounts/{card_id}/hard-delete")

        assert _reload(Account, card_id) is None
        assert _reload(TransferTemplate, payment_id) is None
