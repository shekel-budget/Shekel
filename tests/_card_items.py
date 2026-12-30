"""A card's own items, as the tests of its cash back ask for them (step#1247).

A card's Cash back, Interest and Fees are one table told apart by a kind
(:mod:`app.services.card_item`).  Most tests want the Cash back item alone, so
the kind is said here once (:func:`held_cash_back_item`,
:func:`cash_back_item_for`), beside a redemption the owner made by hand
(:func:`redeemed_by_hand`).  A test of a revision older than that table steps
below it first (:func:`below_the_card_items`).
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal

from app.enums import CardItemKindEnum, MovementFigureSourceEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.card_cash_back import REDEEMED_BY_HAND, Redemption, place_redemption
from app.services.card_item import card_item_for, held_item
from app.services.entry_service import update_entry
from app.services.one_off import place_row_of
from app.services.stated_figure import StatedFigure
from app.services.one_time_answer import NOT_ASKED
from tests._events import bought, paid, purchases_of
from tests._review_pass import a_scope
from tests._test_helpers import (
    derived_span,
    load_migration_module,
    row_to_place,
    run_migration_callable,
)

#: What a card's Cash back item is called when it is made, stated here and not
#: read from the app: it is the name the owner sees.
CASH_BACK_ITEM_NAME = "Cash back"

#: The revision that made the Cash back item's table the card items', with a
#: kind on each row.
_CARD_ITEMS_MIGRATION = load_migration_module(
    "c4d8f1a6e925_a_card_owns_its_interest_and_its_fees.py",
)

#: The revision that lets a merchant's rule name one of those kinds, whose key
#: onto ``ref.card_item_kinds`` holds that table while it stands.
RULE_KIND_MIGRATION = load_migration_module(
    "f2a7c5e1d843_a_merchant_rule_can_name_a_cards_item.py",
)


def down_past_the_card_items(session) -> None:
    """Take the database from head to below ``c4d8f1a6e925``, newest revision first.

    Alembic's own order, by hand, for a case about an older revision.

    Args:
        session: The test ``db.session``.  Committed.
    """
    run_migration_callable(RULE_KIND_MIGRATION.downgrade, session)
    run_migration_callable(_CARD_ITEMS_MIGRATION.downgrade, session)


def up_past_the_card_items(session) -> None:
    """Bring the database from below ``c4d8f1a6e925`` back to head.

    Args:
        session: The test ``db.session``.  Committed.
    """
    run_migration_callable(_CARD_ITEMS_MIGRATION.upgrade, session)
    run_migration_callable(RULE_KIND_MIGRATION.upgrade, session)


def held_cash_back_item(card_id: int) -> "TransactionTemplate | None":
    """Return the Cash back item the card *card_id* holds, or ``None``."""
    return held_item(card_id, CardItemKindEnum.CASH_BACK)


def cash_back_item_for(card: Account) -> TransactionTemplate:
    """Return *card*'s Cash back item, made as its first redemption makes it.  FLUSHES."""
    return card_item_for(card, CardItemKindEnum.CASH_BACK)


def charged_under(
    seed_user: dict, periods, card, kind: CardItemKindEnum, *charges,
) -> Transaction:
    """Record *charges* under the *kind* item of *card*, as its list's Add does, committed.

    Args:
        seed_user: The seeded user bundle.
        periods: The owner's saved paychecks, by day.
        card: The card.
        kind: Which of its items.
        charges: Each ``(amount, the day it was made, the day the bank took it)``: an
            amount below zero is money given back, and ``None`` no word of the bank's
            day, as the list's Add gives none.

    Returns:
        The item's row for the paycheck holding the first charge's day, Paid.
    """
    first_on = charges[0][1]
    period = [one for one in periods if one.start_date <= first_on][-1]
    row = place_row_of(
        card_item_for(card, kind), derived_span(period), row_to_place(terms=NOT_ASKED),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.flush()
    for amount, made_on, bank_day in charges:
        bought(row, Decimal(amount), made_on, bank_day=bank_day)
    paid(row, on=first_on)
    db.session.commit()
    return row


def posting_days_cleared(row: Transaction) -> None:
    """Clear the Posted day of every charge under *row*, as its edit form does, committed.

    Args:
        row: One of a card's items' rows.
    """
    for charge in purchases_of(row):
        update_entry(charge.ref, row.user_id, settle_day=None)
    db.session.commit()


@contextmanager
def below_the_card_items(db_session) -> Iterator[None]:
    """Hold the database below ``c4d8f1a6e925`` for a while, and come back up.

    The suite's database is built at head, where a card's items carry a kind.
    What reads or writes ``budget.card_cash_back_items``, the table that
    revision renamed, runs inside this, and the app's own code outside it.  **It
    comes back up also when what ran inside raised**: a refusal leaves its
    transaction broken, which is rolled back first.

    The rename locks ``budget.accounts`` whole, which one session reading an
    account blocks.  A case in an app context of its own has two, its own and
    the one its fixtures read in, so every session's transaction is ended
    first (:func:`~tests._test_helpers.run_migration_callable` says why it can
    end only the one it is handed).

    Args:
        db_session: The test ``db.session``.  Committed, as is every other
            session open in the test.
    """
    for session in tuple(db_session.registry.registry.values()):
        session.commit()
    down_past_the_card_items(db_session)
    try:
        yield
    finally:
        db_session.rollback()
        up_past_the_card_items(db_session)


def run_below_the_card_items(callable_: Callable[[], None], db_session) -> None:
    """Run an older revision's *callable_* on the schema it knew.

    ``d98d419b349b`` writes and reads the table before its rename, and its
    cases then read what it did through the app's own code, which needs the
    table as head has it (:func:`below_the_card_items`).

    Args:
        callable_: The older revision's ``upgrade`` or ``downgrade``.
        db_session: The test ``db.session``.  Committed.
    """
    with below_the_card_items(db_session):
        run_migration_callable(callable_, db_session)


def redeemed_by_hand(seed_user, card, amount, *, on):
    """Record a redemption the owner made on *card*, as the Redeem door writes it; committed.

    The door's own refusals (a day the opening holds, a day to come) are not
    asked: a case about something else states what it needs of the card.

    Args:
        seed_user: The seeded user bundle.
        card: The card it is on.
        amount: What the card paid out, as a string.
        on: The day the owner made it.  One the bank has shown too is given its
            line afterwards, by :func:`tests._events.shown`.

    Returns:
        The redemption, as the app's reader says it.
    """
    placed = place_redemption(
        card, a_scope(seed_user, card).period_holding(on, "this redemption"),
        Redemption(
            on=on,
            paid_out=StatedFigure(
                amount=Decimal(amount), source=MovementFigureSourceEnum.TYPED,
            ),
            description=REDEEMED_BY_HAND,
            posted=None,
        ),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return placed.entry


__all__ = [
    "CASH_BACK_ITEM_NAME",
    "RULE_KIND_MIGRATION",
    "below_the_card_items",
    "cash_back_item_for",
    "charged_under",
    "down_past_the_card_items",
    "held_cash_back_item",
    "redeemed_by_hand",
    "run_below_the_card_items",
    "up_past_the_card_items",
]
