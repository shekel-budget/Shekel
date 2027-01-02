"""What a standing rule comes to for one line, and what the screen says.

Plan step ``bank_import:X-gf-3a``, finding **N-359**.  :mod:`._placement`
answers *where does this merchant's money go* for one line; :mod:`._filing` is
the door that files it without a press; and this answers the question BETWEEN
them, which neither owned: *would this pass file this line under that rule, and
if not, why not*.

**It exists because that verdict had exactly one reader and no surface.**
``_rule_filings`` decided it inside the import request and reported it on
:class:`~._filing.ImportFiling`, whose only rendering is the import's FLASH.  The
review screen then re-rendered the same lines and could say nothing about it --
so a line the owner's own rule was supposed to have handled sat in the queue
looking like one nobody had answered for.  The screen could not restate the
rule either: a second spelling of *would this have filed* is a second place for
it to be wrong, on the one door in the app that moves money with no press.  So
the verdict is derived ONCE, here, and both read it (finding **N-359**).

**The SENTENCE the screen prints is derived here too, whole**, and that is not
convenience.  A first version of this step set two facts in Jinja and picked
between them with ``{% if %}``/``{% elif %}`` -- the shape
:attr:`~._bars.BarredLine.reason` and :attr:`~._leftovers.RecordableInflow
.withheld` exist to refuse, stated in as many words in the very template it was
written into: *a template restating a partition is a second place for it to be
wrong*.  Found by adversarial design review 2026-08-27.

**Four reasons withhold a filing, and they are not the same kind of fact.**

* **The pass did not finish LOOKING** (:func:`~._gaps.search_gap`, developer
  ruling 2026-08-26).  Membership of :attr:`~._reads.ReviewSet.creatable` is a
  set defined by SUBTRACTION -- no proposal claimed the line -- and that is two
  facts wearing one name: *the pass looked and there is nothing*, and *the pass
  threw the only candidate away*.  Under a human tick the person reading the
  screen is the check; ruling **R-GH**'s door has no person, so it withholds.
* **A proposal on this pass explains the rule's destination on its own**
  (ruling **R-FZ(d)**, inverted).  That ruling settled that where two TICKED
  items collide over one envelope the PROPOSAL wins; auto-apply files at import
  and the proposal is ticked afterwards, so the same rule is applied from the
  other side.
* **The books may already hold the line** (:class:`~._already_held.AlreadyHeld`,
  ruling **R-BI19**).
* **The line is exactly what was left of a paid bill** (step#8039,
  :attr:`~._leftovers.CreatableLine.finishes`).  Electric is planned at
  ``$120.00`` and the bank takes ``$70.00``, then ``$50.00``: filed by its
  store's rule, the ``$50.00`` is a purchase nobody planned and comes out of
  Unplanned.  An import that is sure adds it to the bill instead
  (:mod:`._certain`); where it is not, the owner says which it is.

**What that second collision actually costs, measured rather than asserted.**
It does NOT double-count, in either order, and a first version of this header
said it did -- inheriting the wording ``X-ge`` gave the receipt.  A purchase
created from a bank line is born carrying the bank's posting day, so it is a
cash movement of its own on that day, and filing `X` into envelope `E` takes
`X` off what `E` still holds back (its budget less its purchases, floored at
zero) in the same act: the account's projection moves only by any part of `X`
beyond `E`'s remaining budget, and no dollar is counted twice.

**`E`'s own figures do NOT hold still, and this paragraph said they did**
until plan step ``credit_card:CC-5-4a-5`` (leaf 5c-2c-2).  It read "filing `X`
raises both terms [``gross`` and
:func:`~app.services.cash_ledger.off_statement_sum`] by `X` and leaves `E`'s
cash leg unchanged to the cent", which holds only for an `E` that ALREADY held
a purchase -- and the `E` a proposal names whole holds none (the next
paragraph).  Its first purchase sends the settle down the purchases branch
(``transaction_service.settles_from_entries``), so its settle figure falls
from its budget to `X` and its cash leg to ``$0.00``.  Measured BY RUNNING the
rule's own filing door (``file_new_swipes``) 2026-10-05: `E` budgeting
`$125.00` and holding no purchase, `X` `$35.00` -- the settle figure
`$125.00` to `$35.00`, the cash leg `$125.00` to `$0.00`; `E` already holding
an un-dated `$85.00` -- both terms up `$35.00`, the cash leg `$85.00` both
times; the projected period-end balance unmoved in both.  So the books record
`X` INSIDE `E`'s budget, not beside it.  Where the bank also shows the line
the proposal explained, `L`, the projection stays above the bank by the part
of `L` that `E`'s remaining budget no longer covers until `L` is explained:
that is the unexplained line's effect, the cost the next paragraph names, and
explaining `L` -- filing it into `E`, which then settles from its purchases --
closes it.

**What it costs instead is the MATCH.**  `E` now holds a purchase, and a row
holding a purchase is worth ``$0.00`` to the offer
(``_settle_price.settle_prices``, ruling **R-BAL81**), so
:func:`~._resolve.resolve_rows` refuses any later act naming `E` as a whole as
no longer available -- the proposal beside it becomes impossible to accept,
and the bank line that proposal explained can no longer be matched to `E`: it
stays unexplained until the purchase is undone, or until the line is itself
filed into `E` (the paragraph above).  That is the sentence both registers
carry now.

**The same trace REFUTED this module's first stated backstop.**  It claimed the
create-then-accept order is refused because :func:`~._valuation.repriced`
re-prices every named row and finding **N-336** rejects an item whose row has
moved.  N-336 is never asked here, and the reason this paragraph gave for it
was false: it said the price was invariant by the arithmetic above, which
holds for none of the `E` a proposal names whole (the price falls to ``0``,
the paragraph above).  What holds the order is that N-336 is never REACHED:
:func:`~._resolve.resolve_rows` refuses an Accept naming `E` before
:func:`~._valuation.repriced` runs for it (below).  It said too that the
order WAS refused by the second arm of the accept door's guard against an
envelope named beside its own purchase.  The invariant held; the reason given
for it was one unread call chain from false.  **That guard is deleted** (plan
step ``credit_card:CC-5-4a-5``, leaf 5c-2c-1, finding **CC-386**, ruling
**R-CC144**), because the order is refused a tier earlier, for the reason the
MATCH paragraph above gives.  The create and the later accept are always TWO
requests -- a batch runs every match before any creation
(:func:`~._batch.apply_reviewed`), and the import's filing runs through that
batch -- so the accept's offer set is a fresh candidate scan, and that scan
never offers `E`: ``_settle_price.settle_prices`` prices it ``0`` and
``_valuation.transaction_candidate`` returns ``None`` for it.
:func:`~._resolve.resolve_rows` therefore refuses the Accept as naming a row
no longer available, before :func:`~._valuation.repriced` is reached for `E`
and before N-336 is asked.

**So this module adds a SENTENCE and not a refusal**, which is the consent
split ruling **R-GH** made: the screen says what the automatic door saw, and
the person decides.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read, no query -- every fact
it needs arrives from the pass that derived it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ._already_held import AlreadyHeld
from ._creations import PurchaseCreation
from ._gaps import SearchGap, search_gap
from ._leftovers import CreatableLine
from ._offers import MatchProposal
from ._words import listed

#: What the screen and the receipt both say about a rule whose destination this
#: statement already explains on its own.  One spelling, because the door that
#: withholds and the screen that reports it describe one decision -- and the
#: wording is the CONSEQUENCE rather than *counted twice*, which adversarial
#: financial review 2026-08-27 measured to be false of both orders.
_ALREADY_EXPLAINED = (
    "another line of this statement looks like that whole envelope, and once a "
    "purchase is in it the two can't be matched"
)

#: What the SCREEN adds where a proposal explains the rule's destination: a
#: reason to accept that proposal first.  Each withholding ends with the ACT that
#: resolves it, and two are worded by the value that knows it: what the
#: pass did not look at (:attr:`~._gaps.SearchGap.do_first`), and the rows the
#: line could already be (:attr:`~._already_held.AlreadyHeld.check_first`).
#:
#: **None of the four names a POSITION on a page** (ruling bank_import:R-HC): a
#: service cannot see the layout, and eight sentences that did all went false in
#: one step when a form moved.
_ACCEPT_FIRST = "Answer that line first, or put this one somewhere else."

#: What the screen adds where the line is exactly what was left of a paid bill.
_SAY_WHICH_BILL = "Say first whether it is part of a bill."


@dataclass(frozen=True)
class RuleVerdict:
    """What the owner's standing rule comes to for one unexplained line.

    **One value with two readers**, which is the whole of finding **N-359**'s
    remedy: :func:`~._filing._rule_filings` performs it or reports it withheld,
    and the review screen prints
    :attr:`~._leftovers.CreatableLine.warning`, composed by :func:`ruled` from
    this same decision.  A line no rule reaches has no verdict at all rather
    than an empty one -- the absence is the answer, and a value meaning *no
    rule* would be a second spelling of ``None`` a reader could forget to
    branch on.

    Attributes:
        creation: The act the rule names for this line
            (:meth:`~._placement.Placement.creation_for`), which is the same
            :class:`~._creations.PurchaseCreation` the screen's own destination
            select submits.  Never ``None``: a placement that names no
            destination reaches no line, so it produces no verdict.
        withheld: Why this pass would NOT perform it, or ``None`` when nothing
            stands in its way.  **This is the RECEIPT's register** -- the
            sentence :class:`~._filing.WithheldLine` carries after an import --
            and the screen's is :attr:`~._leftovers.CreatableLine.warning`,
            which wraps this one rather than restating it.
            **A withheld verdict is not a refusal**: the create door is still
            open for this line and its select still renders, because ruling
            **R-GH** withholds only the act nobody watches.
        said_once: What the receipt adds after every line it held back
            (:attr:`~._already_held.AlreadyHeld.said_once`); empty where
            :attr:`withheld` needs nothing more.
    """

    creation: PurchaseCreation
    withheld: "str | None" = None
    said_once: "tuple[str, ...]" = ()


def _proposed_destinations(
    proposals: "tuple[MatchProposal, ...]",
) -> "frozenset[int]":
    """Return the transaction ids this pass proposes as WHOLE-row matches.

    Ruling **R-FZ(d)** from the other side (plan step ``bank_import:X-ge``).
    That ruling settles a collision between two TICKED items -- an envelope a
    proposal names is also a destination a recorded line was aimed at -- in the
    proposal's favour, because a proposal explains money the records already
    hold against a line the bank showed, which can be re-aimed next pass.
    Auto-apply files BEFORE the proposal is ticked, so the same answer has to be
    reached by withholding rather than by ordering.

    **Only rows the proposal names WHOLE** -- a TRANSACTION, or a
    SETTLEMENT, which is a row's payment and so a claim on the row it pays
    (:attr:`~._subjects.CandidateRow.transaction_id`, plan step
    ``credit_card:CC-5-4a-1``).  A proposal naming a PURCHASE
    inside an envelope is not a claim on the envelope: the two acts name
    disjoint subjects, each match's members still sum to its own lines, and
    no act can name both, a row holding a purchase being worth ``$0.00`` to
    the offer (ruling **R-BAL81**).  Measured on the developer's own
    statement: 33 of the 80 lines a rule would file aim at an envelope
    holding a purchase a proposal names, and withholding those would withhold
    the whole Groceries case this step exists for.  **0** aim at an envelope
    a proposal names directly, which is the population this function bounds.

    Moved here from :mod:`._filing` at plan step ``bank_import:X-gf-3a``, with
    the decision that read it (finding **N-359**): the filing door and the
    review screen ask one question about one pass, and asking it inside the
    door left the screen unable to ask it at all.  It takes the PROPOSALS
    rather than the whole review set, because that is all it reads and because
    the set does not exist yet when the verdict is derived.

    Args:
        proposals: What this pass proposes.

    Returns:
        The transaction ids, empty when this pass proposes no whole-row match.
    """
    return frozenset(
        row.transaction_id
        for proposal in proposals
        for row in proposal.rows
        if row.transaction_id is not None
    )


def look_first(gap: SearchGap) -> str:
    """Return what the screen says about a line the pass did not finish.

    For a line no rule reaches; one a rule does reach is told the same act after
    the rule's own opening (:func:`ruled`).

    Args:
        gap: What the pass did not look at (:func:`~._gaps.search_gap`).

    Returns:
        The sentence.
    """
    return f"Before you add this, {gap.do_first}: {gap.said}."


def _what_it_finishes(item: CreatableLine) -> str:
    """Return why a rule was held back from a line that is exactly the rest of a paid bill.

    Args:
        item: The line, which finishes at least one (:attr:`~._leftovers.CreatableLine
            .finishes`).

    Returns:
        *it is exactly what was left of Electric, a bill you paid*.  Of several it says that
        the line is the rest of one of them, since each is what it could be and not their sum.
    """
    bills = item.finishes
    if len(bills) == 1:
        return f"it is exactly what was left of {bills[0].name}, a bill you paid"
    names = list(dict.fromkeys(bill.name for bill in bills))
    return (
        f"it is exactly what was left of one of {len(bills)} bills you paid: {listed(names)}"
    )


def ruled(
    creatable: "tuple[CreatableLine, ...]",
    proposals: "tuple[MatchProposal, ...]",
    declined_lines: "dict[int, str]",
    bounds,
    already_held: "dict[int, AlreadyHeld]",
) -> "tuple[CreatableLine, ...]":
    """Return this pass's creatable lines, each carrying what it is owed.

    **A post-pass over the built list**: the facts it needs -- what this pass PROPOSED, and what it
    declined to conclude -- belong to the pass rather than to any one line, and
    the line values are built before either is known.

    Args:
        creatable: This pass's offerable unexplained outflows, each carrying
            the placement the owner's rule comes to for it.
        proposals: What this pass proposes, from which the whole-row
            destinations are taken (:func:`_proposed_destinations`).
        declined_lines: What each tier declined about a line, by line id
            (:attr:`~._propose.ProposedMatches.declined_lines`).
        bounds: What this pass did not look at
            (:class:`~._gaps.ReviewBounds`), read for the limits that
            belong to the PASS rather than to any one line.
        already_held: What the books may already hold each line as, by line
            id, computed by the caller because it holds the rows
            (:func:`~._reads._already_held_by_line`,
            :class:`~._already_held.AlreadyHeld`).  *It was empty for every
            outflow until plan step ``bank_import:X-f6b-2``*, which is finding
            **N-381**: a hand-logged purchase at another amount was invisible
            to every guard on this door, and a rule filed the swipe a second
            time.

    Returns:
        The same lines, with :attr:`~._leftovers.CreatableLine.verdict` set on
        every line a stated rule names a destination for,
        :attr:`~._leftovers.CreatableLine.warning` set on every line this pass
        has something to say about -- a WIDER set, because a line no rule
        reaches can still be one the pass never finished looking at -- and
        :attr:`~._leftovers.CreatableLine.already_held` set on every line the
        books may already hold, rule or no rule: the card names those rows
        as its positive signal, and a bill nobody stated a rule for is the
        line that signal was measured missing on (finding **N-381**).

        **A rule that names no container reaches nothing**, and the three
        states that produce one are not this pass withholding anything: the
        owner has said nothing about the merchant, or said *ask me every time*,
        or said *never a purchase* -- which is a BAR that keeps the line out of
        ``creatable`` entirely (ruling **R-GJ**).  None of the three is
        reported as a withholding, because a receipt saying *your rules
        withheld this* about a merchant with no rule is false.
    """
    proposed = _proposed_destinations(proposals)
    lines = []
    for item in creatable:
        placement = item.placement
        creation = (
            None if placement is None
            else placement.creation_for(item.line.line_id)
        )
        gap = search_gap(item.line, declined_lines, bounds)
        held = already_held.get(item.line.line_id)
        if creation is None:
            # No rule reaches it, so there is no verdict -- but the pass may
            # still have failed to LOOK, which is the line's own fact and not
            # the rule's, and the screen owes it either way.  What the books
            # may already hold is the line's own fact too, and it rides on
            # the line for the card to NAME rather than being folded into
            # the warning: the rows are the signal (ruling **R-BI19**).
            lines.append(replace(
                item, warning=None if gap is None else look_first(gap),
                already_held=held,
            ))
            continue
        # **The gap is asked FIRST**, and the order is the one the receipt
        # reads in: a line the pass never finished looking at has not been
        # shown to collide with anything, so naming the collision first would
        # report a conclusion this pass did not reach.
        said_once = ()
        if gap is not None:
            withheld = gap.said
            advice = (
                f"{gap.do_first[0].upper()}{gap.do_first[1:]} before "
                "you add it."
            )
        elif creation.transaction_id in proposed:
            withheld, advice = _ALREADY_EXPLAINED, _ACCEPT_FIRST
        elif held is not None:
            # **The DOUBLE-COUNT guard, asked of a refund and a charge
            # alike** (plan steps ``bank_import:X-gj-2b`` and
            # ``bank_import:X-f6b-2``, ruling **R-BI19**): a purchase the
            # owner logged by hand at another amount, or a bill priced at
            # another figure, is a row the near tier's figure bound never
            # admits and never reports, so the gap cannot see it and the
            # proposed-destination test does not look for it.  The value says
            # which rows, and the person decides.
            withheld, advice = held.why_it_could_double_count, held.check_first
            said_once = held.said_once
        elif item.finishes:
            withheld, advice = _what_it_finishes(item), _SAY_WHICH_BILL
        else:
            withheld, advice = None, None
        lines.append(replace(
            item,
            already_held=held,
            verdict=RuleVerdict(
                creation=creation, withheld=withheld, said_once=said_once,
            ),
            warning=(
                None if withheld is None
                else (
                    f"Your rule for this store didn't add this one: "
                    f"{withheld}.  {advice}"
                )
            ),
        ))
    return tuple(lines)
