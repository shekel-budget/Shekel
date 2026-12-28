"""What the ended accounts of an item refuse, and what they go with.

step#5218's task#7041 and task#7044.  Each row is the account, or the two, an item was on up to
one day (:mod:`app.models.ended_accounts`).
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.ended_accounts import BillEndedAccount, TransferEndedAccounts
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import (
    bare_expense_template,
    constraint_name_from,
    create_savings_account,
    make_every_period_rule,
)

_FEB_9 = date(2026, 2, 9)
_FEB_28 = date(2026, 2, 28)


@pytest.fixture(name="savings")
def _savings_account(seed_user):
    """The account the items were on, or are."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    db.session.flush()
    return account


@pytest.fixture(name="bill")
def _bill(request, seed_user):
    """A bill of every paycheck, on Checking."""
    request.getfixturevalue("seed_periods")
    bill = bare_expense_template(db.session, seed_user)
    make_every_period_rule(bill)
    db.session.commit()
    return bill


@pytest.fixture(name="transfer")
def _transfer(request, seed_user):
    """A transfer of every paycheck, from Checking to Savings."""
    request.getfixturevalue("seed_periods")
    savings = request.getfixturevalue("savings")
    transfer = TransferTemplate(
        user_id=seed_user["user"].id, name="Put by",
        newest_from_account_id=seed_user["account"].id, newest_to_account_id=savings.id,
    )
    db.session.add(transfer)
    db.session.flush()
    make_every_period_rule(transfer)
    db.session.commit()
    return transfer


def _refused(row):
    """Add *row*, and return the name of the constraint that refuses it."""
    db.session.add(row)
    with pytest.raises(IntegrityError) as caught:
        db.session.flush()
    name = constraint_name_from(caught.value)
    db.session.rollback()
    return name


def _kept(table):
    """How many rows *table* holds."""
    return db.session.execute(text(f"SELECT count(*) FROM budget.{table}")).scalar_one()


def test_a_bill_and_a_transfer_each_keep_theirs(bill, transfer, savings, seed_user):
    """Read off the item, the earliest first, whichever was written first."""
    checking = seed_user["account"].id
    bill.ended_accounts.extend([
        BillEndedAccount(until_day=_FEB_28, account_id=checking),
        BillEndedAccount(until_day=_FEB_9, account_id=savings.id),
    ])
    transfer.ended_accounts.append(TransferEndedAccounts(
        until_day=_FEB_9, from_account_id=savings.id, to_account_id=checking,
    ))
    db.session.commit()
    db.session.expire_all()

    assert [
        (ended.transaction_template_id, ended.until_day, ended.account_id)
        for ended in bill.ended_accounts
    ] == [(bill.id, _FEB_9, savings.id), (bill.id, _FEB_28, checking)]
    ended, = transfer.ended_accounts
    assert (
        ended.transfer_template_id, ended.until_day, ended.from_account_id,
        ended.to_account_id,
    ) == (transfer.id, _FEB_9, savings.id, checking)


def test_a_transfer_cannot_hold_a_bills_account(transfer, savings):
    """A bill's old account names a bill, and no bill has the transfer's number."""
    assert db.session.execute(text(
        "SELECT count(*) FROM budget.transaction_templates WHERE id = :item"
    ), {"item": transfer.id}).scalar_one() == 0

    assert _refused(BillEndedAccount(
        transaction_template_id=transfer.id, until_day=_FEB_9, account_id=savings.id,
    )) == "fk_bill_ended_accounts_transaction_template_id"


def test_an_item_that_does_not_repeat_keeps_one(seed_user, savings):
    """Its one bill is due on a day, which is all an earlier account is asked by."""
    one_off = bare_expense_template(db.session, seed_user)
    one_off.ended_accounts.append(
        BillEndedAccount(until_day=_FEB_9, account_id=savings.id),
    )
    db.session.commit()

    assert _kept("bill_ended_accounts") == 1


def test_two_sets_cannot_end_on_one_day(bill, transfer, savings, seed_user):
    """The day after a set is the next one's, so each day has one account."""
    checking = seed_user["account"].id
    item, moved, saved = bill.id, transfer.id, savings.id
    db.session.add(BillEndedAccount(
        transaction_template_id=item, until_day=_FEB_9, account_id=saved,
    ))
    db.session.add(TransferEndedAccounts(
        transfer_template_id=moved, until_day=_FEB_9, from_account_id=saved,
        to_account_id=checking,
    ))
    db.session.commit()

    assert _refused(BillEndedAccount(
        transaction_template_id=item, until_day=_FEB_9, account_id=checking,
    )) == "uq_bill_ended_accounts_transaction_template_id_until_day"
    assert _refused(TransferEndedAccounts(
        transfer_template_id=moved, until_day=_FEB_9, from_account_id=checking,
        to_account_id=saved,
    )) == "uq_transfer_ended_accounts_transfer_template_id_until_day"


def test_a_transfer_was_never_between_one_account_and_itself(transfer, savings):
    """As the item's own two are held apart."""
    assert _refused(TransferEndedAccounts(
        transfer_template_id=transfer.id, until_day=_FEB_9, from_account_id=savings.id,
        to_account_id=savings.id,
    )) == "ck_transfer_ended_accounts_different_accounts"


def test_they_outlast_the_repeat_and_go_with_the_item(bill, transfer, savings, seed_user):
    """The repeat cleared, the item was still on them; deleted, nothing was."""
    bill.ended_accounts.append(
        BillEndedAccount(until_day=_FEB_9, account_id=savings.id),
    )
    transfer.ended_accounts.append(TransferEndedAccounts(
        until_day=_FEB_9, from_account_id=savings.id, to_account_id=seed_user["account"].id,
    ))
    bill.recurrence_rule = None
    transfer.recurrence_rule = None
    db.session.commit()
    assert (_kept("bill_ended_accounts"), _kept("transfer_ended_accounts")) == (1, 1)

    db.session.delete(bill)
    db.session.delete(transfer)
    db.session.commit()

    assert (_kept("bill_ended_accounts"), _kept("transfer_ended_accounts")) == (0, 0)


@pytest.mark.parametrize("side", ["account_id", "from_account_id", "to_account_id"])
def test_an_account_one_names_cannot_be_deleted(side, bill, transfer, seed_user):
    """Its earlier bills are on it still, though the item has moved away."""
    old = create_savings_account(seed_user, db.session, "Old account", Decimal("0.00"))
    db.session.flush()
    if side == "account_id":
        bill.ended_accounts.append(
            BillEndedAccount(until_day=_FEB_9, account_id=old.id),
        )
    else:
        other = seed_user["account"].id
        transfer.ended_accounts.append(TransferEndedAccounts(
            until_day=_FEB_9,
            from_account_id=old.id if side == "from_account_id" else other,
            to_account_id=old.id if side == "to_account_id" else other,
        ))
    db.session.commit()
    old_id = old.id

    with pytest.raises(IntegrityError) as caught:
        db.session.execute(
            text("DELETE FROM budget.accounts WHERE id = :old"), {"old": old_id},
        )

    table = "bill_ended_accounts" if side == "account_id" else "transfer_ended_accounts"
    assert constraint_name_from(caught.value) == f"fk_{table}_{side}"
    db.session.rollback()
