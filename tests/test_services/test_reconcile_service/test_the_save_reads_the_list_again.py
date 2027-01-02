"""A save records the ticks still on the list as it stands when the save runs, and no other.

A Decision on step#6233: the list and its save ask one rule, for a bank account and for
a card alike, and neither offers a what-if budget's money.

The page a person ticks can be old by the time it is saved: another tab saved first, or
the purchase was moved to a later day.  Each case draws the list, changes what it was
drawn from, and saves the page as it was drawn.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.services import entry_service, reconcile_service
from app.services.money_moved import purchases_of
from tests._empty import EMPTY_LIST
from tests._events import BankDay, HowKnown, bought, event, transferred
from tests._reconcile_ticks import OBSERVED_ON, panel_typed_for
from tests._test_helpers import create_account_of_type, create_transfer, one_off_row_of

from ._helpers import _AFTER_THE_STATEMENT, _BEFORE_THE_STATEMENT, _offered_purchase_ids

_LATER = date(2026, 1, 13)


@pytest.fixture(name="spent_on", params=["checking", "card"])
def _spent_on(request, seed_user, seed_periods):
    """Return the account a purchase is made on: checking, or a card owing $500.00."""
    if request.param == "checking":
        return seed_user["account"]
    return create_account_of_type(
        seed_user, db.session, "Credit Card", "Rewards Card",
        anchor_balance=Decimal("-500.00"), observed_on=seed_periods[0].start_date,
    )


def _groceries(seed_user, period, scenario=None):
    """Return a $400.00 grocery envelope on checking, in the real budget unless told."""
    return one_off_row_of(
        period, name="Groceries", amount="400.00", user_id=seed_user["user"].id,
        account_id=seed_user["account"].id,
        scenario_id=(scenario or seed_user["scenario"]).id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        is_envelope=True,
    )


def test_a_second_tick_of_the_same_purchase_records_nothing(
    seed_user, seed_periods, spent_on,
):
    """Two tabs hold one list.  The first save records it; the second changes nothing.

    By then a balance has been typed for Jan 13, which is what the second tab's save
    records against: written over, the purchase would say Jan 13's balance showed it.
    """
    purchase = bought(
        _groceries(seed_user, seed_periods[0]), Decimal("40.00"),
        _BEFORE_THE_STATEMENT, account=spent_on,
    )
    db.session.commit()
    first = panel_typed_for(seed_user, account_id=spent_on.id)
    assert _offered_purchase_ids(first) == [purchase.ref]

    assert reconcile_service.record_settled_days(first, {purchase.ref}) == 1
    db.session.commit()
    on_a_card = first.card_books_open_on is not None
    recorded = event(purchase.ref).side
    assert (recorded.bank_day, recorded.in_balance_id) == (
        BankDay(_BEFORE_THE_STATEMENT if on_a_card else OBSERVED_ON, HowKnown.BALANCE),
        first.anchor.anchor_id,
    )

    second = panel_typed_for(seed_user, account_id=spent_on.id, observed_on=_LATER)
    assert _offered_purchase_ids(second) == EMPTY_LIST
    assert reconcile_service.record_settled_days(second, {purchase.ref}) == 0
    db.session.commit()
    assert event(purchase.ref).side == recorded


def test_the_rest_of_the_same_save_reads_what_was_just_recorded(
    seed_user, seed_periods, spent_on,
):
    """One save records a purchase, then may close its envelope, already loaded by then.

    Read as it was before, the envelope's own purchase would still be waiting.
    """
    groceries = _groceries(seed_user, seed_periods[0])
    bought(groceries, Decimal("40.00"), _BEFORE_THE_STATEMENT, account=spent_on)
    db.session.commit()
    statement = panel_typed_for(seed_user, account_id=spent_on.id)
    [waiting] = purchases_of(groceries)
    assert waiting.side.balance_id is None

    reconcile_service.record_settled_days(statement, {waiting.side.id})

    [recorded] = purchases_of(groceries)
    assert recorded.side.balance_id == statement.anchor.anchor_id
    assert recorded.side.bank_day is not None


def test_a_purchase_moved_past_the_statement_is_left_alone(
    seed_user, seed_periods, spent_on,
):
    """Listed as made Jan 5, moved to Jan 12, then ticked for Jan 10's balance.

    Jan 10's balance cannot hold it any more, and a tick recorded on it would say the
    bank took it before it was made.  The one ticked beside it is still recorded.
    """
    groceries = _groceries(seed_user, seed_periods[0])
    moved, stayed = (
        bought(groceries, Decimal(amount), _BEFORE_THE_STATEMENT, account=spent_on)
        for amount in ("40.00", "25.00")
    )
    db.session.commit()
    statement = panel_typed_for(seed_user, account_id=spent_on.id)
    listed = set(_offered_purchase_ids(statement))
    assert listed == {moved.ref, stayed.ref}

    entry_service.update_entry(
        moved.ref, seed_user["user"].id, purchased_on=_AFTER_THE_STATEMENT,
    )
    db.session.commit()

    assert reconcile_service.record_settled_days(statement, listed) == 1
    db.session.commit()
    left, ticked = event(moved.ref).side, event(stayed.ref).side
    assert (left.bank_day, left.in_balance_id) == (None, None)
    assert ticked.in_balance_id == statement.anchor.anchor_id


@pytest.mark.parametrize("budget, offered", [("real", True), ("what-if", False)])
def test_only_the_real_budgets_purchase_is_listed_and_recorded(
    seed_user, seed_periods, spent_on, budget, offered,
):
    """A purchase recorded in a what-if budget moved in no bank, so no statement shows it.

    Nothing in the app makes a second budget yet, so this stages one by hand.
    """
    what_if = Scenario(user_id=seed_user["user"].id, name="What if", is_baseline=False)
    db.session.add(what_if)
    db.session.flush()
    purchase = bought(
        _groceries(
            seed_user, seed_periods[0],
            seed_user["scenario"] if budget == "real" else what_if,
        ),
        Decimal("40.00"), _BEFORE_THE_STATEMENT, account=spent_on,
    )
    db.session.commit()
    statement = panel_typed_for(seed_user, account_id=spent_on.id)

    assert _offered_purchase_ids(statement) == ([purchase.ref] if offered else [])
    assert reconcile_service.record_settled_days(statement, {purchase.ref}) == int(offered)
    db.session.commit()
    assert (event(purchase.ref).side.in_balance_id is not None) is offered


@pytest.mark.parametrize("budget, held", [
    ("real", [Decimal("60.00")]), ("what-if", []),
])
def test_only_the_real_budgets_payment_reads_as_already_marked_paid(
    seed_user, seed_periods, budget, held,
):
    """A $60.00 payment into the card marked paid Jan 5, before Jan 10's balance."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Rewards Card",
        anchor_balance=Decimal("-500.00"), observed_on=seed_periods[0].start_date,
    )
    what_if = Scenario(user_id=seed_user["user"].id, name="What if", is_baseline=False)
    db.session.add(what_if)
    db.session.flush()
    transferred(
        create_transfer(
            seed_user, seed_user["account"], card, seed_periods[0],
            amount=Decimal("60.00"), due_date=_BEFORE_THE_STATEMENT,
            scenario=seed_user["scenario"] if budget == "real" else what_if,
        ),
        on=_BEFORE_THE_STATEMENT,
    )
    db.session.commit()

    shown = reconcile_service.marked_payments(panel_typed_for(seed_user, account_id=card.id))

    assert [payment.amount for payment in shown.held] == held
    assert shown.left_out == Decimal("0.00")
