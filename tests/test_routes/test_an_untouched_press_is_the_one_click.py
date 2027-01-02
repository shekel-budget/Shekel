"""
Shekel Budget App -- a window's Paid or card button with nothing typed is the cell's one-click

step#5160.  A window's button posts every box the window draws, and the cell's one-click
posts none of them, so any box read as a choice when nobody touched it makes the two part.
Two alike things are built, one is pressed each way, and everything stored of the one is
compared with everything stored of the other: every column of the item and of each of its rows,
and all that is said of the money that moved for them.

**The failing controls**, measured at 3bf27b283 by the card's adversarial review:

* a transfer filed under an archived category lost it, the popup's list leaving it out;
* a bill re-priced on its own, whose item was then filed elsewhere, put the item and its
  other rows back where they were;
* a loan payment due before its loan began was refused as a move.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.one_time_transfer import OneTimeTransferToPlace, place_one_time_transfer
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._events import events_of
from tests._form_controls import press
from tests._test_helpers import (
    add_txn,
    clear_the_schedule,
    create_loan_account,
    derived_span,
    generate_row_of,
    LoanSpec,
    make_expense_template,
)
from tests.test_routes._repeats_on_page import form_as_posted


#: This paycheck in ``seed_periods_today``, and the next.
_NOW, _NEXT = 4, 5

#: The columns that say which record it is, or when it was written, never what it states.
_IDENTITY = frozenset({
    "id", "template_id", "transfer_template_id", "created_at", "updated_at",
})

#: Each button of a bill's window, with the cell's one-click that does the same.
_BILL_PRESSES = (("Paid from Checking", "mark-done"), ("Put on credit card", "mark-credit"))


def _stated(record, called):
    """Every column *record* stores but its identity, *called* read as the item's own name."""
    stated = {}
    for column in record.__table__.columns:
        if column.name not in _IDENTITY:
            value = db.session.query(column).filter(record.__table__.c.id == record.id).scalar()
            stated[column.name] = (
                value.replace(called, "<its name>") if isinstance(value, str) else value
            )
    return stated


def _moved(plan, called):
    """Every event on *plan*, less which records they are, *called* read as the item's own name."""
    return [
        replace(
            moved, record=replace(moved.record, ref=None),
            description=moved.description.replace(called, "<its name>"),
            shares=tuple(replace(share, plan=None) for share in moved.shares),
        )
        for moved in events_of(plan)
    ]


def _bills_records(row_id):
    """What is stored of a bill: its item, every row of the item, and what moved for each."""
    db.session.expire_all()
    item = db.session.get(Transaction, row_id).template
    rows = (
        db.session.query(Transaction).filter_by(template_id=item.id)
        .order_by(Transaction.due_date).all()
    )
    return [_stated(item, item.name)] + [
        (_stated(row, item.name), _moved(row, item.name)) for row in rows
    ]


def _transfers_records(xfer_id):
    """What is stored of a transfer: its item, its row, and what moved on each side."""
    db.session.expire_all()
    xfer = db.session.get(Transfer, xfer_id)
    moved = _moved(xfer, xfer.name)
    assert [len(one.sides) for one in moved] == [2]
    return [_stated(xfer.template, xfer.name), _stated(xfer, xfer.name), moved]


def _press_untouched(client, path, says):
    """Open the popup at *path* and press *says*, having typed nothing."""
    drawn = client.get(path)
    assert drawn.status_code == 200
    return press(drawn.get_data(as_text=True), says).send(client)


def _save(client, row, **typed):
    """Save *row*'s popup with *typed* in its boxes."""
    drawn = client.get(f"/transactions/{row.id}/full-edit").get_data(as_text=True)
    assert press(drawn, "Save", **typed).send(client).status_code == 200


def _one_time(owner, periods, name):
    """A ``$50.00`` one-time bill, bought three days ago."""
    return add_txn(
        db.session, owner, periods[_NOW], name, "50.00", category_key="Groceries",
        due_date=display_today() - timedelta(days=3),
    )


def _repeating(owner, periods, name):
    """This paycheck's row of a ``$50.00`` bill that repeats."""
    item = make_expense_template(
        db.session, owner, amount="50.00", name=name, category_key="Groceries",
    )
    return generate_row_of(item, periods[_NOW])


def _filed_elsewhere(client, owner, periods, name):
    """A row priced ``$60.00`` on its own, left under Groceries when its item went to Rent.

    By the popup's Save and then the repeating bill's own form, before its repeat ended:
    a regeneration leaves a row the owner re-priced as it was, and files the others.  On
    an item that does not repeat a new category reaches every row (step#6229), so a repeat
    is what leaves one behind.
    """
    item = make_expense_template(
        db.session, owner, amount="50.00", name=name, category_key="Groceries",
    )
    ours, other = (generate_row_of(item, periods[at]) for at in (_NOW, _NEXT))
    db.session.commit()
    _save(client, ours, estimated_amount="60.00")
    form = f"/templates/{item.id}"
    client.post(form, data=form_as_posted(
        client, f"{form}/edit", form, category_id=str(owner["categories"]["Rent"].id),
    ))
    clear_the_schedule(item)
    db.session.commit()
    assert (ours.category_id, ours.template.category_id, other.category_id) == (
        owner["categories"]["Groceries"].id,
        owner["categories"]["Rent"].id, owner["categories"]["Rent"].id,
    )
    return ours


@pytest.fixture(name="accounts")
def _accounts(seed_user):
    """A savings account, so there is another to pay from, and a card to put a bill on."""
    savings = add_savings(seed_user)
    add_card(seed_user)
    db.session.commit()
    return savings


@pytest.mark.usefixtures("accounts")
class TestOnABill:
    """The bill window's two buttons, against the tick and the C key."""

    def _assert_alike(self, client, pair, says, door):
        """Press *says* in the first's popup and *door* on the second: stored alike."""
        ours, twin = pair
        db.session.commit()
        ids = ours.id, twin.id

        assert client.post(f"/transactions/{twin.id}/{door}").status_code == 200
        answered = _press_untouched(client, f"/transactions/{ids[0]}/full-edit", says)

        assert answered.status_code == 200
        assert _bills_records(ids[0]) == _bills_records(ids[1])
        assert db.session.get(Transaction, ids[0]).status_id == ref_cache.status_id(
            StatusEnum.DONE,
        )

    @pytest.mark.parametrize("says, door", _BILL_PRESSES)
    def test_a_bill_bought_once(self, auth_client, seed_user, seed_periods_today, says, door):
        """A one-time bill."""
        pair = [_one_time(seed_user, seed_periods_today, name) for name in ("Water", "Sewer")]

        self._assert_alike(auth_client, pair, says, door)

    @pytest.mark.parametrize("says, door", _BILL_PRESSES)
    def test_a_bill_that_repeats(self, auth_client, seed_user, seed_periods_today, says, door):
        """One paycheck's row of it."""
        pair = [_repeating(seed_user, seed_periods_today, name) for name in ("Water", "Sewer")]

        self._assert_alike(auth_client, pair, says, door)

    @pytest.mark.parametrize("says, door", _BILL_PRESSES)
    def test_a_bill_whose_category_is_archived(
        self, auth_client, seed_user, seed_periods_today, says, door,
    ):
        """It keeps the category, which no new bill can pick."""
        pair = [_one_time(seed_user, seed_periods_today, name) for name in ("Water", "Sewer")]
        seed_user["categories"]["Groceries"].is_active = False

        self._assert_alike(auth_client, pair, says, door)

        assert pair[0].category_id == seed_user["categories"]["Groceries"].id

    @pytest.mark.parametrize("says, door", _BILL_PRESSES)
    def test_a_bill_whose_item_was_filed_elsewhere(
        self, auth_client, seed_user, seed_periods_today, says, door,
    ):
        """The item and its other rows stay under Rent, and this row under Groceries."""
        pair = [
            _filed_elsewhere(auth_client, seed_user, seed_periods_today, name)
            for name in ("Water", "Sewer")
        ]

        self._assert_alike(auth_client, pair, says, door)

        assert pair[0].template.category_id == seed_user["categories"]["Rent"].id


class TestAnUntouchedCategoryBesideATypedAmount:
    """An amount typed on a one-time row changes the amount, and files nothing anew."""

    def test_the_items_last_row_keeps_the_category_it_shows(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """``$70.00`` typed on the one row left: it is Groceries still, and its item Rent.

        The amount is the row's own, its item's last row or not (step#6532), so neither
        category moves with no word.  The row keeps the mark it took at ``$60.00``, while
        its item repeated.
        """
        groceries, rent = (
            seed_user["categories"][name].id for name in ("Groceries", "Rent")
        )
        ours = _filed_elsewhere(auth_client, seed_user, seed_periods_today, "Water")
        others = db.session.query(Transaction.id).filter(
            Transaction.template_id == ours.template_id, Transaction.id != ours.id,
        ).all()
        assert others
        for other_id, in others:
            assert auth_client.delete(f"/transactions/{other_id}").status_code == 200

        _save(auth_client, ours, estimated_amount="70.00")

        db.session.expire_all()
        assert (ours.estimated_amount, ours.is_override) == (Decimal("70.00"), True)
        assert (ours.category_id, ours.template.category_id) == (groceries, rent)


class TestOnATransfer:
    """The transfer window's "Mark paid", against the cell's tick."""

    def _assert_alike(self, client, pair):
        """Press Paid in the first's popup and the tick on the second: stored alike."""
        ours, twin = pair
        db.session.commit()
        ids = ours.id, twin.id
        side = ours.from_account_id

        assert client.post(f"/transfers/instance/{twin.id}/mark-done").status_code == 200
        answered = _press_untouched(
            client, f"/transfers/{ids[0]}/full-edit?leg_account_id={side}", "Mark paid",
        )

        assert answered.status_code == 200
        assert _transfers_records(ids[0]) == _transfers_records(ids[1])
        assert db.session.get(Transfer, ids[0]).status_id == ref_cache.status_id(
            StatusEnum.DONE,
        )

    def _pair(self, owner, to_account, period, *, due_date=None):
        """Two one-time ``$50.00`` transfers from checking, alike but for their names."""
        return [
            place_one_time_transfer(
                OneTimeTransferToPlace(
                    user_id=owner["user"].id, from_account_id=owner["account"].id,
                    to_account_id=to_account.id, name=name, amount=Decimal("50.00"),
                    category_id=owner["categories"]["Groceries"].id,
                ),
                derived_span(period), scenario_id=owner["scenario"].id, due_date=due_date,
            )
            for name in ("Trip", "Gift")
        ]

    def test_a_transfer(self, auth_client, seed_user, seed_periods_today, accounts):
        """``$50.00`` to savings."""
        self._assert_alike(
            auth_client, self._pair(seed_user, accounts, seed_periods_today[_NOW]),
        )

    def test_a_transfer_whose_category_is_archived(
        self, auth_client, seed_user, seed_periods_today, accounts,
    ):
        """It keeps the category, which the popup's list left out."""
        filed = seed_user["categories"]["Groceries"]
        pair = self._pair(seed_user, accounts, seed_periods_today[_NOW])
        filed.is_active = False

        self._assert_alike(auth_client, pair)

        assert pair[0].category_id == filed.id

    def test_a_loan_payment_due_before_its_loan_began(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """An old row, which no door makes today: paying it moves nothing, so it is paid.

        Made legally, then dated before the loan underneath the refusal that guards a move.
        """
        began = display_today() - timedelta(days=30)
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                principal=Decimal("10000.00"), rate=Decimal("0.05000"), term=24,
                origination_date=began,
            ),
        )
        pair = self._pair(
            seed_user, loan, seed_periods_today[_NOW], due_date=display_today(),
        )
        for xfer in pair:
            xfer.stated_due_date = began - timedelta(days=5)

        self._assert_alike(auth_client, pair)
