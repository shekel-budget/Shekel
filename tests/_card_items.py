"""A card's own items, as the tests of its cash back ask for them (step#1247).

A card's Cash back, Interest and Fees are one table told apart by a kind
(:mod:`app.services.card_item`).  Most tests want the Cash back item alone, so
the kind is said here once (:func:`held_cash_back_item`,
:func:`cash_back_item_for`).  A test of a revision older than that table steps
below it first (:func:`below_the_card_items`).
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app.enums import CardItemKindEnum
from app.models.account import Account
from app.models.transaction_template import TransactionTemplate
from app.services.card_item import card_item_for, held_item
from tests._test_helpers import load_migration_module, run_migration_callable

#: What a card's Cash back item is called when it is made, stated here and not
#: read from the app: it is the name the owner sees.
CASH_BACK_ITEM_NAME = "Cash back"

#: The revision that made the Cash back item's table the card items', with a
#: kind on each row.
CARD_ITEMS_MIGRATION = load_migration_module(
    "c4d8f1a6e925_a_card_owns_its_interest_and_its_fees.py",
)


def held_cash_back_item(card_id: int) -> "TransactionTemplate | None":
    """Return the Cash back item the card *card_id* holds, or ``None``."""
    return held_item(card_id, CardItemKindEnum.CASH_BACK)


def cash_back_item_for(card: Account) -> TransactionTemplate:
    """Return *card*'s Cash back item, made as its first redemption makes it.  FLUSHES."""
    return card_item_for(card, CardItemKindEnum.CASH_BACK)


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
    run_migration_callable(CARD_ITEMS_MIGRATION.downgrade, db_session)
    try:
        yield
    finally:
        db_session.rollback()
        run_migration_callable(CARD_ITEMS_MIGRATION.upgrade, db_session)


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


__all__ = [
    "CARD_ITEMS_MIGRATION",
    "CASH_BACK_ITEM_NAME",
    "below_the_card_items",
    "cash_back_item_for",
    "held_cash_back_item",
    "run_below_the_card_items",
]
