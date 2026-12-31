"""What the Reconcile page's INBOX shows: unmatched lines, proposals, and what agrees.

*It said "the review screen" until plan step ``bank_import:X-gi-3``.  That
screen went at ``bank_import:X-gi-2`` and this step deleted its model; what
this module produces is the pass, and :func:`~._reconcile.reconcile_page` is
its principal reader.*

Read-only, and separate from :mod:`._accept` for the reason every package here
splits that way: the write door and the reader answer different questions, and
a reader living inside the door is a reader nobody can call without one.

**It reports three things a bound would otherwise hide**, because a screen that
lists what it could explain and says nothing about what it could not reads as
a clean sweep:

* lines that predate the owner's pay calendar, which nothing can ever match --
  130 of the developer's own 378 lines, and listing them beside genuine
  failures would bury the ones worth acting on;
* days too crowded to search for groups, as the SEARCH reports them
  (:attr:`~._propose.ProposedMatches.crowded_days`);
* matches whose rows no longer carry the day the bank stated, which is what a
  later hand edit produces and what makes a match re-reviewable rather than
  quietly stale -- reported by :mod:`._accepted_view`, which the two SETTLED
  TABS render, since plan step ``bank_import:X-gf-2`` took accepted acts off
  this pass entirely (ruling **bank_import:R-GX**).  *That said "on the
  REGISTER" until ``bank_import:X-gi-3`` deleted it.*

Services-boundary discipline: reads only, plain data in, frozen dataclasses
out, no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ._aiming import aimed
from ._claims import unexplained
from ._destinations import current_destinations
from ._offers import (
    BankLine,
    CandidateRow,
    MatchProposal,
    as_bank_line,
)
from ._already_held import (
    AlreadyHeld,
    HeldRow,
    HeldRows,
    already_held,
)
from ._bars import BarredLine, CreationBar, MerchantAnswers
from ._cash_back_lines import PageMatches, propose_for_the_page
from ._container import MintedEnvelopes
from ._creations import IncomeCreation, PurchaseCreation
from ._gaps import ReviewBounds, search_gap
from ._homes import EnvelopeHome, IncomeHome, RedemptionHome
from ._leftovers import CreatableLine, Leftovers, RecordableInflow, leftovers
from ._scope import ReviewScope
from ._section import MerchantSection
from ._transfer_ends import TransferEnds
from ._undisposed import HoldingTest, inbox_partition
from ._verdict import ruled


@dataclass(frozen=True)
class CardSubject:
    """One bank line the Reconcile page renders a card for, and what claims it.

    Plan step ``bank_import:X-gj-1b``.  **Two fields and not two lookups**,
    because a caller that asked for the line and then asked separately whether
    a proposal claims it could get half an answer: the line resolved and the
    proposal missed, which is the state that renders a proposed card's rows as
    ordinary candidates and lets an untick look like a hand-built group.

    Attributes:
        line: The :class:`~._offers.BankLine` the card is about.
        proposal: The :class:`~._offers.MatchProposal` whose acceptance this
            card offers, or ``None`` for a line no tier paired -- an outflow
            the create door would take, a deposit, or a parked payment.
    """

    line: "BankLine"
    proposal: "MatchProposal | None"


@dataclass(frozen=True)
class ReviewSet:  # pylint: disable=too-many-instance-attributes
    """Everything the review screen needs, in one value.

    Pylint: too-many-instance-attributes (13/7) -- **thirteen because the
    screen renders thirteen distinct things**, not because the value wants
    splitting.  Nine are cards the owner reads and acts in;
    :attr:`declined_lines` annotates two of them; and
    :attr:`answers` is neither -- it is a pass-level fact about MERCHANTS,
    carried here because the question it answers is asked of every CARD and
    cannot be answered from any of the lists (its own entry below argues the
    placement).  :attr:`transfer_ends` is the twelfth, a pass-level fact
    about the owner's ACCOUNTS asked of every card for the same reason
    (task#5274 of step#5047), and :attr:`if_turned_down` the thirteenth
    (step#7759).  *This said NINE over eight cards, and was already wrong by
    one at plan step ``bank_import:X-gj-4c``, which added :attr:`add_shut`
    without re-counting; ``X-gj-4b`` added the eleventh.*  Re-counted off the
    field block rather than incremented, which is the discipline
    :class:`~._leftovers.Leftovers` states for its own count and this file did
    not keep.  Named by adversarial review 2026-09-04.  It was TEN until
    plan step ``bank_import:X-gf-2`` took the accepted matches off this screen
    (ruling **bank_import:R-GX**): they are not a decision anyone is making,
    and folding them cost this pass a valuation of all 221 acts on the
    developer's own account to render a panel he was not reading.

    **``bank_import:X-gf-3a`` did NOT make it ten.**  A first version added a
    ``rule_verdicts`` map keyed by line id; adversarial design review
    2026-08-27 pointed out that a per-LINE fact belongs on the per-line value,
    where :attr:`~._leftovers.CreatableLine.placement` and
    :attr:`~._leftovers.RecordableInflow.withheld` already are -- which also
    deleted the map, its accessor, and a ``field(default_factory=dict)`` whose
    default meant *not asked yet* in a value whose own docstring forbade that
    reading.

    The obvious way to satisfy the limit is to fold ``declined_lines``
    back into :attr:`bounds`, where it lived until plan step
    ``bank_import:X-f6d-3`` -- and that is exactly what the step measured to be
    wrong, because a bound reported in a panel names no line and cannot be
    acted on.  The other obvious way is to fold :attr:`parked` back into
    :attr:`creatable` and let a Jinja condition withhold the control, and that
    is what ruling **R-GJ** exists because of: a sentence saying *nothing here
    records it* sat over a working select for as long as those two were one
    list.  ``AcceptedMatch`` carries the same disable for the same reason, and
    its docstring says what dropping a field to meet a limit costs: the receipt
    said *"Nothing moved."* over a rewritten figure.

    Attributes:
        proposals: What the app believes goes with what, best first.
        unmatched: Bank lines inside the pay calendar that no proposal
            explains, ascending by day.
        held_rows: The app's OWN rows that no accepted match claims, each with
            the line a proposal here names it for
            (:class:`~._already_held.HeldRows`): every one that RECORDS money
            moving, whatever its day (**ruling#4889**), and each PLAN of a
            paycheck a recorded line is near
            (:func:`~._reach.paychecks_in_reach`).  Beside them, in a field
            no matcher reads, the same of the owner's OTHER accounts
            (:attr:`~._already_held.HeldRows.on_other_accounts`, step#5197).
            The ones no proposal
            names either (:attr:`~._already_held.HeldRows.unexplained`) are
            ruling **R-FP**'s other side,
            and the more valuable half for a budget: a row the bank never
            showed *and would have shown separately* is a payment the records
            claim happened and the bank did not make.  **That qualifier was
            missing until plan step ``bank_import:X-gc``**, which withdrew the
            claim per row, never the row, for a CC payback, whose money left
            inside one payment to the card; the withdrawal went with its last
            subject at step#1034's task#5717 (finding#5716), as an envelope
            holding purchases is never a candidate (ruling **R-BAL81**).  They
            are
            :class:`~._subjects.CandidateRow` values rather than a type of their
            own; a second record carrying the same five fields was reported by
            pylint's cross-file ``duplicate-code`` and was exactly rule 13's
            speculative shape.
        creatable: The unmatched lines that may become a PURCHASE, each with
            the budget lines it could become one against
            (:class:`CreatableLine`).  A SUBSET
            of ``unmatched`` rather than a partition of it, and deliberately:
            the same line is offered to the hand-build form as something to
            GROUP and to the create door as something to RECORD, because those
            are different acts on the same fact and the owner is the one who
            knows which it is.  **INFLOWS ARE PRESENT, and which ones is
            :func:`~._bars.line_pipeline`'s answer rather than the sign's**
            (ruling **bank_import:R-II**, plan step
            ``bank_import:X-gj-2b-2``).  This held only outflows while
            the database refused a negative purchase and
            the create door refused every inflow by sign; it refuses only one of
            nothing now, so a merchant credit IS a purchase the table
            can hold -- a NEGATIVE one, against the container that merchant's
            rule names -- and the inflows here are exactly the ones a container
            answer claims, and on a credit card one no answer does
            (ruling#5048).  Every other inflow is in
            :attr:`recordable_inflows`.  **A line that ruling R-GJ bars is not
            here** -- it is in :attr:`parked` or :attr:`add_shut` -- so
            this list is exactly the lines a create control may be rendered
            for, and the screen cannot render one for a line the door would
            refuse.  *That was one list until plan step
            ``bank_import:X-gj-4c``*, and both halves are still out of this
            one: which of the two a barred line is in decides where it
            RENDERS, never whether the create door would take it.
        parked: The unmatched lines a source files as paying an account the
            owner holds, IN BOTH DIRECTIONS (it said OUTFLOW until plan step
            ``bank_import:X-gj-2b-3``; see :attr:`~._leftovers.Leftovers.parked`,
            which this is assigned from verbatim), with
            the reason each may not become a purchase
            (:class:`~._bars.BarredLine`, ruling **R-GJ**).  They are still in
            ``unmatched``, so the group-match arm the ruling leaves open is
            reached exactly as it was.

            **It held BOTH of ruling R-GJ's arms until plan step
            ``bank_import:X-gj-4c``** -- a merchant the owner answered *never a
            purchase* and a merchant a source files as an account payment --
            and ruling **bank_import:R-JH** separated them, because only the
            second is a disposition.  A line carrying BOTH bars is here, since
            the money did move between two of the owner's accounts whatever
            else they said about it.
        add_shut: The unmatched lines no create door takes and the owner can
            still finish (:class:`~._bars.BarredLine`).  **Inbox work, and
            that is the whole of the ruling** (**bank_import:R-JH**, plan step
            ``bank_import:X-gj-4c``) for the ones barred ONLY by the owner's
            own *never a purchase* answer: it shuts the ADD door and claims
            nothing about what the line IS, since a paycheck is not a purchase
            either -- so these are rendered under *Nothing suggested* keeping
            MATCH, rather than filed as though the owner had disposed of them.
            **And, on a credit card, the payments made TO the card** (
            task#5052, ruling#5048), which wait on being matched to
            the transfer that made them.  A SUBSET of ``unmatched`` like the
            two lists above it.
        recordable_inflows: The unmatched INFLOW lines, and cash back a card
            took back (task#5679), each with the period
            that would hold it (:class:`RecordableInflow`, ruling **bank_import:R-GW**).
            The mirror of ``creatable`` on the direction that had no door at
            all until plan step ``bank_import:X-gf-1``: no inflow could be a
            purchase then, and a match needs an app
            row on the other side -- which left `$58.87` of the developer's own
            deposits, in eight lines, with no act the screen could offer.
            Like ``creatable`` this is a SUBSET of ``unmatched`` and not a
            partition: the same deposit is offered here as something to RECORD
            and in the hand-build form as something to MATCH, because those are
            different acts on one fact.  **An inflow CAN be barred out of it, and
            that is a behaviour change plan step ``bank_import:X-gj-2b-3``
            states rather than leaves to be discovered.**  This read *nothing
            is barred out of it: neither arm has anything that could be true of
            money arriving* -- the argument ``bf500943`` measured FALSE for
            ``PAYS_AN_ACCOUNT_YOU_HOLD``, which is a claim about the MERCHANT.
            A credit from a card-payment merchant that ALSO carries a stored
            spending answer routes to PURCHASE, meets
            :func:`~._bars.reject_barred_line`, and is PARKED -- so it reaches
            neither this list nor a create control, and the hand-build match is
            its only act.  **That is the intended outcome** (recording it as
            income is the double count against the card transfer ruling
            **R-GJ** exists to stop), and the sentence *the owner has an act
            for it either way* was false of exactly that line.  What leaves
            this list WITHOUT being barred is a deposit a container answer
            claims: it is a refund, it is in ``creatable``, and that is a
            routing decision.
        merchants: The queue's rule control
            (:class:`~._section.MerchantSection`) -- the merchants this pass
            has an unexplained outflow for and the owner has NEVER answered
            about, which is a decision they owe.  **It counts EVERY list a
            line can land in**, because a merchant a source files as an account
            payment is barred for want of an answer and this is the control
            that gives one.  :attr:`add_shut` is not one of them: a line there
            is answered for already, or is a payment to this card or one
            returned, which no answer files.  An ANSWERED merchant is on the merchants
            list instead (rulings **bank_import:R-GX** and **R-IC**).
        bounds: What this pass did NOT look at (:class:`ReviewBounds`).
        answers: What the owner has said about this account's merchants, and
            which of them may not become purchases
            (:class:`~._bars.MerchantAnswers`), as this pass read them.  The
            two ADD doors file by it, so what a card said a line would be
            filed under and what the door files it under are one read
            (:class:`~._adding.AddPass`).  **It is the only fact here that is
            about every card rather than about one of the lists**, and that is
            why it is on the pass instead of a field on a line value: ruling
            **bank_import:R-JI** shuts SKIP for the merchants a source files as
            paying another account, and the lines
            it has to shut it for include the ones a tier PROPOSED a match for,
            which are in :attr:`proposals` and in none of the barred lists.
            :func:`~._cards._offers` is the one reader, and this is the one
            statement of the argument it points at.
            **The obvious narrower spelling is wrong**:
            :attr:`~._bars.BarredLine.also_pays_an_account` answers this for
            the two BARRED lists only, and a line a tier has proposed a match
            for never meets :meth:`~._bars.CreationBars.bar_for` at all.
            **Both populations it was widened for are live.**  The argument
            for reaching past the barred lists was that a line a tier PROPOSED
            a match for is in :attr:`proposals` and in neither of them.  An
            OUTFLOW from such a merchant could not be proposed from plan step
            ``bank_import:X-gm`` (ruling **R-HQ**) until task#5273, and since
            then is proposed its side of a transfer into a card or a loan
            (:func:`~._undisposed.inbox_partition`, ruling#5257, ruling#5793).
            An INFLOW from one always could: a deposit no container answer
            claims routes to INCOME
            (:func:`~._bars.line_pipeline`), so it is not a holding state, it
            is in the inbox, and it reaches this pass as a
            :class:`~._leftovers.RecordableInflow` rather than a
            :class:`~._bars.BarredLine`.  :attr:`~._bars.BarredLine
            .also_pays_an_account` cannot answer for such a line AT ALL, which
            is why the narrower spelling is still wrong and this value is still
            the one :func:`~._cards._offers` asks.  It is also the DOOR's own
            reading (:func:`~._vocabulary.filed_merchants`, read once per
            pass), so a card builder added later shuts the verb by asking the
            question :func:`~._skipping.skip_line` asks rather than by
            remembering a list.  Shutting the verb anywhere but on this set
            renders a control the door refuses, which is ruling **R-GJ**'s
            `$7,412.94` shape one verb over.
            *An earlier draft of this paragraph cited :mod:`._bars`' seven Van
            Loan lines as the populated case and that was the WRONG SET* --
            that module records four of them as already MATCHED and three as
            falling before the pay calendar opens, and a matched line is out of
            the pass altogether.  Named by adversarial review 2026-09-04.
            **A line naming NO merchant is never shut**, and that is
            :meth:`~._bars.CreationBars.bar_for`'s own totality rather than a
            guard restated by a reader:
            :func:`~._vocabulary.filed_merchants` filters
            ``merchant_id.isnot(None)``, so ``None`` is absent from every set
            and falls through to the same answer a branch for it would give.
            The DOOR asks the same question the same way.
            **No default**, for :attr:`~._bars.BarredLine.also_pays_an_account`'s
            own reason: an empty set means *nothing is barred*, which is the
            value that reads as safe and would open a verb the door refuses.
        transfer_ends: Which of the owner's accounts a TRANSFER from this
            statement's lines may name, and where the verb is shut for money
            leaving this account or for a line's own day
            (:class:`~._transfer_ends.TransferEnds`): read once for every
            card's pane.
        if_turned_down: What each line a proposal names could be recorded as
            were that proposal turned down (:class:`~._leftovers.Leftovers`,
            step#7759).  **Apart from the lists above, and that is what keeps
            the import's filing off it**: a standing rule files what
            :attr:`creatable` and :attr:`recordable_inflows` hold, and a
            suggested line is its owner's to answer.  No rule is asked what it
            comes to for one, so none here carries a verdict.
        declined_lines: WHAT THIS PASS CONSIDERED and would not conclude
            about, by line id, in the words of the tier that declined
            (:attr:`~._propose.ProposedMatches.declined_lines`).  It carried
            only the near tier's CONTEST until plan step
            ``bank_import:X-ge-1``; it now carries every rejection a tier makes
            after admitting the figure, because a bound a tier applies and does
            not report is one nothing can see.

            **It rides on the SET rather than in the bounds panel** (plan step
            ``bank_import:X-f6d-3``).  It was a count under *What this page did
            not look at*, which named no line -- so the owner was told that
            somewhere among a hundred lines one had a near candidate, with no
            way to find it.  The act it should prompt belongs to ONE line and
            is offered in two cards: build this one by hand, rather than record
            it a second time from the create arm, which is exactly the
            duplicate **N-335** measures.  The screen asks membership per line;
            the count is ``len`` and nothing needs it.
    """

    proposals: "tuple[MatchProposal, ...]"
    unmatched: "tuple[BankLine, ...]"
    held_rows: HeldRows
    creatable: "tuple[CreatableLine, ...]"
    parked: "tuple[BarredLine, ...]"
    add_shut: "tuple[BarredLine, ...]"
    recordable_inflows: "tuple[RecordableInflow, ...]"
    merchants: MerchantSection
    bounds: ReviewBounds
    answers: MerchantAnswers
    transfer_ends: TransferEnds
    if_turned_down: Leftovers
    declined_lines: "dict[int, str]" = field(default_factory=dict)

    def card_subject(self, line_id: int) -> "CardSubject | None":
        """Return the line this pass renders a card for, and what claims it.

        Plan step ``bank_import:X-gj-1b``.  **The Reconcile page's own
        membership question, asked of the pass that drew the cards.**  A route
        serving one card's fragment has to answer *is this line one I rendered
        a card for* -- and answering it with :attr:`unmatched` alone is wrong
        by construction, because :func:`_unexplained` takes every proposal's
        line OUT of that list before it exists.  Measured 2026-08-30 on a
        restored production clone: **137 of the 137** cards the developer's
        account proposes resolve to nothing in :attr:`unmatched`, so every one
        of their MATCH panes answered 404 and its spinner never resolved.

        **It is a membership test and never a second ownership check**, which
        is the distinction the retired workbench's own preselection drew: the
        pass is already scoped to one owner's one
        account, so a line it does not hold has no card here whatever the
        reason.  What the measurement above shows is the hazard in that --
        a 404 from the URL map, a 404 from ownership and a 404 from asking the
        WRONG SET are indistinguishable to everything except a reader
        ([[feedback_a_moved_door_disarms_its_ownership_control]] one surface
        over) -- so the set lives here beside the two lists it is the union
        of, rather than being spelled again by each caller.

        Args:
            line_id: The bank line the card is about, already an ``int``.

        Returns:
            Its :class:`CardSubject`, or ``None`` where this pass renders no
            card for that line -- someone else's line, one another match has
            already claimed, or one outside the pay calendar.
        """
        for line in self.unmatched:
            if line.line_id == line_id:
                return CardSubject(line=line, proposal=None)
        for proposal in self.proposals:
            if proposal.line.line_id == line_id:
                return CardSubject(line=proposal.line, proposal=proposal)
        return None

    def creatable_line(self, line_id: int) -> "CreatableLine | None":
        """Return the line this pass would let ADD file as a purchase, if it is one.

        Args:
            line_id: The bank line a card is about.

        Returns:
            Its :class:`~._leftovers.CreatableLine`, or ``None`` where this
            pass has none for it: the line is a deposit, is barred or is
            already answered.  **One with a suggestion of its own is as it
            would be were that turned down**; whether it was is the door's
            question (:func:`~._adding.reject_suggested_line`).
        """
        return next(
            (
                item for item in (*self.creatable, *self.if_turned_down.creatable)
                if item.line.line_id == line_id
            ),
            None,
        )

    def _inflow(self, line_id: int) -> "RecordableInflow | None":
        """Return the line this pass would let ADD record as money in, if it is one.

        Args:
            line_id: The bank line a card is about.

        Returns:
            Its :class:`~._leftovers.RecordableInflow`, for a suggested line as
            :meth:`creatable_line` says; ``None`` where it is no such line.
        """
        return next(
            (
                inflow for inflow in (
                    *self.recordable_inflows,
                    *self.if_turned_down.recordable_inflows,
                )
                if inflow.line.line_id == line_id
            ),
            None,
        )

    def aimed(self, creation: PurchaseCreation) -> PurchaseCreation:
        """Return a purchase's ADD naming where it goes now (:func:`~._aiming.aimed`).

        Args:
            creation: The ADD, as submitted.

        Returns:
            The same, with what its destination has become for one; as
            submitted where this pass lets ADD file no purchase for its line.
        """
        item = self.creatable_line(creation.line_id)
        if item is None:
            return creation
        return aimed(creation, item, self.answers.accounts)

    def held_on_add(
        self, line_id: int, creation: "PurchaseCreation | None",
    ) -> "AlreadyHeld | None":
        """Return what a card's ADD tab says the books may hold its line as.

        As its form stands: where the owner has picked an envelope, the rows
        that one adds (:meth:`held_if_added`); where they have picked none, the
        rows the card was drawn with.

        Args:
            line_id: The bank line the card is about.
            creation: Where its ADD tab would file it, or ``None``.

        Returns:
            The :class:`~._already_held.AlreadyHeld`, or ``None`` where no row
            could be this line, or where ADD records nothing for it.
        """
        if creation is not None:
            return self.held_if_added(creation)
        item = self.creatable_line(line_id) or self._inflow(line_id)
        return None if item is None else item.already_held

    def transfers_named_to(self, line: BankLine) -> "tuple[CandidateRow, ...]":
        """Return the transfers *line*'s own sentence says to match it to.

        *Match the transfer that paid this card*, which one kind of card says:
        a payment made TO this account (ruling#5048).  The sentence is written
        by whether there is one (:func:`~._cards.add_shut_card`) and MATCH
        opens with each (:func:`~._named_rows.named_rows`), so it cannot name
        a row its list leaves out.

        Args:
            line: The bank line the card is about.

        Returns:
            The rows (:meth:`~._already_held.HeldRows.transfers_to_match`).
            Empty for a line that is no such payment.
        """
        if any(
            barred.line.line_id == line.line_id
            and barred.barred_by is CreationBar.PAYS_THIS_ACCOUNT
            for barred in self.add_shut
        ):
            return self.held_rows.transfers_to_match(line)
        return ()

    def held_if_added(
        self, creation: "PurchaseCreation | IncomeCreation",
        minted: "MintedEnvelopes | None" = None,
    ) -> "AlreadyHeld | None":
        """Return what the books may already hold a line as, filed where it says.

        :attr:`~._leftovers.CreatableLine.already_held` searches the envelope
        the merchant's rule names.  The owner may file the line in another, and
        a purchase already in THAT one could be this line just as well
        (ruling#5151), so it is searched beside the rule's.  A deposit is filed
        in no envelope, so what its card was drawn with is the whole answer.

        **A new envelope can be an old one by the time this line is added.**  An
        earlier line of the same press filed under that name and category has
        settled which envelope it is, one the owner made themselves included,
        and this line will join it (:class:`~._container.MintedEnvelopes`).

        Args:
            creation: The line, and what the owner would add it as.
            minted: What the press adding this line has settled so far, or
                ``None`` where nothing is being pressed.

        Returns:
            The :class:`~._already_held.AlreadyHeld`, or ``None`` where no row
            could be this line, or where this pass would not let ADD record the
            line that way at all.
        """
        if isinstance(creation, IncomeCreation):
            inflow = self._inflow(creation.line_id)
            return None if inflow is None else inflow.already_held
        item = self.creatable_line(creation.line_id)
        if item is None:
            return None
        creation = self.aimed(creation)
        return already_held(
            self.held_rows, item.line,
            EnvelopeHome(envelopes={
                **_rule_envelope(item), **self._picked_envelope(item, creation),
                **({} if minted is None else self._settled_envelopes(
                    item, creation, minted,
                )),
            }),
        )

    def _settled_envelopes(
        self, item: CreatableLine, creation: PurchaseCreation,
        minted: "MintedEnvelopes",
    ) -> "dict[int, str]":
        """Return the envelopes a press has settled that one line asks for as new.

        Two answers can ask for one: the owner's, for this line, and the
        merchant's rule, which names the envelope from the first line filed
        under it on (:func:`~._naming.name_the_filed_definition`).

        Args:
            item: The line.
            creation: Where the owner would put it.
            minted: What the press has settled so far.

        Returns:
            ``{definition id: its name}``.
        """
        rule = self.answers.view.rules.get(item.line.merchant_id)
        asked_for = (
            creation.new_envelope, None if rule is None else rule.new_envelope,
        )
        settled = {}
        for wanted in asked_for:
            definition = (
                None if wanted is None else minted.definition_for(wanted)
            )
            if definition is not None:
                settled[definition] = wanted.name
        return settled

    def _picked_envelope(
        self, item: CreatableLine, creation: PurchaseCreation,
    ) -> "dict[int, str]":
        """Return the envelope the owner picked for one line, as a home names it.

        One of the card's own items is such a home too (step#1247): a charge
        the owner wrote down by hand is under it.

        Args:
            item: The line.
            creation: Where the owner would put it.

        Returns:
            ``{definition id: its name}``.  Empty for a new envelope and for an
            item no charge has made, which hold nothing yet, and for one this
            pass does not offer, which the door refuses by name.
        """
        if creation.card_item is not None:
            choice = self.answers.view.item_choices.get(creation.card_item)
            return {} if choice is None else choice.as_home
        if creation.template_id is not None:
            return {
                template_id: name for template_id, name in self.merchants.templates
                if template_id == creation.template_id
            }
        return {
            destination.template_id: destination.name
            for destination in item.destinations
            if destination.transaction_id == creation.transaction_id
        }

    def search_gap_for(self, line: BankLine) -> "str | None":
        """Return why this pass cannot say *line* has no counterpart, or ``None``.

        The screen's spelling of :func:`~._gaps.search_gap`, which holds the
        derivation and the whole argument for it.  It moved out of this class
        at plan step ``bank_import:X-gf-3a`` so the rule verdict could ask the
        same question of the same pass without importing this value -- and one
        spelling is the point of the move rather than a side effect of it: the
        sentence the screen prints beside a line and the sentence ruling
        **R-GH**'s automatic door withholds on are the same sentence.

        Args:
            line: The bank line, which must be one this pass considered.
                **THREE surfaces take it off three different lists**, and the
                claim that "every caller takes it off :attr:`creatable`" was
                already false when it was written: the queue's OUTFLOW rows
                read it off :attr:`creatable`, the hand-build form off
                :attr:`unmatched` (which is the only one an inflow used to
                reach), and since ruling **bank_import:R-GW** its INFLOW
                rows off :attr:`recordable_inflows`.  What every caller does share is
                that the line was in THIS pass, which is what makes
                :attr:`declined_lines` answerable for it.

        Returns:
            One sentence naming the gap, or ``None`` when this pass searched
            exhaustively for a counterpart to *line* and found none.
        """
        gap = search_gap(line, self.declined_lines, self.bounds)
        return None if gap is None else gap.said


def _held_rows(
    offerable: "list[CandidateRow]", page: PageMatches, scope: ReviewScope,
) -> HeldRows:
    """Return the app's own rows that a line of this account could be, unmatched.

    The ones no proposal names are ruling **R-FP**'s other side, and the more
    valuable half for a budget: a row the bank never showed, and would have
    shown as a line of its own, is a payment the records claim happened and the
    bank did not make.  The ones a proposal names are kept beside them, each
    with the line it is suggested for, because a suggestion the owner has not
    accepted can have taken another line's own row (ruling#5151).

    **A row that RECORDS money moving is in on any day** (ruling#4889, Josh
    2026-12-19)**; a PLAN where a recorded line is near a paycheck of its days**
    (:func:`~._reach.paychecks_in_reach`; ruling#7803, Josh 2026-12-30, and a
    Decision on step#5198).  The MATCH pane offers this list and the
    double-count safeguard searches it, and an owner may have written a charge
    down on a later day than the bank's.  Bounded by the statement's own days,
    a ``$50.00`` purchase dated two days after the newest line was in neither,
    so the merchant's rule filed the bank's ``$54.12`` beside it and the
    envelope held ``$104.12`` for one purchase; and pay planned for the next
    paycheck was in neither when it landed the day before.  How near a row
    must be to one LINE is each reader's own test, so nothing here decides
    that a plan is or is not the line's money.

    **This answers "did any line explain it", never "should the bank have shown
    it separately"**, and conflating the two is what plan step
    ``bank_import:X-gc`` corrected on the screen rather than here: a CC
    payback's money left inside one payment to the card, so the screen
    withdrew the inference for it per row and kept it in this list, the
    hand-build form's row-picker, where withdrawing MEMBERSHIP would have
    closed ruling **R-GJ**'s only remaining arm.  The paybacks are gone
    (ruling#5552) and the withdrawal with them (step#1034's task#5717,
    finding#5716): an envelope's money leaves inside its purchases, and
    one holding any is not a candidate at all (ruling **R-BAL81**).

    **A plan is measured by the days its money could move on**
    (:attr:`~._subjects.CandidateRow.expected_window`): the PAYCHECK it is
    budgeted in, which is the whole of what a plan says about it, and for a
    tax return's the year it is filed in (step#7648), so a refund that comes
    in February is in the list its March row is matched from.  Using "undated
    is always in" put every forward projection on the account into the list:
    712 rows on the developer's own, most of them dated months ahead, which no
    line could be (found by adversarial review 2026-08-17).

    Args:
        offerable: The candidate rows no accepted match has claimed.
        page: What this pass proposes, each proposal naming one line, and what
            the search found for a cash-back line and may not suggest.
        scope: The pass, for the ids of the paychecks the recorded lines are
            near (:attr:`~._scope.ReviewScope.paychecks_in_reach`) and for
            the rows on the owner's other accounts, which are read with that
            bound and that narrowing already applied
            (:attr:`~._scope.ReviewScope.other_accounts`).  Every row that is
            a plan names its paycheck: the constructors decline one whose
            paycheck the calendar lacks.

    Returns:
        The :class:`~._already_held.HeldRows`, in the candidate order.
    """
    in_reach = scope.paychecks_in_reach
    suggested_for = {
        (row.kind, row.row_id): proposal.line
        for proposal in page.matches.proposals for row in proposal.rows
    }
    return HeldRows(
        rows=tuple(
            HeldRow(
                row=row,
                suggested_for=suggested_for.get((row.kind, row.row_id)),
            )
            for row in offerable
            if row.records_money_moved or any(
                paycheck.period_id in in_reach
                for paycheck in scope.calendar.overlapping(*row.expected_window)
            )
        ),
        on_other_accounts=scope.other_accounts.rows,
        account_name=scope.accounts.statement_name,
        cash_back=page.cash_back,
        turned_away=page.turned_away,
    )


def _unexplained(
    bank_lines: "list[BankLine]", proposals: "tuple[MatchProposal, ...]",
) -> "list[BankLine]":
    """Return the lines no proposal in this pass accounts for.

    Args:
        bank_lines: Every line inside the calendar that no act has answered --
            neither an accepted match nor a recorded SKIP (plan step
            ``bank_import:X-gj-4a``).  *It said "no accepted match already
            explains" until that step, which is one of two answers rather
            than the only one.*
        proposals: What this pass proposes.

    Returns:
        The leftovers, in the order given.
    """
    explained = {proposal.line.line_id for proposal in proposals}
    return [line for line in bank_lines if line.line_id not in explained]


def _rule_envelope(item: CreatableLine) -> "dict[int, str]":
    """Return the envelope the merchant's rule files one line in.

    Args:
        item: The line, carrying the placement its merchant's rule comes to.

    Returns:
        ``{definition id: its name}``, or empty where no rule names one
        (:attr:`~._placement.Placement.definition_id`).
    """
    placement = item.placement
    named = None if placement is None else placement.definition_id
    return {} if named is None else {named: placement.home_name}


def _already_held_by_line(
    creatable: "tuple[CreatableLine, ...]", held_rows: HeldRows,
) -> "dict[int, AlreadyHeld]":
    """Return what the books may already hold each creatable line as.

    A charge and a refund are asked one question: each would be a purchase, so
    each is searched for in the envelope the merchant's rule files it in
    (ruling#5151).

    Args:
        creatable: This pass's creatable lines.
        held_rows: The rows no accepted match claims, derived once by the
            caller.

    Returns:
        ``{line_id: AlreadyHeld}``, holding only the lines that have an answer
        -- absent means nothing to check, which is what
        :func:`~._verdict.ruled` reads a missing key as.
    """
    held_by_line = {}
    for item in creatable:
        held = already_held(
            held_rows, item.line, EnvelopeHome(envelopes=_rule_envelope(item)),
        )
        if held is not None:
            held_by_line[item.line.line_id] = held
    return held_by_line


def _inflows_with_what_is_held(
    inflows: "tuple[RecordableInflow, ...]", held_rows: HeldRows,
) -> "tuple[RecordableInflow, ...]":
    """Return the deposits, each carrying what the books may already hold it as.

    The deposit half of :func:`_already_held_by_line`, set on the value for the
    reason :attr:`~._leftovers.CreatableLine.already_held` is: the card and the
    automatic filing read one derivation.

    Args:
        inflows: This pass's recordable deposits.
        held_rows: The rows no accepted match claims.

    Returns:
        The same deposits, in the same order.  A rule that names an archived
        category names none here, because recording the deposit would file it
        under none (:func:`~._income.record_income_from_line`).
    """
    return tuple(
        replace(inflow, already_held=already_held(
            held_rows, inflow.line,
            RedemptionHome(cash_back=held_rows.cash_back)
            if inflow.redeemed_under is not None
            else IncomeHome(
                category_id=(
                    None if inflow.placement is None
                    else inflow.placement.category_id
                ),
            ),
        ))
        for inflow in inflows
    )


def _with_what_is_held(parts: Leftovers, held_rows: HeldRows) -> Leftovers:
    """Return the suggested lines' own leftovers, each carrying what is held for it.

    Args:
        parts: What each could be recorded as.
        held_rows: The rows no accepted match claims.

    Returns:
        The same, with :attr:`~._leftovers.CreatableLine.already_held` and its
        deposit twin set as an unmatched line's are.
    """
    held_by_line = _already_held_by_line(parts.creatable, held_rows)
    return replace(
        parts,
        creatable=tuple(
            replace(item, already_held=held_by_line.get(item.line.line_id))
            for item in parts.creatable
        ),
        recordable_inflows=_inflows_with_what_is_held(
            parts.recordable_inflows, held_rows,
        ),
    )


def review_set(
    scope: ReviewScope, answers: "MerchantAnswers | None" = None,
) -> ReviewSet:
    """Return everything the review screen shows for one account.

    ONE assembly, so the proposals, the leftovers and the bounds are all
    derived from the same read of the same account inside one request -- a
    screen whose "unmatched" list came from a second pass could disagree with
    its own proposals.

    **The SCOPE is a parameter since plan step ``bank_import:X-f6a-3c-2``**, so
    the screen and the doors it posts to derive an account once between them
    rather than once each.  This reader built its own until then, and the batch
    door's response re-renders this same set: two derivations of 827 priced rows
    in one request, at 3.593 s apiece.

    Args:
        scope: The pass's derived offer set (:class:`~._scope.ReviewScope`).
        answers: What the owner has said about this account's merchants, where
            the caller read it for *scope*'s account in this same transaction
            and has written nothing since: the import's filing
            (:func:`~._filing.file_new_swipes`), which asks it whether there is
            work before deriving the pass (step#1038).  ``None`` to read it
            here, which every page and door does: the comment below says why a
            pass reads its own.  The shape :meth:`~._bars.CreationBars.build`
            takes its rules in, for its reason: one request that has the
            answers must not ask for them twice.

    Returns:
        Its :class:`ReviewSet`.
    """
    account_id = scope.account_id
    opens = scope.calendar.opening_bound()
    # **The two DAY bounds, applied in sequence and stated once**
    # (:func:`~._gaps.bounded_lines`, plan step **balance:X-f3c-2b-2b**).  They
    # are different facts with different remedies -- the owner's pay schedule
    # and this ACCOUNT's opening -- and they overlap on real data, so the order
    # they are applied in decides whether their counts add up.
    # **What the owner has SAID, read ONCE for the whole pass** (plan step
    # ``bank_import:X-gm``).  It is read HERE rather than on the scope for the
    # reason :func:`~._leftovers.leftovers` states -- a pass can restate a
    # rule, and this screen is re-rendered after the door that does -- and it
    # is read here rather than THERE because the membership walk below needs
    # the same answers at the same instant.  Two reads of ``merchant_rules`` in
    # one request is this project's DRY violation, and the walk and the split
    # answering from two instants could park a line under an answer this pass
    # had just replaced.  A caller that has already read them for this pass
    # hands them in, for the same reason (step#1038).
    if answers is None:
        answers = MerchantAnswers.build(scope.accounts, scope.filed)
    # **What a line already EXPLAINS is read HERE, not carried in the scope.**
    # The doors re-read it per act, and this screen is rendered after them inside
    # the same request, so a reader taking it off the scope would list rows the
    # batch had just matched.
    offerable = unexplained(scope.candidates.rows)
    # **ONE statement of what the inbox IS**, which the grid's badge counts and
    # this pass is built from (:func:`~._undisposed.inbox_partition`).  It
    # applies both day bounds and proposes each holding state its side of a
    # transfer into a card or a loan (ruling#5793), parking the ones with
    # none, so the proposer below is given exactly the lines that are TASKS --
    # ruling **bank_import:R-HQ** made structural rather than restated per
    # surface (task#5273 for the payment lines).
    lines = inbox_partition(
        account_id, opens, scope.books_start,
        HoldingTest(rules=answers.view.rules, bars=answers.bars),
        lambda: [row for row in offerable if row.transfer_id is not None],
    )
    bank_lines = [as_bank_line(line) for line in lines.asking]
    page = propose_for_the_page(
        lines.suggestions, bank_lines, offerable, scope,
    )
    proposals = page.matches.proposals
    # **The parked lines rejoin here and nowhere earlier.**  They are still
    # ``unmatched`` -- no proposal explains them, and the hand-built group
    # match ruling **R-GJ** leaves open is reached off this list, as is the
    # MATCH pane's own membership test (:meth:`ReviewSet.card_subject`) -- but
    # they were offered only the sides of a transfer into a card or a loan,
    # which is the half that changed.
    # Sorted back into the pass's documented order rather than appended, so a
    # surface rendering this list still reads oldest first.
    unmatched = sorted(
        _unexplained(bank_lines, proposals)
        + [as_bank_line(line) for line in lines.parked],
        key=lambda line: (line.posted_on, line.line_id),
    )
    destinations = current_destinations(scope.destinations)
    parts = leftovers(scope, unmatched, destinations, answers)
    bounds = ReviewBounds(
        calendar_opens=opens,
        before_calendar_count=len(lines.before_calendar),
        before_calendar_last_day=(
            max(line.posted_on for line in lines.before_calendar)
            if lines.before_calendar else None
        ),
        # **The days the SEARCH skipped, published by the search** (finding
        # **N-322**).  This reader re-derived them over every candidate until
        # plan step X-f6a-3c-2, while ``propose`` searches only the rows no
        # one-to-one proposal claimed -- a superset, so the screen could name a
        # day too crowded to search that had been searched.
        crowded_days=page.matches.crowded_days,
        unpriceable_count=len(scope.candidates.unpriceable),
        unpriceable_elsewhere_count=scope.other_accounts.unpriceable_count,
        books=lines.books,
    )
    # **ONE derivation, read three times below** -- by the set's own field and
    # by the double-count answer in each direction.  Asking the producer once
    # per line is the redundant-producer-call shape this package treats as a
    # DRY violation rather than a cost.
    held_rows = _held_rows(offerable, page, scope)
    return ReviewSet(
        proposals=proposals,
        unmatched=tuple(unmatched),
        answers=answers,
        held_rows=held_rows,
        # **What the owner's own rules came to for this pass** (finding
        # **N-359**), attached to the LINES rather than derived inside ruling
        # **R-GH**'s door, so that the door and this screen read ONE verdict --
        # and one SENTENCE, composed where the decision is.
        creatable=ruled(
            parts.creatable, proposals, page.matches.declined_lines, bounds,
            _already_held_by_line(parts.creatable, held_rows),
        ),
        parked=parts.parked,
        add_shut=parts.add_shut,
        recordable_inflows=_inflows_with_what_is_held(
            parts.recordable_inflows, held_rows,
        ),
        merchants=parts.merchants,
        bounds=bounds,
        # **Every line the pass draws a card for**, the two lists
        # :meth:`ReviewSet.card_subject` searches: the day refusals are keyed
        # by line, and a suggested payment line is in no list but its
        # proposal (``InboxPartition.asking`` leaves it out).
        transfer_ends=TransferEnds.of(scope, (
            *unmatched,
            *(proposal.line for proposal in proposals),
        )),
        if_turned_down=_with_what_is_held(
            leftovers(
                scope, [proposal.line for proposal in proposals],
                destinations, answers,
            ),
            held_rows,
        ),
        # **The near tier's own bound, published by the pass that applied it**,
        # for the reason the crowded days beside it are: a reader re-deriving
        # it would be scoring a different population.  It sits on the SET
        # rather than in ``bounds`` because the screen renders it against the
        # LINE it concerns rather than in the panel of things this page did not
        # look at (plan step ``bank_import:X-f6d-3``).
        declined_lines=page.matches.declined_lines,
    )
