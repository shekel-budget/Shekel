"""An ADD as the page would send it, and the two ADD doors run on one.

Card step#4856.  A page states the day it showed for a line and the rows its
owner said the line is not, and the doors refuse an ADD that states neither, so
a case whose subject is something else sends what a page drawn now would.
"""

from dataclasses import replace
from decimal import Decimal

from app.enums import MovementFigureSourceEnum
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.services import statement_match
from app.services.card_cash_back import (
    REDEEMED_BY_HAND,
    Redemption,
    place_redemption,
)
from app.services.statement_match import (
    AddPass,
    MintedEnvelopes,
    as_reviewed,
    review_set,
)
from app.services.stated_figure import StatedFigure

from ._filing_and_the_pass import a_scope, as_shown


def answered(scope, *adds):
    """Return *adds* as a page drawn from *scope* sends them, every box ticked.

    The day is the bank's day now, and every row the page would list is
    answered for.  A line the page draws no card for (another account's, one
    already matched) states its day all the same, because a case about such a
    line is about the refusal that names it.

    Args:
        scope: The pass the page was drawn from.
        *adds: :class:`PurchaseCreation` and :class:`IncomeCreation` values
            naming a line and where it goes.

    Returns:
        Them, in the same order.
    """
    review = review_set(scope)

    def sent(add):
        """*add* as its page would send it: the line drawn, and the rows it is told apart from."""
        line = db.session.get(BankStatementLine, add.line_id)
        held = review.held_if_added(add)
        return replace(
            add,
            reviewed_line=None if line is None else as_shown(line),
            separate_from=frozenset(
                () if held is None else (as_reviewed(row) for row in held.rows)
            ),
        )

    return tuple(sent(add) for add in adds)


def add_purchase(seed_user, creation, *, account=None, minted=None, scope=None):
    """Run the purchase door on *creation*, answered for as its page would.

    Args:
        seed_user: The seeded user bundle.
        creation: The line, and where it goes.
        account: The account whose statement it is; the checking one if
            ``None``.
        minted: What this press has already created, or ``None`` for a press
            holding this one line.
        scope: The pass, or ``None`` to derive one that sees the rows staged so
            far.

    Returns:
        The :class:`~app.services.statement_match.CreatedPurchase`.
    """
    scope = a_scope(seed_user, account) if scope is None else scope
    (sent,) = answered(scope, creation)
    return statement_match.create_purchase_from_line(
        sent, AddPass.after_the_matches(scope, filed_at_import=False),
        MintedEnvelopes.none_yet() if minted is None else minted,
    )


def add_income(seed_user, creation, *, account=None):
    """Run the income door on *creation*, answered for as its page would.

    Args:
        seed_user: The seeded user bundle.
        creation: The line.
        account: The account whose statement it is; the checking one if
            ``None``.

    Returns:
        The :class:`~app.services.statement_match.RecordedIncome`.
    """
    scope = a_scope(seed_user, account)
    (sent,) = answered(scope, creation)
    return statement_match.record_income_from_line(
        sent, AddPass.after_the_matches(scope, filed_at_import=False),
    )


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
