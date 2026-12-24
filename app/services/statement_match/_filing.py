"""What ONE import files by itself, for the lines it just recorded.

Ruling **R-GH**, plan step ``bank_import:X-ge``.  **It MOVES MONEY, and it is
the only door in the app that moves money without a press.**  What it files is
what a standing rule answers for, and a card's cash back.

**A card's cash back needs no rule** (step#1038, ruling#5675, Josh
2026-12-21: "A: at import").  A line the card's own statement calls cash back
is a redemption under the card's Cash back item whatever was answered
(:meth:`~._bars.CreationBars.redeems_cash_back`), so there is no answer left
for the owner to state and nothing for a tick to decide: the ruling is the
consent for a redemption, as the owner's rule is for a rule-filed line.  It is
filed under the narrowings below that hold a rule-filed deposit back
(:func:`_inflow_filings`), and a line one of them holds back waits on
Reconcile with its reason.

**Why it exists, in the developer's own words (2026-08-24):** "In a perfect
world the app would hold every real transaction the bank saw and automatically
assign it to the appropriate line item in the budget."  Ruling **R-FP** made
that unreachable *by ruling* rather than by limitation -- every act was a
proposal needing a tick, so Food Lion's fortieth swipe needed the same human
act as its first.  **R-GH splits consent by ACT CLASS**: creating a row from a
NEW bank swipe under a rule the owner stated is consented to once, when they
state the rule; modifying a row they made by hand -- re-date, re-price, settle,
group-match -- keeps its tick, which is :mod:`._accept`'s door and not this
one.

**What it acts on is the SCREEN's own creatable set, not a second derivation.**
:func:`~._reads.review_set` decides which lines a create control may be
rendered for, and every clause of that decision is a refusal this door would
otherwise have to restate: the pay calendar, finding **N-325**'s impossible
days, ruling **R-GJ**'s bars, and *no proposal explains this line*.  A rule
files a subset of that set and can never widen it, which is the property
:mod:`._rules` states for a placement one tier down.

**Three narrowings turn "the screen would offer this" into "a rule may file
it", and each is a measured hazard rather than caution.**

* **NEW swipe lines only** (**R-GI**).  A line is fresh to the import that
  FIRST sighted it (plan step ``bank_import:X-f6b-1``: derived from the
  sightings, ``_fresh_line_ids``), so no second column is needed.  It is also
  exactly right about the case that looks like an exception: a line's
  merchant is the earliest surviving sighting that names one (ruling
  **R-BI16**), so a line the first adapter could not name becomes rule-keyed
  at a LATER import while its first sighting stays the earlier one -- and it
  is not a new swipe, so it is not filed.  A re-import of an overlapping
  span records no fresh line and
  therefore files nothing, which is what makes this door idempotent for free.
* **The pass must have finished LOOKING** (:meth:`~._reads.ReviewSet
  .search_gap_for`, developer ruling 2026-08-26).  Membership of ``creatable``
  is a set defined by subtraction, and under a human tick the person reading
  the screen is the check.  There is no person here.
* **A destination this pass PROPOSES as a whole-row match is not open to a
  rule.**  Ruling **R-FZ(d)** ruled that where two TICKED items collide over
  one envelope the PROPOSAL wins, because it explains money the records already
  hold; auto-apply inverts the order -- it files at import and the proposal is
  ticked afterwards -- so the same rule has to be applied from the other side.
  Measured on the developer's own 378 recorded lines: **0** of the 80 lines a
  rule would file aim at an envelope a proposal names directly, and 33 aim at
  one holding a purchase a proposal names, which is the safe shape (two acts,
  neither naming both a parent and its own child).

**What it does NOT narrow, and both were ruled by the developer on measurement
(2026-08-26).**  A rule files into an envelope that has already CLOSED -- 33 of
those 80 lines, `$911.10`, against **0** into an envelope still open, because
the owner settles ahead of the bank -- which ruling **R-FX** already admits on
exactly the terms :func:`~._destinations.destinations_for` enforces: the row's
recorded figure IS its purchases, so a new one raises that cost by exactly the
figure the bank showed and carries the bank's own posting day.  And a *new
envelope* answer files too, minting the container, because the alternative
leaves the developer's single largest rule (Amazon, 26 lines, `$1,323.06`)
needing a manual act on every import until ``bank_import:X-f6c`` gives that
answer a template identity.

**It DERIVES and does not write.**  What it produces is the same
:class:`~._creations.PurchaseCreation` the review screen's own destination
select submits, and :func:`~._batch.apply_reviewed` is what performs them --
one door, one failure policy, one savepoint per item, one receipt shape.  The
consent is the batch's (:class:`~._batch.Consent`), so nothing here decides
what reaches ``filed_at_import``.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.extensions import db
from app.models.statement_import import BankStatementLine, StatementLineSighting
from app.models.statement_match import StatementMatch

from ._accepted_view import AcceptedGroup, accepted_groups
from ._bars import CreationBars, MerchantAnswers
from ._batch import Consent, ReviewedBatch, apply_reviewed
from ._creations import IncomeCreation, PurchaseCreation
from ._leftovers import RecordableInflow
from ._offers import BankLine
from ._outcome import BatchOutcome
from ._reads import ReviewSet, review_set
from ._rules import RuleAnswer, RuleView
from ._scope import ReviewScope


@dataclass(frozen=True)
class WithheldLine:
    """One line this pass would file and declined to, with the reason.

    **A bound that says nothing about what it dropped reads as a clean sweep**
    -- the sentence :class:`~._propose.ProposedMatches` and
    :class:`~._reads.ReviewBounds` are both built around, applied to the one
    surface where nobody is watching.  A receipt reading *"3 line(s) filed by
    your rules"* over a fourth the rules would have filed and did not tells the
    owner their rules ran when they partly did not.

    **It carries only lines a rule REACHES, and a card's cash back**
    (ruling#5675), which is filed with no rule.  A line whose merchant has no
    rule, or an *ask me every time* one, is not withheld -- it is unanswered,
    which is the exception queue's ordinary content and not a fact about this
    pass.

    Attributes:
        line: The bank's own record of the movement.
        reason: One sentence saying why the rule did not fire, written for the
            owner.  The pass's own words
            (:meth:`~._reads.ReviewSet.search_gap_for`) where the reason is a
            search bound, so the receipt and the screen cannot describe one
            limit two ways.
        said_once: What the receipt says after every such line and not on
            each, which is what to do where the line could be a row on another
            of the owner's accounts
            (:attr:`~._already_held.AlreadyHeld.said_once`).
    """

    line: BankLine
    reason: str
    said_once: "tuple[str, ...]" = ()


@dataclass(frozen=True)
class ImportFiling:
    """What one import's standing rules, and its card's cash back, came to.

    Attributes:
        outcome: What :func:`~._batch.apply_reviewed` did
            (:class:`~._outcome.BatchOutcome`) -- the applied items, the refused
            ones and every count the review screen's own receipt carries.  A
            pass with nothing to file still produces one, because *your rules
            filed nothing* and *your rules were not consulted* are different
            sentences and only the second is an absence.
        withheld: The lines a rule reaches, and the cash back, that this pass
            would not file, with the reason each (:class:`WithheldLine`).
        unavailable: Why the rules could not be consulted AT ALL, or ``None``
            when they were.  **The import still landed**, which is the whole
            point of it being a value: recording what the bank said does not
            depend on the budget being derivable, and a request that could not
            derive one has still recorded a statement correctly
            (:func:`~app.routes.accounts.statements.import_statement`).
    """

    outcome: BatchOutcome
    withheld: "tuple[WithheldLine, ...]"
    unavailable: "str | None" = None

    @classmethod
    def could_not_run(cls, reason: str) -> "ImportFiling":
        """Return the filing for an import whose rules could not be consulted.

        Args:
            reason: One sentence, written for the owner, saying what stopped
                them -- and it is the CALLER's sentence rather than an
                exception's, because the two states that reach here raise
                messages written for a developer.

        Returns:
            The :class:`ImportFiling`.
        """
        return cls(
            outcome=BatchOutcome.nothing(), withheld=(), unavailable=reason,
        )

    @property
    def filed_count(self) -> int:
        """Return how many lines this pass filed: by a rule, or as cash back.

        **EVERY count of a filed line, and each arrived the same way the
        second did.**  It read ``recorded_count`` alone until plan step
        ``bank_import:X-gj-2a``, which is purchases only
        (:attr:`~._outcome.BatchOutcome.deposited_count` is deliberately not
        folded into it), so a pass that filed nothing but deposits under ruling
        **R-HT(a)** would have reported filing NOTHING -- with the acts landed,
        the money moved and the receipt silent about all of it.  That is the
        under-report a bound-with-no-denominator makes, on the door nobody
        watches.

        Plan step ``bank_import:X-gj-2b-3`` split ``recorded_count`` again, by
        DIRECTION, and this sum had to learn the new one for the identical
        reason: a pass that filed nothing but merchant credits would have
        reported ZERO.  **A count assembled by NAMING its members is one member
        away from wrong every time a member is added** -- which is now three
        times on this one property -- and what caught it was a case asserting
        the whole outcome rather than the count alone.  The third is the
        card's cash back (step#1038), split out of ``deposited_count``: a card
        with no rule files its cash back and nothing else, which would
        otherwise report filing nothing.  The fourth is the card's own charges
        (step#1247), which a rule files and none of the first three counts.
        """
        return (
            self.outcome.recorded_count
            + self.outcome.refunded_count
            + self.outcome.deposited_count
            + self.outcome.redeemed_count
            + self.outcome.charged_count
        )

    @property
    def filed_total(self) -> Decimal:
        """Return what the bank moved on every line this pass filed, signed.

        Derived from the acts that LANDED rather than tallied beside them,
        which is the rule :attr:`~._outcome.BatchOutcome.moved_nothing` states
        one type over: two fields that must agree are two fields that can come
        to disagree.  In the BANK's own direction, so the receipt states the
        figure without inventing a second convention for it.

        **It is a NET and no longer always negative** (ruling **R-HT(a)**, plan
        step ``bank_import:X-gj-2a``).  This said *negative, because every line
        this door can file is money leaving --* :func:`~._create._load_line`
        *refuses an inflow*, which was true of a door that filed only
        purchases; it now also files deposits a standing INCOME rule answers
        for, and those are positive.  Plan step ``bank_import:X-gj-2b-2`` then
        took the second half of it as well: ``_load_line`` refuses an inflow
        only where NO container answer claims it, so the purchase arm files
        refunds and they are positive on the bank's convention too.  A
        one-import pass can therefore come to any sign, including exactly zero
        on a pass whose filed swipes and filed deposits happen to cancel: a
        receipt reading the figure must say what it is rather than assume it is
        spending.

        **Over everything the pass filed, the card's cash back included**,
        the figure beside :attr:`filed_count`; the receipt names its two parts
        apart (:attr:`rules_total`, :attr:`redeemed_total`).
        """
        return sum(
            (item.amount for item in self.outcome.applied),
            Decimal("0.00"),
        )

    @property
    def redeemed_total(self) -> Decimal:
        """Return what the card's cash back this pass recorded came to.

        Step#1038, ruling#5675.  Derived from the redemptions that LANDED
        (:attr:`~._outcome.BatchOutcome.redemptions`), the rule
        :attr:`filed_total` states.  Positive, the bank's own direction: a
        redemption is money the card paid in.
        """
        return sum(
            (item.amount for item in self.outcome.redemptions),
            Decimal("0.00"),
        )

    @property
    def rules_total(self) -> Decimal:
        """Return what the bank moved on the lines the owner's rules filed.

        :attr:`filed_total` less :attr:`redeemed_total`: everything the pass
        filed but the card's cash back, which no rule files (ruling#5675).
        **A difference of two sums over one set of applied acts**, so the
        three figures are one partition read once
        (:attr:`~._outcome.BatchOutcome.redemptions`) rather than a second
        spelling of which acts are cash back.  A net, of any sign, for the
        reason :attr:`filed_total` gives.
        """
        return self.filed_total - self.redeemed_total

    @property
    def says_nothing(self) -> bool:
        """Return whether this pass has nothing at all to report.

        The receipt's own question.  A pass that filed nothing, refused
        nothing and withheld nothing is one an ordinary re-import produces --
        it recorded no fresh line -- and a receipt sentence for it would be
        noise on every idempotent import the owner performs.

        **A pass that could not RUN always has something to report**, which is
        the one thing this must not collapse: *your rules found nothing to do*
        and *your rules were not consulted* look identical from every count,
        and only the second is a state the owner has to repair.
        """
        if self.unavailable is not None:
            return False
        return not (
            self.outcome.applied or self.outcome.refused or self.withheld
        )


#: How many acts filed at import the receipt lists.
#:
#: **The receipt is a DERIVATION over stored facts and not a flash**, which is
#: what makes it survive the reload that a flash cannot: ruling **R-GH** wants
#: every filed line itemised with the one-click undo **R-GG** built, and an
#: undo control is a form rather than a sentence -- flash messages ride in the
#: signed session cookie, where the review screen has already measured nine
#: batch sentences overflowing the 4 KB a browser stores.  So the list is a
#: bound one, newest first.
#:
#: 20 because it is a page section, and an account whose rules file weekly for
#: years would otherwise render thousands of rows.  The card SAYS the bound and
#: names the Reconcile tab that lists every act, which is what keeps the
#: truncation from hiding one: the imports table beside it said its bound too
#: (finding **N-330**) and still hid every import past it until step#1241
#: gave it pages.
RECEIPT_LIMIT: int = 20


def _fresh_line_ids(account_id: int, import_id: int) -> "frozenset[int]":
    """Return the ids of the lines *import_id* was the FIRST to sight.

    **The freshness fact is derived from the sightings** (plan step
    ``bank_import:X-f6b-1``): a line is fresh to an import when that
    import's sighting of it is the line's earliest
    (:meth:`~app.models.statement_import.StatementLineSighting
    .first_import_of_each_line`), which is the one spelling of *first* the
    receipt's *recorded* count reads too.  *It read the line's own
    ``import_id`` until that step*, when a line belonged to one import; a
    line another source had already shown is not this import's to file,
    because it was offered when it first appeared.

    Args:
        account_id: The account being imported into, which is the ONE statement
            of whose lines may be reached -- the same account clause
            :func:`~._resolve.load_lines` applies at the write door, asked here
            so a rule cannot even be offered another account's line.
        import_id: The import that just ran.

    Returns:
        The line ids, or empty for an import that sighted nothing first.
    """
    first = StatementLineSighting.first_import_of_each_line(account_id)
    rows = (
        db.session.query(first.c.line_id)
        .filter(first.c.import_id == import_id)
        .all()
    )
    return frozenset(row[0] for row in rows)


def import_filed_acts(
    owner_id: int, account_id: int, limit: int = RECEIPT_LIMIT,
) -> "list[AcceptedGroup]":
    """Return the acts an import performed with no press here, newest first.

    A standing rule's, and a card's cash back, which no rule files
    (step#1038, ruling#5675): both are stored ``filed_at_import``
    (:class:`~._batch.Consent`).

    **The receipt ruling R-GH asks for, derived rather than carried** (plan
    step ``bank_import:X-ge``).  What an import filed is stored -- the row, the
    match that names it, and ``filed_at_import`` saying no press performed it
    (**R-GT**) -- so the receipt is a READ, which is why it is still there
    after a reload, still there tomorrow, and identical whether the owner
    arrived from the import they just performed or from the menu.

    **It is the REGISTER's OWN value type**
    (:class:`~._accepted_view.AcceptedGroup`), narrowed.  That list already
    answers everything a receipt item needs -- what the bank showed, what an
    Undo would remove and what that is worth, and whether the act still holds
    -- from :func:`~._release.planned_removals`, which is the door's own
    derivation rather than a second estimate of it.  A receipt with its own
    value would be a second description of one act, and the figure on the undo
    control is exactly where the two must not differ.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account whose acts to read.
        limit: How many to return, newest first.  Bounded because this feeds a
            page section; the page states the bound.

    Returns:
        One :class:`~._accepted_view.AcceptedGroup` per act filed at an import,
        newest first.  Empty for an account no import has filed anything on.
    """
    ids = (
        db.session.query(StatementMatch.id)
        .filter(
            StatementMatch.account_id == account_id,
            StatementMatch.user_id == owner_id,
            StatementMatch.filed_at_import.is_(True),
        )
        .order_by(StatementMatch.created_at.desc(), StatementMatch.id.desc())
        .limit(limit)
        .all()
    )
    if not ids:
        return []
    return accepted_groups(owner_id, account_id, {row[0] for row in ids})


#: The answers whose placement is an act this door performs: a container for a
#: merchant's spending, or the card's own item its lines go under (step#1247,
#: ruling#6720; :meth:`~._placement.Placement.creation_for`), and a category
#: for its deposits (:meth:`~._placement.InflowPlacement.creation_for`).
#: *Never a purchase* bars and *ask me every time* places nothing, so neither
#: files or withholds anything.
_FILING_ANSWERS = frozenset({
    RuleAnswer.TEMPLATE, RuleAnswer.NEW_ENVELOPE, RuleAnswer.INCOME_CATEGORY,
    RuleAnswer.CARD_ITEM,
})


def _has_a_filing_rule(view: RuleView) -> bool:
    """Return whether this account carries any rule this door could ACT on.

    **The rule half of** :func:`file_new_swipes`' **pre-check, and it is exact
    for that half**: only :data:`_FILING_ANSWERS` produce an act, so an account
    with none of them files nothing and withholds nothing BY A RULE, whatever
    its statement holds.  What such an account can still file is its card's
    cash back (ruling#5675), which is the other half's question
    (:func:`_redeems_on_a_fresh_line`).

    **The income arm had to be added here as well as downstream, and forgetting
    it would have been a SILENT no-op** (plan step ``bank_import:X-gj-2a``).
    This short-circuit returns before the pass is derived at all, so an account
    whose only rules answer DEPOSITS would have skipped the whole derivation
    and filed nothing -- with no refusal, no withholding and no receipt line,
    because a door that returned early has nothing to report.  A test asserting
    the income arm files would have passed on an account that also held a
    spending rule and failed on one that did not, which is the shape that hides
    until a real owner has exactly the second.  The cash-back half is the same
    hazard a second time (step#1038), and its own case is a card holding no
    rule at all.

    **It reads the answers the pass is then derived from, not a second query
    of its own.**  It was a COUNT over ``merchant_rules`` until step#1038,
    argued as a different question from :func:`~._rules.rules_for`'s; the
    cash-back half needs the pass's :class:`~._bars.CreationBars`, which read
    the rules too, so :func:`file_new_swipes` reads the answers once and hands
    them to the pass, and a count beside them would be a second read of the
    same table in one request.

    Args:
        view: What the owner has said about this account's merchants, read
            once for the pass.

    Returns:
        Whether at least one rule on it names a template, a new envelope, an
        income category or one of the card's own items.
    """
    return any(rule.answer in _FILING_ANSWERS for rule in view.rules.values())


def _redeems_on_a_fresh_line(
    bars: CreationBars, fresh: "frozenset[int]",
) -> bool:
    """Return whether a line this import first recorded is its card's cash back.

    The cash-back half of :func:`file_new_swipes`' pre-check (step#1038,
    ruling#5675): a redemption is filed with no rule, so a card holding no rule
    at all still has work wherever one of its fresh lines redeems.  Asked
    through :meth:`~._bars.CreationBars.redeems_cash_back`, the one statement
    of which lines those are, so the pre-check and the pass cannot disagree
    about it.

    **It asks the MERCHANT, not the direction**, as
    :meth:`~._bars.CreationBars.redeems_cash_back` does: cash back the card
    took back is filed as cash back coming in is (task#5679).

    Args:
        bars: The pass's bars, from the answers it is then derived from.
        fresh: The ids of the lines this import was the first to record, all
            on the account being imported into (:func:`_fresh_line_ids`).

    Returns:
        Whether one of them is from a merchant the card calls cash back.
    """
    merchants = (
        db.session.query(BankStatementLine.merchant_id)
        .filter(BankStatementLine.id.in_(fresh))
        .distinct()
        .all()
    )
    return any(bars.redeems_cash_back(row[0]) for row in merchants)


def _rule_filings(
    review: ReviewSet, fresh: "frozenset[int]",
) -> "tuple[list[PurchaseCreation], list[WithheldLine]]":
    """Split the lines a rule reaches into what it files and what it withholds.

    Args:
        review: What this pass offers -- its creatable lines carry the
            placement a stated rule comes to for each
            (:class:`~._placement.Placement`).
        fresh: The ids of the lines this import was the first to record.

    Returns:
        ``(creations, withheld)`` in the order the pass lists its lines, which
        is ascending by posted day: the order the receipt reads down, and the
        order :class:`~._create.MintedEnvelopes` converges a new-envelope
        answer in, so the envelope a press mints belongs to the earliest line
        that reaches it.

    **It no longer DECIDES which of the two it is** (plan step
    ``bank_import:X-gf-3a``, finding **N-359**).  The verdict is on each line
    (:attr:`~._leftovers.CreatableLine.verdict`), derived once by the pass, so
    the sentence this receipt reports and the sentence the review screen prints
    beside the same line are the same value rather than two spellings of one
    rule.  What stays here is the one narrowing that belongs to this DOOR and
    to no screen: ruling **R-GI**'s *new swipe lines only*.
    """
    creations: "list[PurchaseCreation]" = []
    withheld: "list[WithheldLine]" = []
    for item in review.creatable:
        if item.line.line_id not in fresh:
            continue
        # A rule that names no container REACHES nothing: the owner has said
        # nothing, or said *ask me every time*, or said *never a purchase* --
        # which is a BAR that keeps the line out of ``creatable`` entirely
        # (ruling **R-GJ**).  None of the three is this pass withholding
        # anything, so none of them is reported as one, and none of them has a
        # verdict.
        verdict = item.verdict
        if verdict is None:
            continue
        if verdict.withheld is not None:
            withheld.append(WithheldLine(
                line=item.line, reason=verdict.withheld,
                said_once=verdict.said_once,
            ))
            continue
        creations.append(verdict.creation)
    return creations, withheld


#: How a withheld deposit's sentence opens where the owner's rule would have
#: filed it.
_A_RULE_SAYS = "Your rule says this is income"

#: How a withheld redemption's sentence opens (step#1038, ruling#5675): no rule
#: is asked of one, so the sentence names what is.
_THE_CARD_SAYS = "This card's statement calls this cash back"


def _held_back(
    inflow: RecordableInflow, review: ReviewSet, says: str,
) -> "WithheldLine | None":
    """Return *inflow* held back by one of the door's guards, or ``None``.

    The guards every inflow filed with no press answers to, whether a rule
    files it or it is the card's cash back (ruling#5675: "under the same three
    guards a rule-filed line gets"), stated once for both.  Asked in this
    order:

    * **The DOOR's own refusals**: a day the calendar does not reach and a day
      that has not happened yet are reasons no answer can lift, and the pass
      has already composed the sentence for each
      (:attr:`~._leftovers.RecordableInflow.withheld`).
    * **The pass did not finish LOOKING**, which is ruling **R-GH**'s own
      narrowing and the one :func:`~._verdict.ruled` asks FIRST on the outflow
      side: a line nothing finished searching for has not been shown to
      collide with anything.
    * **The books may ALREADY HOLD this money**
      (:attr:`~._leftovers.RecordableInflow.already_held`).  Under a human tick
      the card renders that warning and the person decides.  **There is no
      person here**, so this withholds wherever the card would have warned.

    **Neither of the last two can stand in for the other, and assuming one
    could is what made the omission a MONEY defect** (adversarial code review
    2026-08-31, which measured a deposit filed with no press that the pass had
    declined to conclude about).  The gap says a search did not finish and
    names no row, so a row the pass could not price is one the double-count
    guard never sees; the second names rows, and says nothing of the ones the
    pass could not price.  A door holding one of them holds neither's whole
    property.

    Args:
        inflow: The fresh deposit or redemption this pass would file.
        review: The pass, whose search gaps the second guard reads.
        says: How the sentence opens: what would have filed the line
            (:data:`_A_RULE_SAYS` or :data:`_THE_CARD_SAYS`).

    Returns:
        The line with its one sentence for the owner, or ``None`` where every
        guard clears it.
    """
    if inflow.withheld is not None:
        return WithheldLine(line=inflow.line, reason=inflow.withheld)
    gap = review.search_gap_for(inflow.line)
    if gap is not None:
        return WithheldLine(
            line=inflow.line,
            reason=(
                f"{says}, and this pass did not finish looking for a row you "
                f"already hold that could be the same money: {gap}.  It is "
                f"left for you to check."
            ),
        )
    held = inflow.already_held
    if held is not None:
        # **The CLAUSE is the value's own** (plan step
        # ``bank_import:X-gj-2b``): the refund half composes the same
        # withholding, and a second spelling of it here drifted at once --
        # this printed a bare ``Decimal`` where the card beside it printed
        # ``$2,473.38``.  The ADVICE is the value's too, so the receipt and
        # the screen send the owner to the same place.
        return WithheldLine(
            line=inflow.line,
            reason=(
                f"{says}, and {held.why_it_could_double_count}.  "
                f"{held.check_first}"
            ),
            said_once=held.said_once,
        )
    return None


def _inflow_filings(
    review: ReviewSet, fresh: "frozenset[int]",
) -> "tuple[list[IncomeCreation], list[WithheldLine]]":
    """Split the fresh DEPOSITS this pass would file into what it files and holds.

    Ruling **R-HT(a)**, plan step ``bank_import:X-gj-2a``, and ruling#5675.
    :func:`_rule_filings`' twin for the other direction, restated here against
    the facts an inflow has rather than shared, because the outflow half reads
    a :class:`~._placement.Placement` and this reads a
    :class:`~._placement.InflowPlacement` and they are different types for a
    reason (one names a container, the other a classification).

    **Two arms decide WHETHER a deposit would be filed, and one helper says
    whether it is** (:func:`_held_back`):

    * **A redemption, or one the card took back** (step#1038, ruling#5675,
      task#5679): a line the card's statement
      calls cash back (:attr:`~._leftovers.RecordableInflow.redeemed_under`)
      is recorded under the card's Cash back item whatever was answered, so
      no placement is read for one and no rule is needed.
    * **A deposit a rule answers** (ruling **R-HT(a)**): its placement names
      the income category the owner stated, or says why it cannot be used.

    Args:
        review: What this pass offers, whose recordable inflows carry the
            placement a stated rule comes to for each, or the item a
            redemption is recorded under.
        fresh: The ids of the lines this import was the first to record.

    Returns:
        ``(incomes, withheld)`` in the order the pass lists its lines.
    """
    incomes: "list[IncomeCreation]" = []
    withheld: "list[WithheldLine]" = []
    for inflow in review.recordable_inflows:
        line_id = inflow.line.line_id
        if line_id not in fresh:
            continue
        if inflow.redeemed_under is not None:
            says, creation = _THE_CARD_SAYS, IncomeCreation(line_id=line_id)
        else:
            placement = inflow.placement
            # No placement is the owner having said nothing about this
            # merchant, or giving an answer that names no income category:
            # neither is this pass withholding anything.  A placement that
            # cannot be used (a category they have since archived) is, which
            # is why only it carries a reason.
            if placement is None:
                continue
            if placement.unresolved_reason is not None:
                withheld.append(WithheldLine(
                    line=inflow.line, reason=placement.unresolved_reason,
                ))
                continue
            says, creation = _A_RULE_SAYS, placement.creation_for(line_id)
        held_back = _held_back(inflow, review, says)
        if held_back is not None:
            withheld.append(held_back)
        elif creation is not None:
            incomes.append(creation)
    return incomes, withheld


def file_new_swipes(scope: ReviewScope, import_id: int) -> ImportFiling:
    """File the lines *import_id* recorded that a rule answers for, and cash back.

    Ruling **R-GH**, plan step ``bank_import:X-ge``.  **It MOVES MONEY**: every
    line it files becomes a row the app did not have, dated the day the bank
    posted it: a purchase or a deposit where the owner's own rule names it,
    and a redemption under the card's Cash back item where the card's
    statement calls a line cash back (step#1038, ruling#5675).

    Does NOT commit -- the route owns the unit of work, exactly as
    :func:`~._batch.apply_reviewed` beneath it does.  So an import whose filing
    dies outside a designed refusal records no line either, which is what makes
    the receipt's account of what happened true rather than reassuring.

    **The SCOPE is the route's, for the reason** :func:`~._batch.apply_reviewed`
    **states**: only a route builds a read pass.  It is derived AFTER the
    import has staged its lines, because a pass derived before them cannot see
    the swipes this door exists to file.

    **Its two setup failures are deliberately NOT caught here.**
    ``ReviewScope.build`` raises ``PayCalendarError`` when the owner has
    paydays and no resolvable cadence, and ``BaselineMissingError`` when no
    scenario can price a row; both fail the whole request loud, which rolls the
    import back with it.  That is the right answer rather than a gap: in either
    state every money surface in the app is already unreachable, ruling
    **R-BW** has an application-level handler that renders the repair page for
    the second, and recording a statement is IDEMPOTENT -- so the owner fixes
    the calendar and imports the same file again at no cost.  Catching them
    would trade a loud, repairable failure for a silently half-run import.

    Args:
        scope: The pass's derived offer set (:class:`~._scope.ReviewScope`),
            built by the route after the import staged its lines.
        import_id: The import that JUST RAN, and the caller's contract is
            that it did.  Ruling **R-GI** reaches NEW swipe lines only, and an
            id is a number any caller can supply: handing this an OLDER
            import's id would file lines that have been sitting in the
            exception queue since, which is the backfill that ruling forbids.
            **Taking the ``ImportOutcome`` instead would make that structural
            and CANNOT be done** -- ``statement_import`` imports this package
            (``_reads`` and ``_undo`` take ``removals_by_match``), so the edge
            back is a cycle, which is the same wall
            :mod:`._vocabulary` documents for the source adapter's own
            knowledge.  Named by adversarial security review 2026-08-26; the
            one caller is the import route, which passes the outcome it has
            just received.
            Its account is *scope*'s: an import belongs to one account
            (``statement_imports.account_id``, and every sighting of a line
            is keyed to its import's account and its line's) and so does a
            pass,
            and taking the account from the SCOPE is what stops one door's
            import being filed against another door's account -- a foreign
            ``import_id`` yields no line at all rather than a foreign one.

    Returns:
        The :class:`ImportFiling`.
    """
    # **TWO short-circuits, before the pass is derived at all, and neither
    # skips a line the pass would file or withhold.**  A re-import of an
    # overlapping span records no fresh line, so it returns before anything
    # else is read.  Past that, the pass has work only where a rule places
    # something (:func:`_has_a_filing_rule`, exact for that half) or a fresh
    # line is the card's cash back, which ruling#5675 files with no rule
    # (:func:`_redeems_on_a_fresh_line`).  It is worth naming rather
    # than leaving to the general path because that derivation is not free on
    # the WRITE door: measured on the developer's own account 2026-08-26,
    # ``ReviewScope.build`` plus ``review_set`` is 0.59-0.75 s and 202
    # queries.  **The second half of that reason has been retired**: it read
    # "and the accepted-matches half of it grows with every act the account
    # accumulates", which plan step ``bank_import:X-gf-2`` made false by
    # taking the accepted acts out of ``review_set`` altogether.  What survives
    # is the candidate derivation, which grows with the account's ROWS and is
    # the bulk of that figure.
    #
    # **The answers both halves read are the pass's own, read once and handed
    # to it** (step#1038): the cash-back half asks the pass's
    # :class:`~._bars.CreationBars`, and reading them here and again inside
    # ``review_set`` would be two reads of one table in one request.  Reading
    # them costs a few small indexed reads (``MerchantAnswers.build``, 2.54 ms
    # on the developer's Checking, measured 2026-09-05 and recorded at
    # :func:`~._bars.is_a_holding_state`), on an import that has fresh lines.
    fresh = _fresh_line_ids(scope.account_id, import_id)
    if not fresh:
        return ImportFiling(outcome=BatchOutcome.nothing(), withheld=())
    answers = MerchantAnswers.build(scope.accounts, scope.filed)
    if not (
        _has_a_filing_rule(answers.view)
        or _redeems_on_a_fresh_line(answers.bars, fresh)
    ):
        return ImportFiling(outcome=BatchOutcome.nothing(), withheld=())
    review = review_set(scope, answers)
    creations, withheld = _rule_filings(review, fresh)
    incomes, inflow_withheld = _inflow_filings(review, fresh)
    outcome = apply_reviewed(
        ReviewedBatch(
            matches=(),
            creations=tuple(creations),
            # **A rule FILES a deposit since plan step
            # ``bank_import:X-gj-2a``** (ruling **R-HT(a)**), where this was an
            # empty tuple whose comment read *a merchant answer says where that
            # merchant's SPENDING goes, so there is no answer it could hold
            # that means record this money coming in*.  That was true of a
            # four-member answer set; R-HT(a) added the member that means
            # exactly that.  ``__post_init__`` no longer refuses it, and the
            # MATCH tuple above stays empty because R-HT(b)'s group rule
            # modifies rows the owner made and so keeps its tick.
            incomes=tuple(incomes),
            # **A rule makes no TRANSFER** (step#5047): no ``RuleAnswer``
            # member says a line is money moved to another account, and
            # ``__post_init__`` refuses a rule pass carrying one.
            transfers=(),
            # **A rule may not SKIP, and the refusal is the STORE's rather
            # than R-GH's** (plan step ``bank_import:X-gj-4b``).  R-GH would
            # permit one on its own terms -- a skip creates a decision and
            # modifies no row the owner made by hand -- but
            # ``budget.statement_line_skips`` has no ``filed_at_import``
            # column, so nothing could record that an import did it and three
            # surfaces would then state something false.  ``__post_init__``
            # refuses the batch that contradicts this, and the whole argument
            # is there.  It is also moot today: ruling **bank_import:R-JH**
            # holds that *never a purchase* states no disposition, so no
            # ``RuleAnswer`` member means skip and there is nothing for this
            # tuple to hold.
            skips=(),
            # **A rule is the consent** (**R-GH**), which is what
            # ``ReviewedBatch.__post_init__`` holds the empty match tuple above
            # to: the acts a rule may not perform are exactly the acts that
            # reach ``accept_match``.  For a redemption the consent is
            # ruling#5675's, and the act is the same class (``Consent``).
            consent=Consent.STANDING,
        ),
        scope,
        review,
    )
    # **ONE withheld list over both directions, in the order the pass lists
    # its lines**: the receipt reads down the page and an owner does not think
    # in directions, so a deposit a rule held back and a swipe a rule held back
    # are one section rather than two.
    return ImportFiling(
        outcome=outcome, withheld=tuple(withheld + inflow_withheld),
    )
