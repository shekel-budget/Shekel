"""
Shekel Budget App -- What a purchase's edit form posts, as the door takes it

The edit form posts an amount beside a Charge/Refund control, and a bare bank
day; ``entry_service.update_entry`` takes one signed figure with who wrote it,
and one day with how it is known.  These two turn the first into the second,
and both read a value the form posted back unchanged as nothing stated.  Split
out of ``routes/entries.py`` at task#4898, which that module's length
limit asked for.

They change the loaded payload in place and read no session.
"""

from typing import Any

from app.routes._typed_figure import typed_figure
from app.services import entry_service
from app.services.cash_ledger import movement_figure_for
from app.services.money_moved import Share
from app.services.settle_day import settle_day_of, submitted_settle_day


def compose_the_amount(
    data: dict[str, Any], entry: Share,
) -> "str | None":
    """Turn a submitted magnitude and direction into the stored figure.

    :func:`pair_the_posting_day`'s sibling, and it exists for the same reason:
    the service takes ONE value where the form posts TWO controls, and the
    route is where a submission becomes what the door accepts.

    **The pair travels together -- both, or neither** (developer ruling
    2026-09-01, plan step ``bank_import:X-gj-2b-3``).  The edit form renders
    the amount box and the Charge/Refund control side by side, so a browser
    sends both.  A submission carrying one without the other is hand-made or
    stale, and it cannot be composed: an amount with no direction has no sign,
    and guessing one either way writes money the owner did not state.  It is
    REFUSED rather than defaulted.

    **An amount posted back UNCHANGED states nothing**
    (task#4898), as :func:`pair_the_posting_day` reads an unchanged day: the
    box opens holding the stored amount, so a save that only re-dates or
    renames a purchase carries it too, and writing it would say a person
    typed a figure the bank stated.

    ``direction`` is removed either way -- the service's ``_UPDATABLE_FIELDS``
    names the columns an entry has, and direction is not one of them: it is
    how a human says what the sign should be.

    Args:
        data: The loaded update payload, MUTATED in place.
        entry: The purchase being PATCHed, for the amount it already records.

    Returns:
        ``None`` when the payload is coherent, else the sentence to refuse it
        with.
    """
    has_amount = "amount" in data
    has_direction = "direction" in data
    if has_amount != has_direction:
        data.pop("direction", None)
        return (
            "An amount and whether it is a charge or a refund are one answer, "
            "and this submission carried only one of them. Reopen the purchase "
            "and save it again."
        )
    if has_amount:
        # A PERSON typed it -- this is the entry PATCH -- and the figure says
        # so (plan step X-bi-3e-1, ruling R-BAL61); ``figure`` is the key the
        # door reads, as ``settle_day`` is for the day.
        amount = entry_service.purchase_amount(
            data.pop("amount"),
            records_a_refund=data.pop("direction") == entry_service.REFUND,
        )
        if amount != movement_figure_for(entry.plan, entry.amount):
            data["figure"] = typed_figure(amount)
    return None


def pair_the_posting_day(
    data: dict[str, Any], entry: Share,
) -> None:
    """Replace a submitted ``settled_on`` with the PAIR the service takes.

    Plan step **X-az**.  ``entry_service.update_entry`` writes the posting day
    and the basis that says how that day is known as one
    :class:`app.services.settle_day.SettleDay`, so a bare date is not something
    it can accept: the two columns are welded by
    ``ck_transaction_entries_settle_day_basis_pairing`` and there is one writer
    for the pair.

    **It is ECHO-AWARE, and that is not a nicety -- it is what stops this door
    re-opening the defect the step closes.**  The purchase popover renders the
    Posted date input on EVERY entry, prefilled with the stored day, so an
    owner who saves any edit re-submits the day it already carried.  Wrapping that
    unconditionally as ``entered`` rewrote the reconcile panel's ``asserted``
    upper BOUND as the owner's own typing -- with the day unchanged, so the
    clearing link survived and nothing signalled it -- and
    ``CandidateRow.expected_window`` then collapsed the purchase to a point at
    the assertion day, out of reach of its own bank line.  Measured on
    production 2026-08-22: **59 of 66 linked purchases, ``$4,173.07``**, one
    innocuous save each.  The rule itself is
    :func:`app.services.settle_day.submitted_settle_day`, shared with the two
    status doors so all three read a re-submitted day the same way.

    **A day that MOVED is ``entered``, and this is the only door that can say
    so.**  It is the owner's own record -- no bank statement showed it and no
    balance assertion bounds it.  The other two kinds are written elsewhere and
    neither can reach this handler: the statement matcher passes ``observed``
    through the same service door, and the reconcile panel states its ``asserted``
    days to ``money_writer`` itself.

    An explicit ``None`` is a real user act -- *"I ticked this as posted and the
    statement does not actually show it"* -- and stays a ``None``, which clears
    both columns.  **An EMPTY date input IS that ``None``**: the schema declares
    ``settled_on`` ``allow_none``, and ``_normalize_empty_inputs`` maps ``""`` to
    ``None`` for exactly such a field rather than dropping the key, which is what
    ``EntryUpdateSchema``'s own comment says the flag is for.  It reaches here as
    a present key carrying ``None``, and the echo rule is skipped for it because
    an emptied box asserts a CHANGE rather than re-stating a day.

    Args:
        data: The schema-loaded PATCH payload, mutated in place.
        entry: The purchase being PATCHed, for the pair it ALREADY records --
            which is what the echo rule compares against.
    """
    if "settled_on" not in data:
        return
    submitted = data.pop("settled_on")
    data["settle_day"] = (
        None if submitted is None
        else submitted_settle_day(submitted, settle_day_of(entry.side.bank_day))
    )
