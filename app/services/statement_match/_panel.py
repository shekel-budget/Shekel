"""What recording one line would do, and which of his items it could be matched to.

:class:`AddTab` says which act ADD performs for a line and what its controls open on, so no
template asks a bank line's sign.  :class:`MatchCandidates` holds the items *On my grid already*
lists for it.

**The list opens on the line's own pay period and the SEARCH reaches further** (developer,
2026-08-30); since ruling#7804 it opens with the items the line names too, wherever they are
planned (:mod:`._named_rows`).  Both halves are load-bearing:

* the PERIOD is what he most often wants: measured 2026-08-30 on the developer's own account,
  every payroll deposit finds its own components there, 6 to 15 items a line;
* the SEARCH is over every item the line may be matched to (every one on the account that
  records money, and every plan of a paycheck a recorded line is near,
  :func:`~._reach.paychecks_in_reach`; but for cash back, task#6256), because a bound that
  cannot be widened is the cap finding **N-374** refused: *the row that explains a line may be
  number 51*.  All 9 of the 9 card payments measured had items to match that their own period
  did NOT hold.

**No bound of the PROPOSER's is applied here** (:func:`~._pairing.within_window`).  That
predicate answers *would the app OFFER this pairing*, and this list answers *what may the owner
ASSERT*: narrowing by it would withdraw a pairing the accept door would take.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read, no query -- the pass
and the calendar arrive already derived.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._creations import NEW_ENVELOPE, PurchaseCreation
from ._sign import is_inflow

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection

    from ._creations import BillCharge, IncomeCreation, NewEnvelope
    from ._leftovers import CreatableLine, RecordableInflow
    from ._offers import BankLine
    from ._placement import Placement
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._subjects import CandidateRow, RowKind
    from ._submission import ReviewedRow


class AddAct(enum.Enum):
    """Which act the ADD verb performs for one line.

    Ruling **bank_import:R-HP** names ADD once -- *new spending or income the
    budget did not have* -- and the app has TWO doors under it:
    :func:`~._create.create_purchase_from_line` files a purchase into a
    container, and ``bank_import:R-GW``'s income door records a row against no
    container at all.  They take different submissions and offer different
    controls.

    **It is a FIELD the builder states rather than a sign the reader tests**: it
    knows which of the pass's lists it drew the line from.  A template asking
    ``line.amount > 0`` would be a SECOND spelling of
    :func:`~._leftovers._recordable_inflows`' own partition, and the two would
    not even agree: a refund is money arriving and is filed as a purchase
    (ruling **R-II**).

    **CARD_CREDIT is the income door's act on a CREDIT CARD**
    (task#5052, ruling#5048): the same submission and the same row, worded
    for what it is there -- a credit that lowers what the card is owed, and
    not income.  Since step#1038 it is a deposit a rule names an income
    category for: cash back is the next one.

    **REDEMPTION is the income door's act for cash back on a card**
    (step#1038, ruling#5568): the same submission, recorded as an entry under
    the card's Cash back item (:meth:`~._bars.CreationBars.redeems_cash_back`),
    money back on the item's spending and never income (ruling#5812), so the
    page names the item rather than a category a rule gave.

    **CASH_BACK_TAKEN_BACK is that act undone** (task#5679): the same
    submission and the same item, for a cash-back line the money went OUT on,
    which raises what the card is owed where a redemption lowers it.
    """

    PURCHASE = "purchase"
    INCOME = "income"
    CARD_CREDIT = "card_credit"
    REDEMPTION = "redemption"
    CASH_BACK_TAKEN_BACK = "cash_back_taken_back"


@dataclass(frozen=True)
class AddTab:
    """What recording one line would do, and what its controls open on.

    Attributes:
        act: Which act ADD performs here (:class:`AddAct`).
        placement: What a standing rule comes to for this line
            (:class:`~._placement.Placement`), or ``None`` where the owner has
            stated none.  Ruling **R-HS**: a destination a rule NAMES is a
            suggestion the app can justify, so the control opens on it.
    """

    act: AddAct
    placement: "Placement | None"
    #: What the row the income door writes would be filed under: the category a
    #: standing rule names for this merchant, which is what
    #: :func:`~._income.record_income_from_line` files it under, or ``None``
    #: where none reaches it and the row carries no category until the owner
    #: gives it one.  Always ``None`` for a purchase, whose category is its
    #: envelope's.  Required, because the page says *no category* for ``None``:
    #: it said so over a rule that named one until task#5115.
    income_category: "str | None"
    #: The ADD this line was pressed on and refused, which its controls open on
    #: in place of the rule's suggestion (**R-BI3**, :mod:`._came_back`), or
    #: ``None`` for a line nobody has pressed.
    refused: "PurchaseCreation | BillCharge | IncomeCreation | None" = None
    #: The name of the card's Cash back item a REDEMPTION, or one taken back, is
    #: recorded under (step#1038), which the page prints; else ``None``.  The
    #: category it is filed under is :attr:`income_category`, as for the
    #: income door's other two acts.
    cash_back_item: "str | None" = None

    @classmethod
    def for_purchase(
        cls, item: "CreatableLine",
        refused: "PurchaseCreation | BillCharge | None" = None,
    ) -> "AddTab":
        """Return what ADD offers for one line it would file as a purchase.

        Args:
            item: The line, and what a rule comes to for it.
            refused: See :attr:`refused`.

        Returns:
            The :class:`AddTab`.
        """
        return cls(
            act=AddAct.PURCHASE,
            placement=item.placement,
            income_category=None,
            refused=refused,
        )

    @classmethod
    def for_money_in(
        cls, item: "RecordableInflow", *, on_a_card: bool,
        refused: "IncomeCreation | None" = None,
    ) -> "AddTab":
        """Return what ADD offers for one line of money coming in, or a card's cash back.

        **Such a row is filed against NO container** (ruling **R-GW**), so it carries no
        placement, and :class:`AddAct` says which act this is instead of a template reading
        the sign.

        Args:
            item: The :class:`~._leftovers.RecordableInflow`.
            on_a_card: Whether the statement is a credit card's.
            refused: The ADD the last press refused for this line, or ``None``.

        Returns:
            Its :class:`AddTab`.
        """
        placement, redemption = item.placement, item.redeemed_under
        if redemption is not None:
            return cls(
                act=(
                    AddAct.REDEMPTION if is_inflow(item.line.amount)
                    else AddAct.CASH_BACK_TAKEN_BACK
                ),
                placement=None, income_category=redemption.category,
                refused=refused, cash_back_item=redemption.item,
            )
        return cls(
            act=AddAct.CARD_CREDIT if on_a_card else AddAct.INCOME,
            placement=None,
            # ``None`` where the rule names no category, or one he has archived.
            income_category=None if placement is None else placement.category,
            refused=refused,
        )

    @property
    def chosen(self) -> "str | None":
        """Return which of the places it could go is picked before anything is pressed.

        Returns:
            What the owner had picked, on a line that came back; else what the
            merchant's rule suggests; else ``None``, for none.
        """
        if self.refused is not None:
            return self.refused.select_value
        return None if self.placement is None else self.placement.select_value

    @property
    def opens_on_a_new_envelope(self) -> bool:
        """Return whether :attr:`chosen` is the new-envelope option."""
        return self.chosen == NEW_ENVELOPE

    @property
    def new_envelope(self) -> "NewEnvelope | None":
        """Return what the new envelope's own two fields open filled with.

        Returns:
            What the owner had typed, on a line that came back asking for one;
            else the envelope the merchant's rule would make; else ``None``.
        """
        refused = self.refused
        if isinstance(refused, PurchaseCreation) and refused.new_envelope is not None:
            return refused.new_envelope
        return None if self.placement is None else self.placement.new_envelope

    @property
    def separate_from(self) -> "frozenset[ReviewedRow]":
        """Return the rows the owner has already said this line is not.

        Returns:
            Them, on a line that came back; else none.  *None of these* is drawn
            picked only where they still answer for every row listed.
        """
        return frozenset() if self.refused is None else self.refused.separate_from

    @property
    def records_a_purchase(self) -> bool:
        """Return whether ADD would file a purchase into a container.

        Returns:
            Whether :attr:`act` is :attr:`AddAct.PURCHASE`.  **A predicate
            rather than a value for the template to compare**, so the screen
            never spells an enum's own string: this, :attr:`records_income`,
            :attr:`credits_this_card`, :attr:`redeems_cash_back` and
            :attr:`takes_back_cash_back` partition :class:`AddAct`, and a
            template renders one arm each with no ``else`` -- so another act
            added later renders nothing rather than the wrong control.
        """
        return self.act is AddAct.PURCHASE

    @property
    def records_income(self) -> bool:
        """Return whether ADD would record an income row against no container.

        Returns:
            Whether :attr:`act` is :attr:`AddAct.INCOME`.  See
            :attr:`records_a_purchase` for why this is a predicate.
        """
        return self.act is AddAct.INCOME

    @property
    def credits_this_card(self) -> bool:
        """Return whether ADD would record a credit on the card itself.

        Returns:
            Whether :attr:`act` is :attr:`AddAct.CARD_CREDIT`.  See
            :attr:`records_a_purchase` for why this is a predicate.
        """
        return self.act is AddAct.CARD_CREDIT

    @property
    def redeems_cash_back(self) -> bool:
        """Return whether ADD would record a redemption under the Cash back item.

        Returns:
            Whether :attr:`act` is :attr:`AddAct.REDEMPTION`.  See
            :attr:`records_a_purchase` for why this is a predicate.
        """
        return self.act is AddAct.REDEMPTION

    @property
    def takes_back_cash_back(self) -> bool:
        """Return whether ADD would record cash back the card took back.

        Returns:
            Whether :attr:`act` is :attr:`AddAct.CASH_BACK_TAKEN_BACK`.  See
            :attr:`records_a_purchase` for why this is a predicate.
        """
        return self.act is AddAct.CASH_BACK_TAKEN_BACK


@dataclass(frozen=True)
class MatchCandidates:
    """Every row one bank line may be matched against by hand.

    Built for the one line whose list is open, never for the whole page: which
    rows a line may take is that line's own fact, because a row the app has
    suggested for another line is offered to the line whose merchant it names
    (:meth:`~._already_held.HeldRows.offered_to`, ruling#5151).

    Attributes:
        every: Every row offered, in the pass's own order: what the search
            reaches.
        in_period: The ones in the line's own pay period, which the list opens
            on before any search, beside the rows the line names
            (:func:`~._named_rows.named_rows`).
    """

    every: "tuple[CandidateRow, ...]"
    in_period: "tuple[CandidateRow, ...]"

    @classmethod
    def of(
        cls, scope: "ReviewScope", review: "ReviewSet", line: "BankLine",
        named: "Collection[tuple[RowKind, int]]" = (),
    ) -> "MatchCandidates":
        """Return the rows *line*'s list may offer.

        **The period is the one the bank POSTED the line into**, and that is
        the MATCH clock rather than the ADD clock: accepting a match writes
        the bank's POSTED day onto every row it names, where recording a
        purchase files it by the day it was MADE
        (:attr:`~._offers.BankLine.happened_on`).  The two clocks differ by
        ruling **R-FW** and each surface asks the one its own act turns on.

        **A row is in every period its own WINDOW touches**
        (:attr:`~._subjects.CandidateRow.expected_window`), which is the one
        published answer to *when does the app think this money moved* and is
        deliberately not a second day rule invented here.  A purchase made in
        one period and settled in the next is therefore offered on both, which
        is right: either period's bank line may be the movement that settled
        it.

        **A tax return's row is in every period of the year it is filed in, for
        a line moving its way** (step#7648).  A charge's list would otherwise
        list the year's refund from January until it came.  The search reaches
        it from any line, as it does every row.

        Args:
            scope: The pass's scope, for the calendar.
            review: The pass.
            line: The bank line.
            named: The rows the line is asking about as its form stands, each of which its
                list offers (:meth:`~._already_held.HeldRows.offered_to`).

        Returns:
            The :class:`MatchCandidates`.  :attr:`in_period` is empty when no
            period covers the posting day -- which the pass's own calendar
            split makes unreachable for a waiting line, and is answered rather than
            raised so that a later reader cannot be surprised.
        """
        every = review.held_rows.offered_to(line, named)
        period = scope.calendar.period_containing(line.posted_on)
        return cls(
            every=every,
            in_period=() if period is None else tuple(
                row for row in every
                # **A row the app can date no way at all reaches no period.**
                # It is unconstructible through either candidate arm -- a
                # purchase's day is a NOT NULL column and a transaction's
                # constructor declines a row whose period the calendar lacks
                # -- and :func:`~._pairing.within_window` refuses the same row
                # for the same reason.  The SEARCH still reaches it, because a
                # bound the owner cannot widen is the cap finding **N-374**
                # refused.
                if row.expected_window is not None
                and row.expected_window[0] <= period.end_date
                and row.expected_window[1] >= period.start_date
                and (
                    row.open_year is None
                    or is_inflow(row.cash_amount) == is_inflow(line.amount)
                )
            ),
        )

    def matching(self, query: str) -> "tuple[CandidateRow, ...]":
        """Return every row this line may take that matches *query*.

        **Over every row offered and never one pay period**, the half of the
        developer's 2026-08-30 ruling that keeps a card payment groupable:
        finding **N-374** refused a cap on this list, and a search that could
        only reach one pay period would be one.

        **It matches the row's LABEL or its FIGURE**, because those are the
        two things an owner knows about a row they are looking for -- the
        `$2,473.38` of a payroll component as readily as its name.  The figure
        is compared as the plain decimal string the app stores, so no
        formatting decision is taken here: a service that searched
        ``"$2,473.38"`` would be the second money formatter this package
        refuses beside ``_money_macros.money``.

        Args:
            query: What the owner typed.  Empty (or blank) matches nothing,
                because an empty search is not a search -- the caller renders
                :attr:`in_period` instead.

        Returns:
            The matching rows, in the pass's own order.
        """
        wanted = query.strip().casefold()
        if not wanted:
            return ()
        return tuple(
            row for row in self.every
            if wanted in row.label.casefold()
            or wanted in f"{row.cash_amount:f}"
        )
