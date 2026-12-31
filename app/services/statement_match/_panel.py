"""What the OPENED card discloses: four verb tabs, and what each one offers.

Plan step ``bank_import:X-gj-1b``; rulings **bank_import:R-HR**, **R-HS**,
**R-HW** and **R-HX**.  Ruling **R-HR** draws the boundary this module exists
to state: *the card shows the DECISION; the disclosure is one click away*.  A
:class:`~._cards.LineCard` carries what is printed on the card -- the bank's
facts, the amount, one sentence and OK -- and a :class:`VerbPanel` carries
everything the panel behind it renders.

**It is two values rather than one wide one, and that is what deleted a
fence.**  :class:`~._cards.LineCard` carried twelve attributes under a
``too-many-instance-attributes`` disable, and plan step ``X-gj-1b`` needed two
more: which act ADD would perform for this line, and the rows its MATCH tab
offers.  Fourteen under a disable is a rule the linter states and nobody
enforces; the split states the same boundary in the type system, so a template
cannot print a panel fact beside the sentence and every value here is under
the ceiling on its own.

**Each verb tab is its own value where it has anything to offer.**  ADD files
a purchase into a container the owner picks between, or records an income row
against no container at all -- two doors, two controls -- so
:class:`AddTab` names WHICH, and no template asks a bank line's sign.  MATCH
offers rows, which its pane asks for itself (:class:`MatchCandidates`), and
:class:`MatchTab` holds what the card knows of it before then.
TRANSFER offers the accounts the money may have moved to or from
(:class:`~._transfer_ends.TransferTab`, task#5274 of step#5047).  SKIP has a
door that takes no ARGUMENT (plan step ``bank_import:X-gj-4b``), so it carries
no value here: an OPEN SKIP renders what the act does and what it does not do,
because there is nothing for the owner to choose between.

**The MATCH tab opens on the line's own pay period and the SEARCH reaches
further** (developer, 2026-08-30, on the measurement below); since ruling#7804
it opens with the rows the card is asking about too, wherever they are planned
(:mod:`._named_rows`).  Both halves are load-bearing:

* the PERIOD is what the card renders with the page, so the group the owner
  actually builds is one click deep and needs no JavaScript.  Measured
  2026-08-30 on the developer's own account: 6 to 15 rows per card, 311 row
  renders across all 27 cards -- and every payroll deposit finds its own
  components there, ``2026-03-26``'s `$2,573.42` against
  ``Health Insurance Allowance`` `$100.00` + ``Data Manager`` `$2,473.38`, a
  difference of `$0.04` (finding **salary:N-391**, which is the bank half
  of the retired **N-239**);
* the SEARCH is over every unexplained row the line may be matched to (every
  one on the account that records money, and every plan of a paycheck a
  recorded line is near, :func:`~._reach.paychecks_in_reach`; but for cash
  back, task#6256), because a bound
  that cannot be widened is the cap finding **N-374** refused -- *the row that
  explains a line may be number 51*.  Measured on the same data: all 9 of the
  9 card payments had rows to match that their own period did NOT hold (CC
  Payback rows, until step#1034), the worst
  ``2026-04-10``'s `-$627.39` whose period held none at all.
  Rendering every row in every card is what the widening replaces, and that
  was measured out: 67 rows in 18 cards at the workbench's own 991 bytes a
  row is ~1.2 MB.

**No bound of the PROPOSER's is applied here** (:func:`~._pairing
.within_window`).  That predicate answers *would the app OFFER this pairing*,
and this list answers *what may the owner ASSERT* -- the question the
retired hand-build workbench answered with no day test at all.  Narrowing by
it would
withdraw from the owner a pairing the accept door would take, which is the
opposite of every bound this package applies.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read, no query -- the pass
and the calendar arrive already derived.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._creations import NEW_ENVELOPE
from ._rules import is_inflow
from ._sentence import for_added_income
from ._verbs import Verb, VerbOffer

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._creations import (
        IncomeCreation,
        NewEnvelope,
        PurchaseCreation,
        PurchaseDestination,
    )
    from ._leftovers import CreatableLine, RecordableInflow
    from ._offers import BankLine, MatchProposal
    from ._placement import Placement
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._sentence import Span
    from ._subjects import CandidateRow
    from ._submission import ReviewedRow
    from ._transfer_ends import TransferTab


class AddAct(enum.Enum):
    """Which act the ADD verb performs for one line.

    Ruling **bank_import:R-HP** names ADD once -- *new spending or income the
    budget did not have* -- and the app has TWO doors under it:
    :func:`~._create.create_purchase_from_line` files a purchase into a
    container, and ``bank_import:R-GW``'s income door records a row against no
    container at all.  They take different submissions and offer different
    controls.

    **It is a FIELD the builder states rather than a sign the reader tests.**
    Every card builder already knows which of the pass's lists it drew its
    line from, so it reads the answer off that mechanism -- the argument
    :func:`~._verbs.offers_for` makes in as many words for ``add_waits``.  A
    template (or this module) asking ``line.amount > 0`` would be a SECOND
    spelling of :func:`~._leftovers._recordable_inflows`' own partition, and
    the two would not even agree: a refund is money arriving and is filed as a
    purchase (ruling **R-II**).

    **CARD_CREDIT is the income door's act on a CREDIT CARD**
    (task#5052, ruling#5048): the same submission and the same row, worded
    for what it is there -- a credit that lowers what the card is owed, and
    not income.  Since step#1038 it is a deposit a rule names an income
    category for: cash back is the next one.

    **REDEMPTION is the income door's act for cash back on a card**
    (step#1038, ruling#5568): the same submission, recorded as an entry under
    the card's Cash back item (:meth:`~._bars.CreationBars.redeems_cash_back`),
    money back on the item's spending and never income (ruling#5812), so the
    pane names the item rather than a category a rule gave.

    **CASH_BACK_TAKEN_BACK is that act undone** (task#5679): the same
    submission and the same item, for a cash-back line the money went OUT on,
    which raises what the card is owed where a redemption lowers it.
    """

    PURCHASE = "purchase"
    INCOME = "income"
    CARD_CREDIT = "card_credit"
    REDEMPTION = "redemption"
    CASH_BACK_TAKEN_BACK = "cash_back_taken_back"


#: What :attr:`AddTab.separate_words` says for each act that is not a refund.
_SEPARATE_WORDS: "dict[AddAct, str]" = {
    AddAct.PURCHASE: "This is a separate purchase",
    AddAct.INCOME: "This is separate income",
    AddAct.CARD_CREDIT: "This is a separate credit",
    AddAct.REDEMPTION: "This is a separate redemption",
    AddAct.CASH_BACK_TAKEN_BACK: "This is separate cash back the card took back",
}


@dataclass(frozen=True)
class AddTab:
    """What the panel's ADD tab offers for one line.

    Attributes:
        act: Which act ADD performs here (:class:`AddAct`).
        destinations: The budget lines this could become a purchase against,
            in the line's own pay period.  **Empty is a real answer** -- a
            period whose every envelope has closed at a fixed figure offers
            none, and a NEW envelope is then the only arm -- and it is always
            empty for the two acts of the income door, whose row is filed
            against no container.
        placement: What a standing rule comes to for this line
            (:class:`~._placement.Placement`), or ``None`` where the owner has
            stated none.  Ruling **R-HS**: a destination a rule NAMES is a
            suggestion the app can justify, so the control opens on it.

    **A card whose ADD has no act at all carries no** :class:`AddTab`: a
    proposal's line has no destination worked out for it, and a line ruling
    **R-GJ** bars may never become spending.  The tab still RENDERS on those
    cards (**R-HW**) -- what it renders is its
    :attr:`~._verbs.VerbOffer.waiting_for`, which is the whole of what a shut
    verb has to say.
    """

    act: AddAct
    destinations: "tuple[PurchaseDestination, ...]"
    placement: "Placement | None"
    #: Whether the purchase this ADD would file is a REFUND -- money the bank
    #: gave BACK, filed as a negative purchase into the container the owner's
    #: rule names (ruling **R-II**, plan step ``bank_import:X-gj-2b``).
    #:
    #: **A FIELD the builder states, for the reason :class:`AddAct` is one.**
    #: The card builder already knows the line's direction; a template asking
    #: ``card.line.amount > 0`` would be a SECOND spelling of the partition
    #: :func:`~._bars.line_pipeline` owns, which the paragraph above forbids.
    #: Always ``False`` for the income door's two acts, which file no purchase.
    # **No DEFAULT** (plan step ``bank_import:X-gj-2b-3``).  It carried
    # ``= False``, and a defaulted direction flag silently means CHARGE --
    # which is the sentence this field was added to stop printing over a
    # refund.  ``CreatedPurchase.records_a_refund`` is required for the same
    # reason, and ``create_purchase_from_line``'s own arguments record the
    # rule: a default would silently mean something.
    records_a_refund: bool
    #: What the row the income door writes would be filed under: the category a
    #: standing rule names for this merchant, which is what
    #: :func:`~._income.record_income_from_line` files it under, or ``None``
    #: where none reaches it and the row carries no category until the owner
    #: gives it one.  Always ``None`` for a purchase, whose category is its
    #: envelope's.  Required, because the pane says *no category* for ``None``:
    #: it said so over a rule that named one until task#5115.
    income_category: "str | None"
    #: The ADD this card was pressed on and refused, which the pane is drawn
    #: from in place of the rule's suggestion (**R-BI3**,
    #: :mod:`._came_back`), or ``None`` on a card nobody has pressed.
    refused: "PurchaseCreation | IncomeCreation | None" = None
    #: The name of the card's Cash back item a REDEMPTION, or one taken back, is
    #: recorded under (step#1038), which the pane prints; else ``None``.  The
    #: category it is filed under is :attr:`income_category`, as for the
    #: income door's other two acts.
    cash_back_item: "str | None" = None

    @classmethod
    def for_purchase(
        cls, item: "CreatableLine",
        refused: "PurchaseCreation | None" = None,
    ) -> "AddTab":
        """Return what ADD offers for one line it would file as a purchase.

        The one builder of it, for the card and for the list its pane asks for
        again when another envelope is picked.

        Args:
            item: The line, its destinations and what a rule comes to for it.
            refused: See :attr:`refused`.

        Returns:
            The :class:`AddTab`.
        """
        return cls(
            act=AddAct.PURCHASE,
            destinations=item.destinations,
            placement=item.placement,
            # Money ARRIVING that a rule files as a purchase is a REFUND
            # (ruling **R-II**).  Stated here, where the line is in hand, so no
            # template restates the partition -- and asked through
            # :func:`~._rules.is_inflow`, which is the ONE statement of the
            # bank's sign convention this package has.
            records_a_refund=is_inflow(item.line.amount),
            income_category=None,
            refused=refused,
        )

    @classmethod
    def for_money_in(
        cls, item: "RecordableInflow", *, on_a_card: bool,
        refused: "IncomeCreation | None" = None,
    ) -> "AddTab":
        """Return what ADD offers for one line of money coming in, or a card's cash back.

        **Such a row is filed against NO container**, so the tab offers no destinations and
        carries no placement: ruling **R-GW** states that emptiness as the whole difference
        between the two ADD doors, and :class:`AddAct` is what says which one this is
        instead of a template reading the sign.  For the same reason it is never a refund.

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
                destinations=(), placement=None, records_a_refund=False,
                income_category=redemption.category,
                refused=refused, cash_back_item=redemption.item,
            )
        return cls(
            act=AddAct.CARD_CREDIT if on_a_card else AddAct.INCOME,
            destinations=(), placement=None, records_a_refund=False,
            # ``None`` where the rule names no category, or one he has archived.
            income_category=None if placement is None else placement.category,
            refused=refused,
        )

    @property
    def chosen(self) -> "str | None":
        """Return which option the purchase pane's destination control opens on.

        Returns:
            What the owner had picked, on a card that came back; else what the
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
            What the owner had typed, on a card that came back asking for one;
            else the envelope the merchant's rule would make; else ``None``.
        """
        if self.refused is not None and self.refused.new_envelope is not None:
            return self.refused.new_envelope
        return None if self.placement is None else self.placement.new_envelope

    @property
    def separate_from(self) -> "frozenset[ReviewedRow]":
        """Return the rows the owner has already said this line is not.

        Returns:
            Them, on a card that came back; else none.  The box is drawn ticked
            only where they still answer for every row listed.
        """
        return frozenset() if self.refused is None else self.refused.separate_from

    @property
    def separate_words(self) -> str:
        """Return what the owner ticks to say none of the rows listed is this line.

        Returns:
            A sentence's opening that names what ADD would write, because one
            wording over all four would call a refund a purchase.
        """
        if self.records_a_refund:
            return "This is a separate refund"
        return _SEPARATE_WORDS[self.act]

    @property
    def says(self) -> "tuple[Span, ...] | None":
        """Return what the card says once ADD is its act and there is nothing to pick.

        Returns:
            The spans for money coming in; ``None`` for a purchase, whose sentence is
            its envelope's (:func:`~._said.said_of_each_pick`).
        """
        return None if self.records_a_purchase else for_added_income(self)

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
    def records_a_charge(self) -> bool:
        """Return whether ADD would file a purchase the bank TOOK money for.

        The complement of :attr:`records_a_refund` INSIDE the purchase arm, so
        the screen renders one sentence each with no ``else`` -- the same
        no-else partition :attr:`records_a_purchase` exists for.  A template
        that said *"spending your budget did not have"* on the bare purchase
        arm described a refund as spending, which is what this pair fixes.

        Returns:
            Whether ADD files a purchase and that purchase is not a refund.
        """
        return self.records_a_purchase and not self.records_a_refund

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
class MatchTab:
    """What the panel's MATCH tab holds for one line, before its rows are asked for.

    **No ROW is here but a suggestion's.**  It carried every candidate until plan
    step ``bank_import:X-gj-1b``: they were derived for all 248 of the developer's
    cards and rendered on none, since the pane is fetched when its tab is first
    shown and asks :class:`MatchCandidates` for itself.

    Attributes:
        proposal: The match a tier offers for this line
            (:class:`~._offers.MatchProposal`), or ``None``.  Its rows arrive
            TICKED, which is ruling **R-HS**'s justified pre-fill.
        asks: Whether :attr:`proposal` pays a card and waits to be told whether
            the card's balance already had it
            (:func:`~._payment_asks.proposals_that_ask`, ruling#6760).
        came_back: Whether the last press refused this line's MATCH and its pane
            is drawn again as it was left (:mod:`._opened_panes`).
    """

    proposal: "MatchProposal | None" = None
    asks: bool = False
    came_back: bool = False


@dataclass(frozen=True)
class VerbPanel:
    """The opened card: all four verbs, and what each of them offers.

    Ruling **bank_import:R-HW**: all four render on every line whatever this
    build can act on, and a verb whose door does not exist renders its
    explanation and NO submitting control.

    Attributes:
        offers: All four verbs and whether each has a door
            (:func:`~._verbs.offers_for`), in :class:`~._verbs.Verb`'s own
            order, which is the order the tabs render.
        notes: Every sentence this pass owes the reader about this line -- a
            rule it withheld, a tier's refusal, a bar -- in reading order.
            **Here and NOT on the card** (**R-HR**): printing them beside the
            line is the grain that put two sentences on the review screen
            sixteen times.
        answer_door: The sentence naming where a standing answer that parks
            this line is changed, or ``None`` where changing it would change
            nothing (:attr:`~._bars.BarredLine.answer_door`).
        add: What ADD offers (:class:`AddTab`), or ``None`` where this line's
            mechanism offers no ADD act at all.
        match: What MATCH holds (:class:`MatchTab`), which every line has.
        transfer: What TRANSFER offers (:class:`~._transfer_ends.TransferTab`),
            or ``None`` where the verb is shut for this line.
    """

    offers: "tuple[VerbOffer, ...]"
    notes: "tuple[str, ...]"
    answer_door: "str | None"
    add: "AddTab | None"
    match: MatchTab
    transfer: "TransferTab | None"

    def offer_for(self, verb: Verb) -> VerbOffer:
        """Return this line's offer for one verb.

        Args:
            verb: Which of the four.

        Returns:
            Its :class:`~._verbs.VerbOffer`.  Total, because
            :func:`~._verbs.offers_for` emits all four for every line
            (**R-HW**) -- so this cannot answer ``None`` and no caller needs
            an absence arm.

        Raises:
            StopIteration: Never in practice, and deliberately not defended
                against: a panel missing a verb would mean
                :func:`~._verbs.offers_for` had stopped being total, which is
                a defect to see rather than to absorb.
        """
        return next(offer for offer in self.offers if offer.verb is verb)

    @property
    def open_verbs(self) -> "tuple[Verb, ...]":
        """Return the verbs this line may actually end on, in tab order.

        Returns:
            The verbs whose door would accept this line.  Empty is reachable:
            a parked card payment on an account whose every row is already
            explained has no act at all, which is the holding state ruling
            **R-HQ** names.
        """
        return tuple(
            offer.verb for offer in self.offers if offer.is_open
        )


@dataclass(frozen=True)
class MatchCandidates:
    """Every row one bank line may be matched against by hand.

    Built for the one card whose pane is open, never for the whole page: which
    rows a line may take is that line's own fact, because a row the app has
    suggested for another line is offered to the line whose merchant it names
    (:meth:`~._already_held.HeldRows.offered_to`, ruling#5151).

    Attributes:
        every: Every row offered, in the pass's own order: what the search
            reaches.
        in_period: The ones in the line's own pay period, which the card opens
            on before any search, beside the rows it is asking about
            (:func:`~._named_rows.named_rows`).
    """

    every: "tuple[CandidateRow, ...]"
    in_period: "tuple[CandidateRow, ...]"

    @classmethod
    def of(
        cls, scope: "ReviewScope", review: "ReviewSet", line: "BankLine",
    ) -> "MatchCandidates":
        """Return the rows *line*'s MATCH pane may offer.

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
        a line moving its way** (step#7648).  A charge's card would otherwise
        list the year's refund from January until it came.  The search reaches
        it from any line, as it does every row.

        Args:
            scope: The pass's scope, for the calendar.
            review: The pass.
            line: The bank line the card is about.

        Returns:
            The :class:`MatchCandidates`.  :attr:`in_period` is empty when no
            period covers the posting day -- which the pass's own calendar
            split makes unreachable for a card, and is answered rather than
            raised so that a later reader cannot be surprised.
        """
        every = review.held_rows.offered_to(line)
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
