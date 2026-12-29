"""
Shekel Budget App -- migration ``e4a9c1f7b360``: a ticked purchase's day is known by its balance

step#6891.  A tick on a card's list called the day it recorded ``entered``, the word for a
posting day the owner types.  The revision says ``asserted`` of each such purchase and of
nothing else.  Its downgrade puts the old word back, once it has taken the link off a
purchase whose day was typed: the older code would read that day as the tick's.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.services import entry_service, money_writer
from app.services.cash_ledger import governing_anchor
from tests._card_charges import groceries_envelope, pharmacy_put_on_the_card
from tests._card_terms import a_visa
from tests._events import bought, event_of
from tests._reconcile_ticks import panel_of, tick_and_save
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    load_migration_module,
    run_migration_callable,
)
from tests._typed_balances import true_up_card

_MIGRATION = load_migration_module(
    "e4a9c1f7b360_a_ticked_purchases_day_is_known_by_its_balance.py",
)

_JAN_14, _JAN_15, _JAN_16, _JAN_17, _JAN_18, _JAN_20 = (
    date(2026, 1, day) for day in (14, 15, 16, 17, 18, 20)
)


def _says(ref):
    """The day the record *ref* stores, how it is known, and whether it names a balance."""
    return tuple(db.session.execute(text(
        "SELECT e.settled_on, b.name, e.reconciled_by_id IS NOT NULL "
        "FROM budget.transaction_entries AS e "
        "JOIN ref.settled_day_bases AS b ON b.id = e.settled_day_basis_id WHERE e.id = :ref"
    ), {"ref": ref}).one())


def _type(seed_user, purchase, day):
    """Type *day* as *purchase*'s posting day."""
    entry_service.update_entry(
        purchase.ref, seed_user["user"].id, settle_day=an_entered_day(day),
    )
    db.session.commit()


def _as_the_older_code_left_it(ref):
    """Store *ref*'s day as a tick of the older code did: ``entered``."""
    db.session.execute(text(
        "UPDATE budget.transaction_entries SET settled_day_basis_id = "
        "(SELECT id FROM ref.settled_day_bases WHERE name = 'entered') WHERE id = :ref"
    ), {"ref": ref})
    db.session.commit()


def test_the_upgrade_takes_each_ticked_purchase_and_nothing_else(seed_user, seed_periods):
    """One purchase ticked on the card moves; a bill, a Credit row and a typed day stay."""
    card = a_visa(seed_user)
    envelope = groceries_envelope(seed_user, seed_periods[1], "500.00")
    ticked = bought(envelope, Decimal("55.00"), _JAN_17, account=card)
    dated = bought(envelope, Decimal("40.00"), _JAN_16, account=card)
    _type(seed_user, dated, _JAN_16)
    credit = pharmacy_put_on_the_card(seed_user, seed_periods, _JAN_15)
    bill = add_txn(
        db.session, seed_user, seed_periods[1], "Parking", Decimal("10.00"),
        due_date=_JAN_14, account=card,
    )
    db.session.commit()
    true_up_card(card, "305.00", _JAN_20)
    assert tick_and_save(
        panel_of(seed_user, card), purchases={ticked.ref, credit.ref}, rows={bill.id},
    ) == 3
    paid = event_of(bill).ref
    _as_the_older_code_left_it(ticked.ref)

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _says(ticked.ref) == (_JAN_17, "asserted", True)
    assert _says(dated.ref) == (_JAN_16, "entered", False)
    assert _says(credit.ref) == (_JAN_15, "entered", True)
    assert _says(paid) == (_JAN_14, "entered", True)


def test_the_downgrade_keeps_a_tick_and_ends_one_whose_day_was_typed(
    seed_user, seed_periods,
):
    """Down, each says ``entered``, and the one Posted Jan 18 names no balance.  Up, so still."""
    card = a_visa(seed_user)
    envelope = groceries_envelope(seed_user, seed_periods[1], "500.00")
    ticked = bought(envelope, Decimal("55.00"), _JAN_17, account=card)
    dated = bought(envelope, Decimal("40.00"), _JAN_16, account=card)
    true_up_card(card, "305.00", _JAN_20)
    assert tick_and_save(panel_of(seed_user, card), purchases={ticked.ref, dated.ref}) == 2
    _type(seed_user, dated, _JAN_18)
    # Said again, so the case holds whichever days end a tick.
    money_writer.in_balance({dated.ref}, governing_anchor(card.id).anchor_id)
    db.session.commit()
    assert _says(dated.ref) == (_JAN_18, "entered", True)

    run_migration_callable(_MIGRATION.downgrade, db.session)

    assert _says(ticked.ref) == (_JAN_17, "entered", True)
    assert _says(dated.ref) == (_JAN_18, "entered", False)

    run_migration_callable(_MIGRATION.upgrade, db.session)

    assert _says(ticked.ref) == (_JAN_17, "asserted", True)
    assert _says(dated.ref) == (_JAN_18, "entered", False)
