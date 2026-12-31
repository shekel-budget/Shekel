"""Where an ADD goes by the time it is recorded, which may not be where the page said.

step#7759.  An answer is saved as it is pressed, so the card it was pressed on can have been
drawn before the answer above it.  Two lines from one store are each answered *a new envelope
called Lowe's*, and the first press makes it.  Recorded as submitted, the second would make
another beside it, in the same paycheck.

**So the ADD door asks what its destination has become** (:func:`aimed`), and records there.
Where two answers land in one press, the press remembers what it made
(:class:`~._container.MintedEnvelopes`); between two presses the books are the only memory there
is, and this reads them.

**The page asks the same** (:meth:`~._reads.ReviewSet.aimed`): for the purchases a line filed
there could already be, and for a refused card drawn again, whose control opens on what its
destination is now.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain data out, no
Flask import, no query.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app.exceptions import ValidationError

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._accounts import PassAccounts
    from ._creations import NewEnvelope, PurchaseCreation, PurchaseDestination
    from ._leftovers import CreatableLine


def aimed(
    creation: "PurchaseCreation", item: "CreatableLine", accounts: "PassAccounts",
) -> "PurchaseCreation":
    """Return an ADD naming what its destination has become.

    Args:
        creation: The ADD, as submitted.
        item: The same line as this pass offers it, with the envelopes its paycheck holds and
            what the merchant's rule comes to for it.
        accounts: The pass's accounts, for where a new envelope goes.

    Returns:
        The same ADD with one of these for a destination:

        * the new envelope it asks for, where this paycheck now has one (:func:`_already_made`);
        * where it has none, the one the merchant's rule would place here, where that is the
          new envelope asked for (:meth:`~._placement.NamedDefinition.is_the_envelope`): an
          answer made in another paycheck made it, and one answer makes one envelope;
        * the row this paycheck now holds of the one the merchant's rule names, where the ADD
          asks to have one placed;
        * otherwise what was submitted.  Where that is no longer on offer the door refuses it,
          and a card's control has no such option and opens on none.
    """
    placement = item.placement
    if creation.new_envelope is not None:
        made = _already_made(creation.new_envelope, item, accounts)
        if len(made) == 1:
            return replace(
                creation, new_envelope=None, transaction_id=made[0].transaction_id,
            )
        if (
            not made and placement is not None and placement.places
            and placement.definition.is_the_envelope(creation.new_envelope, accounts)
        ):
            return replace(
                creation, new_envelope=None, template_id=placement.definition_id,
            )
    elif (
        creation.template_id is not None and placement is not None and placement.records_in
        and placement.definition_id == creation.template_id
    ):
        return replace(
            creation, template_id=None,
            transaction_id=placement.destination.transaction_id,
        )
    return creation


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
        raise ValidationError(
            f"This paycheck already has {len(made)} envelopes called "
            f"{creation.new_envelope.name}.  Pick the one this goes in.  Nothing was changed."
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
