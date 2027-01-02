"""What imports recorded with no press, as the statements page lists it.

Ruling **R-GH** asks for it: an import matches a line to the item it is where nothing is left
to ask (step#7760, ruling#7756), adds one to the paid bill it is exactly the rest of (step#8039,
ruling#8048), files one where a standing rule answers for it, and a card's cash back where no rule
does (step#1038, ruling#5675), so each of those acts is listed with an Undo.  **It is a READ and
not a message carried from the import**: what an import did is stored (``filed_at_import``, ruling
**R-GT**), so the list says the same thing tomorrow.

Everything answered, by an import or by a press, is in the Reconcile page's Done
(:mod:`._done`).

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
dataclasses out, no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.statement_match import StatementMatch
from app.services.money_moved import Share

from ._acts import acts_where, shares_named

#: How many acts the list shows, the newest.  The page says so, and names where the rest are.
RECEIPT_LIMIT: int = 20


@dataclass(frozen=True)
class FiledAct:
    """One act an import performed with no press.

    What an Undo would take back is not on it: that is asked when Undo is pressed
    (:func:`~._release.release_match`, step#7253).

    Attributes:
        match_id: The act, which its Undo names.
        posts_on: The day its bank line posted.
        amount: The signed amount the line states.
        description: What the bank called the line.
        labels: What each record it names is called now.
    """

    match_id: int
    posts_on: date
    amount: Decimal
    description: str
    labels: "tuple[str, ...]"


def import_filed_acts(
    owner_id: int, account_id: int, limit: int = RECEIPT_LIMIT,
) -> "list[FiledAct]":
    """Return the acts imports performed with no press on one account, newest first.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account whose acts to read.
        limit: How many to return.

    Returns:
        One :class:`FiledAct` per act, newest first.  Empty for an account no import has
        filed anything on.
    """
    acts = acts_where(
        owner_id, account_id, StatementMatch.filed_at_import.is_(True), limit=limit,
    )
    named = shares_named(acts)
    return [
        FiledAct(
            match_id=act.id, posts_on=act.line.posted_on, amount=act.line.amount,
            description=act.line.description,
            labels=tuple(_label(share) for share in named[act.id]),
        )
        for act in acts
    ]


def _label(share: Share) -> str:
    """Return what a record an act names is called now.

    Two arms, because the owner names a purchase and nobody names a payment: a payment is
    called what its bill, deposit or transfer is called now.

    Args:
        share: The record.

    Returns:
        Its label.
    """
    return share.name if share.is_purchase else share.plan.name
