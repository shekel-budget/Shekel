"""What settling still-planned plan items would book, signed: the offer's one price.

**One price for a row and a transfer leg** (ruling **plan#1983**, "price the
parent, draw the side").  A Projected row and a still-planned leg are offered
at what their settle verb would book, and both verbs book the settle
composition's answer for the item's PARENT -- the row itself, or the leg's
transfer (``transaction_service.settle_amounts_by_key``, which values a leg
as its transfer) -- so the figure is the parent's, signed for the item's
account.  ``_valuation.transaction_price`` and
``_leg_valuation.leg_price`` were two prices until that ruling's settle fold,
each routing to its own table's settle twin; the twins are one composition
now, and so is the price.

Its own leaf because both of its readers import it: :mod:`._valuation` imports
:mod:`._leg_valuation` and never the reverse, so the one price can live in
neither.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, a map of ``Decimal`` (or ``None``) out, no Flask import, no clock
read.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from app.services import cash_ledger, transaction_service, transfer_legs
from app.services.transfer_legs import PlanItem, cell_key


def settle_prices(
    items: Iterable[PlanItem], basis: "cash_ledger.AmountBasis",
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return what settling each still-planned item would book, signed, or ``None``.

    The one branch here is the verb's own partition rather than a money rule
    of its own:

    * a row that settles from its purchases
      (``transaction_service.settles_from_entries``, the verb's own
      predicate) is worth ``0`` to the offer: the bank line it could be is one
      of its purchases, each a candidate of its own (ruling **R-BAL78**).  A
      transfer holds no purchase, so a leg never takes this arm;
    * any other item is worth what settling its parent would book,
      ``transaction_service.settle_amounts_by_key_or_none``, signed for the
      item's account by
      :func:`~app.services.cash_ledger.cash_leg_of`, which asks a row or a leg
      its direction and contributing gate.  A retained STATED record (a
      reverted row's kept figure, ruling **R-BAL61**, or a transfer's) is
      honoured there, so a kept movement's candidate is priced at what its
      re-settle books and not at a stale column.

    **It prices a still-planned item only** (plan step ``credit_card:CC-5-4a-1``,
    ruling **R-CC43**).  Through ``CC-5-3`` the row price carried a settled
    arm -- ``status_seam.covered_cash_leg`` on the screen's account (rulings
    **R-BAL81**, **R-CC40**) -- because a settled row was the candidate and
    its movement the price.  The movement is the candidate now
    (``_valuation.settlement_candidate`` reads it directly), so a settled item
    has no price here and this function is not asked for one:
    ``_candidates._transaction_candidates`` scopes on ``Projected``, a leg's
    loader on its transfer being Projected
    (``transfer_legs.offerable_transfer_legs``), and the re-price declines an
    item that has since settled.  A reverted row's kept movement re-settles
    through the row's door, so ``settlement_prices``' un-dated arm asks
    this too.

    **The settle composition cannot REFUSE an item this module's scope
    admits** (``ValidationError``), and that is why there is no guard against
    one here.  It refuses exactly a soft-deleted parent;
    ``_candidates._transaction_candidates`` excludes a
    deleted row through ``balance_contributing_clause``, and the leg loaders
    offer live transfers only.  A ``try`` around it would be a guard nothing
    could ever observe, which this project has twice measured as worse than
    none; one arriving here is a defect to surface, not a row to count.

    **An item the amount model cannot price is ``None``, REPORTED rather than
    swallowed or raised.**  It means the amount model had no rule for the
    parent.  A matcher cannot offer an item it cannot price without guessing,
    so the item leaves the candidate set; but a reader that dropped it
    silently would hide a broken row, and one that raised would make the whole
    review screen unreachable for one bad row with no in-app repair -- which
    is finding **N-302**'s shape.  :class:`~._subjects.Candidates` carries the
    count instead and the screen says so.

    **The items are asked as ONE set** (ruling plan#4557): the settle
    composition's per-item form loads what the settle reads for the whole
    list once and answers ``None`` for a refused item alone, never for its
    neighbours.  Each offer arm asks its whole list, and a re-price its one
    item, a set of one.  Until that ruling each item was asked alone, a
    ``try`` around a set of one here, which loaded per item: about five
    statements an offered row, and more with each distinct definition.

    Args:
        items: The Projected rows or the still-planned legs
            (``_leg_valuation.offered_legs``) to price.
        basis: The PASS's
            :class:`~app.services.cash_ledger.AmountBasis`, built once by
            :meth:`~._scope.ReviewScope.build` and threaded (plan step
            X-au-j).  Every offered row built its own until then, which finding
            **N-309** measured at **609 salary-pricing and 609 loan-pricing
            constructions** over 825 candidates and `4.7 s` to render -- and
            ``amount_basis``'s own docstring had already named calling the
            derivations per row as finding **N-228**.

    Returns:
        ``{cell_key: price}`` covering every item: its signed cash effect on
        the account its settle books on, or ``None`` when the amount model
        cannot answer for its parent.
    """
    items = list(items)
    booked = transaction_service.settle_amounts_by_key_or_none(items, basis)
    return {
        cell_key(item): _signed(item, booked[cell_key(item)])
        for item in items
    }


def _signed(item: PlanItem, booked: "Decimal | None") -> "Decimal | None":
    """Return *item*'s offer price from what settling its parent would book.

    :func:`settle_prices`' value for one item: ``0`` for a row whose
    purchases are its figure, ``None`` where the amount model could not
    price the parent (*booked* is ``None``), else *booked* signed for the
    item's account.
    """
    if transaction_service.settles_from_entries(transfer_legs.parent_of(item)):
        # Its purchases ARE the figure (ruling **R-BAL78**) and each is a
        # candidate of its own, so the row is worth nothing to the offer.
        return Decimal("0")
    if booked is None:
        return None
    return cash_ledger.cash_leg_of(item, booked)
