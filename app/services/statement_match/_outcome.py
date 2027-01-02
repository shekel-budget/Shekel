"""What a reviewed pass did, as the value it hands back.

:func:`~._batch.apply_reviewed` applies every act of one press or one import and answers with
a :class:`BatchOutcome`: each act that landed (:class:`AppliedItem`), each that was refused with
the service's own sentence (:class:`RefusedItem`), and how many of each kind.  An import's
summary is written from it, and so is the log's record of every pass.  The Reconcile page
prints none of it but a refusal: an answered line says what it became in Done (step#7759,
ruling#7757).

:class:`Tally` is the running count :mod:`._batch`'s arms write, which is frozen into the
outcome once every arm has run.  Nothing in the pass reads either back.

Services-boundary discipline (``CLAUDE.md`` Architecture): frozen dataclasses
out, no Flask import, no query -- every figure on these values arrived on
what a door returned.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class FiledMerchant:
    """The merchant an act filed spending FOR, as the door read it under the lock.

    **One value and not two fields**: the id keys a standing rule and the name is what
    *Always put La Cocina there?* prints, and either without the other means nothing.  Both are
    the bank line's own, read by the create door off the row it holds LOCKED, so the merchant
    the page offers a rule for is the one the door filed under (finding **BI-495**).

    Attributes:
        merchant_id: The ``budget.merchants`` row, which is what a standing
            rule is keyed on.
        name: What the source calls it, for the offer's sentence.
    """

    merchant_id: int
    name: str


@dataclass(frozen=True)
class AppliedItem:
    """One act that landed.

    Attributes:
        line_ids: The bank lines the act explains, which is how a caller says which
            submitted item an outcome belongs to.
        amount: What the BANK moved on the lines this act explains, signed on the bank's own
            convention: negative for money leaving.  Stated because a creation's own figure is
            the PURCHASE's, which is signed the other way, so a field that took each door's
            sign would total two directions at once.
        merchant: The :class:`FiledMerchant` this act filed SPENDING for, or ``None``.  Only
            the create arm sets it: a match explains lines it does not file for, income and a
            transfer state nothing about a store, a skip names nobody, and a purchase whose
            line names no merchant has nobody to answer for.  The offer of a standing rule is
            a filter over it (:func:`~._offered_rules.always_offers`).
        cash_back_item: For an act that recorded a card's cash back, the name of the card's
            Cash back item it was recorded under, as the income door stated it
            (:attr:`~._creations.FiledUnder.cash_back_item`); ``None`` for every other act
            (step#1038).  How many redemptions there were and what they came to are a filter
            over it (:attr:`BatchOutcome.redemptions`), so the two cannot disagree.
        charge_item: For an act that recorded a card's own charge, or that charge given back,
            the name of the item it is under, the card's Interest or its Fees (step#1247,
            ruling#6720); ``None`` for every other act.
        charged_bill: For an act that added the line to a bill already Paid, the bill's name
            (step#8039); ``None`` for every other act.
    """

    line_ids: "tuple[int, ...]"
    amount: Decimal
    merchant: "FiledMerchant | None" = None
    cash_back_item: "str | None" = None
    charge_item: "str | None" = None
    charged_bill: "str | None" = None


@dataclass(frozen=True)
class RefusedItem:
    """One act that was refused, and why.

    **The sentence is the SERVICE's, verbatim.**  Every refusal in this package
    is written for the person who submitted the form and ends by saying nothing
    was changed; re-wording them here would put a second voice on a money
    screen, and summarising them would lose the figures that make one
    actionable -- the payroll gap names its own difference to the cent.

    Attributes:
        line_ids: The bank lines the refused act named, as a correlation key
            for the reason :class:`AppliedItem` gives.
        reason: The service's own sentence.  It names the act's own figures --
            which is what makes a refusal actionable, and why it is quoted
            rather than summarised.
    """

    line_ids: "tuple[int, ...]"
    reason: str


@dataclass(frozen=True)
class BatchOutcome:  # pylint: disable=too-many-instance-attributes
    """What a whole reviewed pass did.

    Pylint: too-many-instance-attributes (16/7) -- one count for each kind of act, because the
    log's record of a pass and an import's summary say each kind in words that are false of
    the others.

    Attributes:
        applied: The acts that landed, in the order they were applied.
        refused: The acts that were refused, in the same order.  **A refusal is an ordinary
            outcome here, not an error**: one bad item cannot cost the others, so a batch
            reporting refusals has still done everything it could.
        settled_count: How many rows the pass marked as having happened.
        corrected_count: How many settled rows had a day moved onto the bank's.
        redated_count: How many purchases had their PURCHASE day corrected (ruling **R-FW**).
        repriced_count: How many rows had their FIGURE moved onto the bank's
            (:attr:`~._accept.AcceptedMatch.repriced_count`).
        recorded_count: How many bank lines became a CHARGE the app did not have: a purchase
            the bank took money for.
        refunded_count: How many became a REFUND against a budget line, lowering what that
            line has cost (ruling **bank_import:R-II**).
        envelopes_created: How many budget lines the pass created to hold a charge or a
            refund.
        deposited_count: How many lines of money COMING IN became an income row that is no
            redemption (ruling **bank_import:R-GW**).
        uncategorized_count: How many of :attr:`deposited_count` are filed under no category,
            which the owner still has to act on (task#5678).
        residual_count: How many matched GROUPS had their difference recorded as an ordinary
            uncategorized row (ruling **R-FN**).
        residual_total: What those differences come to, signed and netted.  Beside the count
            and not instead of it: seven payroll deposits at `+$0.05` and one refund at
            `-$0.35` net to `$0.00`.
        skipped_count: How many bank lines the owner recorded as explained by NOTHING (ruling
            **bank_import:R-JG**).  It counts what was WRITTEN: a repeat press finds the
            decision standing and writes nothing.
        already_skipped_count: How many skips this pass found standing, and wrote nothing for
            (:attr:`~._skipping.SkippedLine.was_already_skipped`): a stale or duplicated tab,
            or two submits of one page.
        transferred_count: How many bank lines became a TRANSFER the app did not have, made
            and settled on the bank's day (step#5047).
    """

    applied: "tuple[AppliedItem, ...]"
    refused: "tuple[RefusedItem, ...]"
    settled_count: int
    corrected_count: int
    redated_count: int
    repriced_count: int
    recorded_count: int
    refunded_count: int
    envelopes_created: int
    deposited_count: int
    uncategorized_count: int
    residual_count: int
    residual_total: Decimal
    skipped_count: int
    already_skipped_count: int
    transferred_count: int

    @classmethod
    def nothing(cls) -> "BatchOutcome":
        """Return the outcome of a pass that performed no act at all.

        **Not the same as a pass that was never run**, which is why it is a
        value rather than a ``None`` its callers branch on: a rule pass over an
        import that recorded no fresh line HAS run and found nothing to do, and
        an import whose rules could not be consulted has not
        (:class:`~._filing.ImportFiling`).  Both hold one of these; only the
        second carries a reason beside it.
        """
        return cls(
            applied=(), refused=(),
            settled_count=0, corrected_count=0, redated_count=0,
            repriced_count=0, recorded_count=0, refunded_count=0,
            envelopes_created=0,
            deposited_count=0, uncategorized_count=0,
            residual_count=0, residual_total=Decimal("0.00"),
            skipped_count=0, already_skipped_count=0,
            transferred_count=0,
        )

    @property
    def applied_count(self) -> int:
        """Return how many acts landed."""
        return len(self.applied)

    @property
    def refused_count(self) -> int:
        """Return how many acts were refused."""
        return len(self.refused)

    @property
    def redemptions(self) -> "tuple[AppliedItem, ...]":
        """Return the acts that recorded a card's cash back, in applied order.

        The one filter every reading of the cash back goes through
        (step#1038): :attr:`redeemed_count`, :attr:`cash_back_item` and the
        import's figure for it
        (:attr:`~._filing.ImportFiling.redeemed_total`).  Read off the items
        rather than tallied beside them, because each item already says
        whether it is one (:attr:`AppliedItem.cash_back_item`), and a count
        kept beside the items would be a second home for that fact.
        """
        return tuple(
            item for item in self.applied if item.cash_back_item is not None
        )

    @property
    def redeemed_count(self) -> int:
        """Return how many bank lines were recorded as the card's cash back.

        Redemptions, and any the card took back (task#5679), whose items'
        amounts are below zero.
        Step#1038, ruling#5675.  **Its own count beside**
        :attr:`deposited_count` **and never folded into it**: the income
        door records both, and *recorded as money that arrived and your
        records did not hold* is false of an entry under the card's Cash back
        item, which is the defect that count's own docstring names.  Derived
        from :attr:`redemptions`, as :attr:`applied_count` is from
        :attr:`applied`.
        """
        return len(self.redemptions)

    @property
    def cash_back_item(self) -> "str | None":
        """Return the name of the item this pass's redemptions were recorded under.

        **One item for the whole pass**: a pass is over one account (its
        :class:`~._scope.ReviewScope`), every redemption on it is an entry under
        that card's one Cash back item
        (``uq_card_items_card_account_id_kind_id``), and the item cannot be
        renamed inside the request that records them -- so every redemption
        here names the same item, and the first one's is the pass's.

        Returns:
            The Cash back item's name as the income door stated it, or
            ``None`` for a pass that recorded no cash back.
        """
        first = next(iter(self.redemptions), None)
        return None if first is None else first.cash_back_item

    @property
    def charged_under(self) -> "tuple[tuple[str, int], ...]":
        """Return the card's items this pass recorded charges under, each with how many.

        step#1247, ruling#6720.  **Their own count, in none of**
        :attr:`recorded_count`, :attr:`refunded_count` **and**
        :attr:`envelopes_created`: the create door records these beside a
        purchase and a refund, and *recorded as a purchase your records did
        not have* is false of interest, as *budget line(s) created to hold
        them* is of the row an item places.  Read off the applied items
        (:attr:`AppliedItem.charge_item`), for :attr:`redemptions`' reason.

        Returns:
            ``(the item's name, its count)``, in the order each was first
            recorded under.  A charge given back counts with the charges: both
            are lines under the item.
        """
        counts: "dict[str, int]" = {}
        for item in self.applied:
            if item.charge_item is not None:
                counts[item.charge_item] = counts.get(item.charge_item, 0) + 1
        return tuple(counts.items())

    @property
    def charged_count(self) -> int:
        """Return how many bank lines were recorded as the card's own charges.

        The sum of :attr:`charged_under`: its interest, its fees, and either
        one given back.
        """
        return sum(count for _, count in self.charged_under)

    @property
    def bill_charges(self) -> "tuple[AppliedItem, ...]":
        """Return the acts that added a charge to a bill already Paid, in applied order.

        Step#8039.  Read off the applied items, for :attr:`redemptions`' reason.
        """
        return tuple(item for item in self.applied if item.charged_bill is not None)

    @property
    def bill_charge_count(self) -> int:
        """Return how many bank lines became another charge of a bill already Paid.

        In no other count: it is no purchase, and the bill was Paid before.
        """
        return len(self.bill_charges)


@dataclass
class Tally:  # pylint: disable=too-many-instance-attributes
    """The running count one pass builds.

    Pylint: too-many-instance-attributes (15/7) -- it accumulates exactly
    the counters :class:`BatchOutcome` publishes, so it carries that
    class's disable for that class's reason.

    Mutable, because it IS the loop's accumulator (:mod:`._batch`'s arms and its
    ``_run`` write it); what leaves that pass is the frozen :class:`BatchOutcome`
    built from it.
    """

    applied: list
    refused: list
    settled: int = 0
    corrected: int = 0
    redated: int = 0
    repriced: int = 0
    recorded: int = 0
    refunded: int = 0
    envelopes: int = 0
    deposited: int = 0
    uncategorized: int = 0
    residuals: int = 0
    residual_total: Decimal = Decimal("0.00")
    skipped: int = 0
    already_skipped: int = 0
    transferred: int = 0
