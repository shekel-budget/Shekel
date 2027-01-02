"""Where an ADD goes by the time it is recorded, which may not be where the page said.

step#7759.  An answer is saved as it is pressed, so the card it was pressed on can have been
drawn before the answer above it.  Two lines from one store are each answered *a new envelope
called Lowe's*, and the first press makes it.  Recorded as submitted, the second would make
another beside it.

**So the ADD door asks what its destination has become** (:func:`aimed`), and records there: in
the line's own paycheck, where it holds that envelope by now, or put in it, where he has one
like it and the paycheck has none (:func:`envelopes_to_place`).  One name, category and account
is one envelope in every paycheck, whoever made it and whichever button asks for it (a recorded
Decision).  Where two answers land in one press, the press remembers what it made
(:class:`~._container.MintedEnvelopes`); between two presses the books are the only memory there
is, and this reads them.

**The page asks the same** (:meth:`~._reads.ReviewSet.aimed`): for the purchases a line filed
there could already be, for a refused card drawn again, whose control opens on what its
destination is now, and for what *Another envelope* lists.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain data out, no
Flask import, no query.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app.exceptions import ValidationError

from ._creations import envelope_like

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._accounts import PassAccounts
    from ._bars import MerchantAnswers
    from ._creations import NewEnvelope, PurchaseCreation, PurchaseDestination
    from ._leftovers import CreatableLine


def envelopes_to_place(
    item: "CreatableLine", answers: "MerchantAnswers",
) -> "dict[tuple[str, int | None, int], int]":
    """Return the envelopes he has made before that could be put in one line's paycheck.

    Args:
        item: The line, with the envelopes its paycheck holds.
        answers: What he has said of his stores, for the envelopes a line may have placed
            (:attr:`~._rules.RuleView.placeable`).

    Returns:
        ``{(name, category, account): template}``.  Of several alike, the one his store's rule
        names, else the newest.  None the paycheck holds already, or holds one like, and none on
        an account whose books open after the line posted.  Empty for a line of no paycheck.
    """
    ruled = None if item.placement is None else item.placement.definition_id
    return {
        like: template_id
        for like, template_id in answers.view.placeable_in(
            item.period, item.destinations, ruled,
        ).items()
        if not answers.accounts.envelope_refusal(like[2], item.line.posted_on)
    }


def aimed(
    creation: "PurchaseCreation", item: "CreatableLine", answers: "MerchantAnswers",
) -> "PurchaseCreation":
    """Return an ADD naming what its destination has become.

    Args:
        creation: The ADD, as submitted.
        item: The same line as this pass offers it, with the envelopes its paycheck holds.
        answers: What he has said of his stores, and the envelopes he has.

    Returns:
        The same ADD with one of these for a destination:

        * the envelope this paycheck now holds that it asks to have made or put there;
        * for a new envelope the paycheck has none like, the one he already has like it
          (:func:`envelopes_to_place`), put in this paycheck;
        * otherwise what was submitted.  Where that is no longer on offer the door refuses it,
          and a card's control has no such option and opens on none.
    """
    wanted, accounts = creation.new_envelope, answers.accounts
    here = (
        _already_made(wanted, item, accounts) if wanted is not None
        else [row for row in item.destinations if row.template_id == creation.template_id]
    )
    if len(here) == 1:
        return replace(
            creation, new_envelope=None, template_id=None,
            transaction_id=here[0].transaction_id,
        )
    if wanted is None:
        return creation
    his = envelopes_to_place(item, answers).get(envelope_like(wanted, accounts))
    return creation if his is None else replace(creation, new_envelope=None, template_id=his)


def reject_two_of_one_name(
    creation: "PurchaseCreation", item: "CreatableLine", accounts: "PassAccounts",
) -> None:
    """Refuse a new envelope of a name this paycheck already has two of.

    With one, the purchase goes in it.  With two, nothing says which, and a third would be
    no answer either.

    Args:
        creation: The ADD, as submitted.
        item: The same line as this pass offers it.
        accounts: The pass's accounts, for where a new envelope goes.

    Raises:
        ValidationError: Naming the envelope, and how many there are.
    """
    if creation.new_envelope is None:
        return
    made = _already_made(creation.new_envelope, item, accounts)
    if len(made) > 1:
        raise two_of_one_name(len(made), creation.new_envelope.name)


def two_of_one_name(count: int, name: str) -> ValidationError:
    """Return the refusal of a purchase that *count* envelopes of one paycheck could hold.

    Args:
        count: How many of *name* it has that take a purchase.
        name: What they are called.
    """
    return ValidationError(
        f"This paycheck already has {count} envelopes called {name}.  Pick the one this "
        "goes in.  Nothing was changed."
    )


def _already_made(
    wanted: "NewEnvelope", item: "CreatableLine", accounts: "PassAccounts",
) -> "list[PurchaseDestination]":
    """Return the envelopes a line's paycheck already has that are the new one asked for.

    Args:
        wanted: The new envelope.
        item: The line as this pass offers it.
        accounts: The pass's accounts, for where a new envelope goes.

    Returns:
        Each open to a purchase that
        :meth:`~._creations.PurchaseDestination.is_the_envelope` answers for.
    """
    return [row for row in item.destinations if row.is_the_envelope(wanted, accounts)]
