"""Apply everything the owner reviewed in ONE pass, and say what each item did.

Plan step ``bank_import:X-f6a-3c-2``, finding **N-306**.  The review screen
offers two acts -- accept a proposed match, record a bank line as a purchase --
and until this step each one was its own request through its own money door.
Measured on the developer's own 2026-08-16 statement against a production
clone: **124 proposals and 91 recordable lines, 215 round trips**, each paying
``candidates_for`` at **3.593 s** before it wrote a row.  **12.88 minutes of
derivation to work one statement**, which is why the corrections do not get
made.  The same 215 acts through this door, end to end and applied for real:
**5.80 s**, against **762.7 s** for a control that re-derives per act -- and
the two produce byte-identical outcomes on all 215 items and identical balances
on six sampled days.

**It is not "accept everything"** (ruling **R-FP**).  Nothing here decides
anything: every item in a batch is one the owner ticked, carrying the same ids
the screen showed, and every one of them goes through the same door, the same
refusals and the same settle verbs a single-item request always did.  What the
batch removes is the round trip, not the review.

**The failure policy is the developer's ruling of 2026-08-19**: a refused item
leaves nothing behind and the rest still land, each refusal quoted with its own
sentence.  It was not a hypothetical bound: on the day of that ruling 5 of the
developer's own 124 proposals refused, all of the same CLASS, a settled
credit-card payback whose recorded figure had drifted from the card entries it
repaid (finding **N-323**; step#1034 deleted the paybacks).  A batch that
failed whole would have lost 119 good corrections to it.

**How each item is isolated: a SAVEPOINT.**  ``db.session.begin_nested()``
around each act, released when it lands and rolled back when it refuses.  The
REQUEST is still the transaction and the route still owns the commit, so a
batch that dies part-way commits nothing at all -- the savepoint bounds a
DESIGNED refusal, never a failure.

**A broken invariant is not a refusal and is not caught.**  The
``RuntimeError`` a walk raises on one (``cash_ledger``'s readers, for
instance) is a fact about the account rather than about the item, so it fails
the whole request loud (``CLAUDE.md`` rule 4).  *It was the stored ledger's
``PostingError``, from a door's ledger reconcile, until step#2914
stopped the doors reconciling that ledger.*

**Order: every match, then every create, then every income, then every
transfer, then every skip, each in the order it was submitted** -- which is
the order the screen renders them, so the receipt reads down the page.  *This
named two arms until plan step ``bank_import:X-gj-4b``, and the income arm
had been missing from it since ``X-gf-1``* -- checkable: ``a4db019f`` adds the
income loop and does not touch this paragraph.  A sentence enumerating the
loops is a claim about the code below it, so it is re-counted off them rather
than appended to.

**The transfers run after both ADD arms** (step#5047): the ADDs are checked
against one reading of the books taken after the matches, and a transfer made
before them would be a row that reading never saw.  The transfers are checked
against the same reading (ruling#5258, ruling#5461): a row an earlier ADD or
TRANSFER of the press wrote is matched to its line as it is written, so it is
no row the next line could be.

**SKIP runs LAST, and that is the ruled precedence rather than an arbitrary
tail.**  A line can carry at most one verb (ruling **bank_import:R-HP**), and
:func:`~._skipping.skip_line` refuses a line an accepted match already answers
-- reading the database, so it sees what THIS pass has already flushed.  Put
the skips first and the same collision refuses the MATCH instead, through
:func:`~._resolve.load_lines`.  The developer's 2026-08-19 ruling on the
create-versus-match collision is that the act explaining money the records
already hold WINS, and this is that ruling one verb over: a skip records that
nothing explains the line, so it may not beat a match that does.  No browser
can submit the pair -- :func:`~app.schemas.validation.statement_reconcile
.reconcile_payload` keys one verb per line -- so this decides only what a
crafted body gets.  It is a real decision rather than an arbitrary one: two ticked items can
collide, because an envelope a match names may also be the destination a
recorded line was aimed at, and one of them has to be refused.  The matches
run first, so the match settles the envelope on a covering movement, and a
settled row holding a payment takes no purchase (ruling **R-BAL78**): the
creation is refused by the destination re-ask
(:func:`~._destinations.current_destinations`), which asks the envelope as
the match left it (``test_batch/test_one_derivation_per_pass.py``'s
``test_a_creation_cannot_target_an_envelope_a_match_claimed`` grades it).
Measured on the developer's own statement, 4 envelopes are
both named by a proposal and offered as a destination, and **15 of the 91
recordable lines aim at one**.  The developer ruled 2026-08-19 that the
PROPOSAL wins: it explains money the records already hold against a line the
bank showed, where the recorded line can be re-aimed at another envelope on
the next pass.

**Each item FLUSHES before the next is validated**, and that is what makes one
shared derivation safe rather than merely fast: the destination re-ask above
reads the rows as the database holds them, and so does every act's read of
what a line already explains (:func:`~._claims.unexplained`).

**The matches run first for a second reason** (card step#4856): what an ADD
and a TRANSFER are checked against is the review as the matches LEFT it
(:func:`_after_the_matches`), the offers read again, once for the pass.  A bill
this press matched to one line can no longer be another, and one whose match was
refused still can.

**Every LINE lock FIRST, in ONE order, before any arm runs** (plan step
``bank_import:X-gi-5``, finding **N-471**): four arms calling a door per item
took a pass's line locks in SUBMISSION order, and two presses naming the same
lines in different arms crossed.  :func:`~._resolve.lock_lines` carries the
argument, and why two presses have not met there since ``balance:X-bn``.

**A parent and its own child are NOT the only pair through which one item can
move a figure another item names, and saying they were was measured FALSE on
2026-08-19.**  Settling a matched purchase ran
``entry_service.update_entry``, which re-derived the envelope's CC Payback and
wrote its ``estimated_amount`` until step#1034 deleted the paybacks -- a
SIBLING rather than a child, invisible to
the guard that refused an envelope named beside its own purchase.  What
actually keeps a pass honest is that :func:`~._valuation.repriced` re-prices
every named row per act, and, since plan step ``bank_import:X-f6d-3``, that an
item whose row has moved since the screen described it is REFUSED rather than
written (finding **N-336**).  This paragraph asserted the refuted reason until
an adversarial review found it 2026-08-23; that guard's own docstring had
already been corrected, and the guard itself was deleted as unreachable at
plan step ``credit_card:CC-5-4a-5``, leaf 5c-2c-1 (finding **CC-386**, ruling
**R-CC144**).

**What it hands back lives in** :mod:`._outcome` -- :class:`~._outcome
.BatchOutcome` with its two item values, and the :class:`~._outcome.Tally`
the arms and :func:`_run` here write and :func:`apply_reviewed` freezes
last.  They left this file at plan step ``bank_import:X-gt`` (ruling
**bank_import:R-BI7**, finding **BI-491**), a pure move made with it at 998
of pylint's 1000 lines.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import.  It MUTATES and does NOT commit -- the
route owns the unit of work.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db

from ._accept import accept_match
from ._adding import AddPass
from ._create import MintedEnvelopes, create_purchase_from_line
from ._creations import IncomeCreation, PurchaseCreation, TransferCreation
from ._income import record_income_from_line
from ._outcome import AppliedItem, BatchOutcome, RefusedItem, Tally
from ._receipt_sentences import (
    created_summary,
    income_summary,
    match_summary,
    skip_summary,
    transfer_summary,
)
from ._reads import ReviewSet, review_set
from ._resolve import lock_lines
from ._scope import ReviewScope
from ._skipping import SkipRequest, skip_line
from ._submission import MatchSubmission
from ._transfer import make_transfer_from_line


class Consent(enum.Enum):
    """WHO agreed to the acts in one batch (ruling **R-GH**).

    Plan step ``bank_import:X-ge``.  **Consent splits by ACT CLASS and a
    standing rule is consent**, so a pass through this door is one of exactly
    two things and never a mixture: a person read a screen and ticked, or a
    rule the owner stated earlier fired on lines an import had just recorded.

    **A card's cash back is the second kind with no rule of the owner's**
    (step#1038, ruling#5675, Josh 2026-12-21: "A: at import").  A line the
    card's statement calls cash back is a redemption under its Cash back item
    whatever was answered, so the import records it with no press: the ruling
    is the consent for a redemption, as the owner's rule is for a rule-filed
    line, and :attr:`STANDING` is either: consent that stood before the import
    ran.  A redemption is still a CREATE from a new bank line and modifies
    nothing the owner made by hand, so :meth:`ReviewedBatch.__post_init__`'s
    boundary holds for it unchanged, and
    :meth:`~._adding.AddPass.reject_unreviewed` still refuses it where the app
    suggests a row for the line or the books may hold it.

    **It is an enum rather than the boolean the column holds**, and the reason
    is that the two are not the same fact at the same grain.
    ``budget.statement_matches.filed_at_import`` records what performed ONE
    act (ruling **R-GT**); this records what assembled a WHOLE pass, and it is
    the thing the pass's own refusal is keyed on
    (:meth:`ReviewedBatch.__post_init__`).  Deriving the column from it in one
    place -- :attr:`filed_at_import` -- is what keeps a batch from being
    described one way and recorded another.
    """

    TICKED = "ticked"
    STANDING = "standing"

    @property
    def filed_at_import(self) -> bool:
        """Return what this consent writes to ``filed_at_import``.

        The ONE mapping from a pass's consent to the column ruling **R-GT**
        stores per act, so a door cannot record an import's work as a tick.
        """
        return self is Consent.STANDING


@dataclass(frozen=True)
class ReviewedBatch:
    """What the owner ticked, in the order the screen showed it.

    Ids and the state each row was REVIEWED in, exactly as
    :class:`~._submission.MatchSubmission` and
    :class:`~._creations.PurchaseCreation` are: every figure and every day this
    door WRITES is re-derived from the rows the ids name, inside the same
    transaction, so a stale page cannot commit a number the database no longer
    holds -- and since plan step ``bank_import:X-f6d-3`` an item whose row has
    MOVED since the screen described it is refused rather than written
    (finding **N-336**), which is the other half of the same sentence.

    **It names no OWNER and no ACCOUNT either**: whose pass this is, is the
    :class:`~._scope.ReviewScope`'s, stated once.  A batch carrying its own
    pair beside a scope carrying another was a second answer nothing
    reconciled.

    Attributes:
        matches: The proposals ticked, plus the hand-built group where one was
            submitted -- they are the same act and reach the same door, so they
            are one list rather than two.
        creations: The bank lines the owner named a destination for, each with
            what its page showed for it.
        incomes: The bank lines of money COMING IN the owner ticked to record
            (ruling **bank_import:R-GW**, plan step ``bank_import:X-gf-1``).  **Its own
            list beside *creations*, because they reach different doors and
            write different shapes**: a purchase is filed against a container
            the submission names, and an income row is filed against nothing
            and names only its line.  One list discriminated by the sign of a
            figure the submission does not carry would have to read the
            database to know which door an item meant.
        transfers: The bank lines the owner said are money moving between
            two of their own accounts, each naming the other account, to
            make the transfer the books lack (step#5047).  **Its own list**
            for *incomes*' reason: it reaches its own door and writes its own
            shape, a transfer touching two accounts.
        skips: The bank lines the owner decided are explained by NOTHING
            (ruling **bank_import:R-JG**, plan step ``bank_import:X-gj-4b``).
            **Its own list beside the three above, because it reaches a door
            that writes a different TABLE and no money**:
            ``budget.statement_line_skips`` holds no figure, so a skip records
            a decision rather than a movement.  Its submission is one id and
            nothing else.
        consent: Who agreed to these acts (:class:`Consent`, ruling **R-GH**).
            **Required, with no default**, for the reason
            :func:`~._accept.record_match` gives its own keyword-only flag: the
            two values are *the owner agreed to this* and *the app did it on
            their behalf*, and a default would let a door claim the first by
            omission -- which is consent laundered rather than recorded.
    """

    matches: "tuple[MatchSubmission, ...]"
    creations: "tuple[PurchaseCreation, ...]"
    incomes: "tuple[IncomeCreation, ...]"
    transfers: "tuple[TransferCreation, ...]"
    skips: "tuple[SkipRequest, ...]"
    consent: Consent

    def __post_init__(self) -> None:
        """Refuse an import's pass carrying a MATCH, a TRANSFER or a SKIP.

        **It refused an INCOME too until plan step ``bank_import:X-gj-2a``**
        (ruling **R-HT(a)**); the comment below the match arm records why that
        sentence went false and why this one did not.

        **Ruling R-GH's boundary, made unrepresentable rather than maintained**
        (plan step ``bank_import:X-ge``).  A rule is consent for CREATING a row
        from a new bank swipe; every act that modifies a row the owner made by
        hand -- re-date, re-price, settle, group-match -- keeps its tick, and
        those are exactly the acts :func:`~._accept.accept_match` performs.
        That door hardcodes ``filed_at_import=False`` and says no import reaches
        it; this is the same sentence one tier up, where a caller could
        otherwise assemble the batch that contradicts it.

        A TICKED batch carrying no items at all is legal and ordinary -- it is
        what an untouched form posts -- so nothing here counts.

        **An import's pass may not carry a SKIP either** (plan step
        ``bank_import:X-gj-4b``), and this arm is about the STORE rather than
        about the act class -- which is why it is a second sentence and not a
        widening of the first.  Ruling **R-GH** would permit it on its own
        terms: a skip creates a decision and modifies no row the owner made by
        hand.  What refuses it is that ``budget.statement_line_skips`` carries
        no ``filed_at_import`` column, so nothing could record that an import
        performed the act -- and three surfaces then state something false.
        The Skipped tab's Undo says *the record that YOU decided this bank
        line is explained by nothing*; :func:`~._filing.import_filed_acts`
        selects on ``StatementMatch.filed_at_import``, so a skip reaches no
        receipt item and no one-click undo, which is exactly what rulings
        **R-GH** and **R-GG** promise; and
        :attr:`~._filing.ImportFiling.filed_total` sums
        :attr:`~._outcome.AppliedItem.amount` over what landed, under the caption *what
        the bank moved on the lines the import filed*, so a skipped line's
        figure would be reported as money filed when a skip files nothing.

        **It is also true that no ANSWER means skip today**: ruling
        **bank_import:R-JH** holds that *never a purchase* states no
        disposition, and :class:`~._rules.RuleAnswer`'s five members contain no
        other candidate.  That is the reason this refusal is a CHECKLIST rather
        than a boundary -- the step that mints a sixth answer lifts it, exactly
        as ``bank_import:X-gj-2a`` lifted the income arm, and the design that
        makes it lift-able is ``docs/design/statement_disposition_model.md``
        (ruling **bank_import:R-JY**), where authorship is one column over all
        four verbs.

        **A rule pass may not carry a TRANSFER either** (step#5047), and on
        the STORE's ground as well as the act's: no standing answer says *this
        line is a transfer to that account* (:class:`~._rules.RuleAnswer`), so
        nothing could have filed one, and the door records every transfer as
        a person's act (``filed_at_import=False``).  A rule that could name
        one would lift this as the income arm was lifted.

        Raises:
            ValueError: When a :attr:`Consent.STANDING` batch names a
                MATCH, a TRANSFER or a SKIP.  **A programming error rather than a designed
                refusal**, so it is not a ``ValidationError``: no wire value
                reaches this field, the route states it as a literal, and there
                is no sentence to write for an owner who cannot have caused it.
        """
        if self.consent is not Consent.STANDING:
            return
        if self.matches:
            raise ValueError(
                "An import may create a row from a new bank line and may not "
                "modify a row the owner made by hand (R-GH), so a batch on "
                "standing consent cannot carry a match."
            )
        if self.transfers:
            raise ValueError(
                "No standing answer says a line is a transfer to another "
                "account, and the transfer door records every act as a "
                "person's, so a rule-consented batch cannot carry a transfer."
            )
        if self.skips:
            raise ValueError(
                "budget.statement_line_skips has no filed_at_import column "
                "recording that an import performed the act (R-GT), so a "
                "batch on standing consent "
                "cannot carry a skip: the Skipped tab would render the app's "
                "decision as the owner's own, the import receipt could "
                "neither itemise nor undo it, and ImportFiling.filed_total "
                "would report its line as money the import filed."
            )
        # **A batch on standing consent MAY carry an income since plan step
        # ``bank_import:X-gj-2a``**, where this refused one.  The refusal read
        # *a merchant rule says where that merchant's SPENDING goes (R-GI), so
        # no rule can mean "record this deposit" (bank_import:R-GW)* -- true
        # while the answer set had four members, and ruling **R-HT(a)** added a
        # fifth that says what a DEPOSIT from a signature IS.  It is the same
        # act class R-GH consents to: it CREATES a row from a new bank line and
        # modifies nothing the owner made by hand.
        #
        # **The MATCH refusal above is untouched and is the whole boundary
        # now.** R-HT(b)'s group rule names a ROW SET, which modifies rows the
        # owner made, so it applies only on their OK -- and that is exactly the
        # act that reaches ``accept_match``.  So the one arm this may never
        # grow is the one still refused.

    @property
    def item_count(self) -> int:
        """Return how many acts this batch asks for.

        **Every kind, and the count moves with the field block above it.**  A
        count naming all but one would under-report every pass carrying the
        one left out, which is the shape :func:`~app.routes.accounts._statement_doors
        .submitted_item_count` records having shipped once.
        """
        return (
            len(self.matches) + len(self.creations) + len(self.incomes)
            + len(self.transfers) + len(self.skips)
        )

    @property
    def line_ids(self) -> "frozenset[int]":
        """Return every bank line this batch names, across all of its arms.

        **What :func:`~._resolve.lock_lines` locks before any arm runs**
        (plan step ``bank_import:X-gi-5``), and it moves with the field block
        above for :attr:`item_count`'s reason: a set naming all but one arm
        leaves that arm's lines locked in submission order -- finding
        **N-471** itself.  ``test_lock_order`` grades it on the mechanism.
        """
        return frozenset(
            line_id
            for submission in self.matches for line_id in submission.line_ids
        ) | frozenset(
            item.line_id
            for item in (
                self.creations + self.incomes + self.transfers + self.skips
            )
        )


def _run(tally: Tally, line_ids: "tuple[int, ...]", act) -> object:
    """Run one act inside its own SAVEPOINT and record what happened.

    **The savepoint is what makes the ruled failure policy true rather than
    reassuring.**  A refused act may already have staged rows -- ``_create``
    creates a purchase before the match that names it is validated, and a
    settle verb can refuse mid-way through a group -- so "a refused item leaves
    nothing behind" needs the partial work undone without touching the items
    that landed before it.

    **``ValidationError`` and ``NotFoundError`` are caught, and nothing else.**
    Both are this project's DESIGNED refusals -- a sentence written for the
    person who submitted the form -- and they are SIBLINGS rather than one
    deriving from the other (``app/exceptions.py``), which is why naming only
    the first left a hole.  ``entry_service.update_entry`` and ``create_entry``
    raise ``NotFoundError`` for a row that has gone, so a row hard-deleted
    between this pass's derivation and this item's write took the whole request
    down as a 500 -- where the same event is a designed stale-page refusal
    everywhere else on this screen.  Found by adversarial financial review
    2026-08-19.

    Anything else propagates and fails the whole request, which is the right
    answer for a broken invariant (a fact about the account, not about this
    item) and for a database error.

    Args:
        tally: The running receipt.
        line_ids: The bank lines this act names, for the receipt.
        act: The service call, taking no arguments.

    Returns:
        Whatever *act* returned, or ``None`` when it was refused.
    """
    savepoint = db.session.begin_nested()
    try:
        result = act()
        # **Inside this item's savepoint, and that is the point.**  Autoflush
        # would otherwise emit THIS item's INSERTs while the NEXT item's first
        # query runs -- inside the next item's savepoint -- so refusing that
        # one would roll back work this one had landed.  An earlier comment
        # here claimed the flush keeps an ``IntegrityError`` inside the
        # savepoint, which it does not: only a designed refusal is caught, so
        # an integrity error fails the whole request either way.  Named by
        # adversarial test-quality review 2026-08-19.
        #
        # It is also what makes the next item's refusals see this one: they
        # read what is already matched, and re-ask whether a destination
        # still takes a purchase as the rows now stand.
        db.session.flush()
    except (ValidationError, NotFoundError) as exc:
        savepoint.rollback()
        tally.refused.append(RefusedItem(line_ids=line_ids, reason=str(exc)))
        return None
    savepoint.commit()
    return result


# **ONE ARM PER ACT CLASS, and the split is what the fourth forced.**
# ``apply_reviewed`` ran all four loops it then had inline until plan step
# ``bank_import:X-gj-4b``, at which point it was over pylint's locals limit
# of 15 and its branch limit of 12 -- both of which `.pylintrc` leaves at the
# default, so both are checkable.  Neither figure it exceeded them BY is
# stated: those are measurements on an intermediate no commit holds.  The
# honest answer to a function over the limit is to DECOMPOSE it rather than to
# widen the limit
# (``docs/coding-standards.md``), and the seam is the one the value already
# draws: :class:`ReviewedBatch` carries one list per act class, each reaching
# its own door and writing its own shape, so one arm per list restates no
# partition.  Each is private and takes the shared accumulator, because what
# leaves this module is the frozen :class:`~._outcome.BatchOutcome` built from it.


def _apply_matches(tally, batch: ReviewedBatch, scope: ReviewScope) -> None:
    """Accept every ticked match, in the order it was submitted.

    Args:
        tally: The running receipt.
        batch: What the owner ticked.
        scope: The pass's derived offer set.
    """
    for submission in batch.matches:
        line_ids = tuple(sorted(submission.line_ids))
        accepted = _run(
            tally, line_ids, lambda s=submission: accept_match(s, scope),
        )
        if accepted is None:
            continue
        tally.settled += accepted.settled_count
        tally.corrected += accepted.corrected_count
        tally.redated += accepted.redated_count
        tally.repriced += accepted.repriced_count
        if accepted.residual is not None:
            tally.residuals += 1
            tally.residual_total += accepted.residual
        tally.applied.append(AppliedItem(
            line_ids=line_ids, summary=match_summary(accepted),
            # Already the BANK's own signed figure over the lines this act
            # names, which is this field's stated convention.
            amount=accepted.amount,
        ))


def _after_the_matches(
    batch: ReviewedBatch, scope: ReviewScope, review: ReviewSet | None,
) -> "tuple[ReviewScope, ReviewSet | None]":
    """Return the ONE reading of the books every ADD and TRANSFER is checked against.

    **After the matches and before the first ADD**, which is what makes the
    reading the right one (:mod:`._adding`, :mod:`._held_transfers`), and once
    for the three arms: each row an ADD writes and each transfer a TRANSFER
    makes is matched to its line as it is written, so it is no row the next
    could be.

    A pass with no ADD and no TRANSFER reads nothing: the review is a tenth of
    a second or more and only those arms ask it.

    Args:
        batch: What the owner ticked, or a standing rule filed.
        scope: The pass's derived offer set.
        review: See :func:`apply_reviewed`.

    Returns:
        The pass as those arms take it, its offers read again where a match ran
        (:meth:`~._scope.ReviewScope.after_the_matches`), and the review of it,
        ``None`` where no arm asks it.
    """
    if not (batch.creations or batch.incomes or batch.transfers):
        return scope, None
    if batch.matches:
        left = scope.after_the_matches()
        return left, review_set(left)
    return scope, review_set(scope) if review is None else review


def _apply_adds(
    tally, batch: ReviewedBatch, scope: ReviewScope,
    review: ReviewSet | None,
) -> None:
    """Run both ADD arms against the pass's one reading of the books.

    Which envelope a new one is, the one thing an ADD does settle for the
    next, :class:`~._container.MintedEnvelopes` carries.

    Args:
        tally: The running receipt.
        batch: What the owner ticked, or an import filed.
        scope: The pass's derived offer set.
        review: The review as the matches left it
            (:func:`_after_the_matches`), ``None`` exactly where the
            pass holds no ADD and no TRANSFER.
    """
    if not batch.creations and not batch.incomes:
        return
    adds = AddPass.after_the_matches(
        scope,
        # **The PASS's consent, not the item's** (ruling **R-GT**, plan step
        # ``bank_import:X-ge``).  What filed an act is derivable from what it
        # names; that no press did is not, and it is a fact about how this
        # whole batch was assembled rather than about any one line.
        filed_at_import=batch.consent.filed_at_import,
        review=review,
    )
    _apply_creations(tally, batch, adds)
    _apply_incomes(tally, batch, adds)


def _apply_creations(tally, batch: ReviewedBatch, adds: AddPass) -> None:
    """File every ticked line as a purchase, in the order it was submitted.

    Args:
        tally: The running receipt.
        batch: What the owner ticked.
        adds: What every ADD in this pass reads.
    """
    # **One registry per REQUEST**, which is what makes a sweep mint one
    # definition per answer, and place one row of it per pay period, rather
    # than one per line (finding **N-327**).  Built here rather than inside the
    # create door for the reason the scope is built by the route: a door that
    # made its own would converge with nothing, one line at a time, which is
    # the defect.
    minted = MintedEnvelopes.none_yet()
    for creation in batch.creations:
        line_ids = (creation.line_id,)
        recorded = _run(
            tally, line_ids,
            lambda c=creation: create_purchase_from_line(c, adds, minted),
        )
        if recorded is None:
            continue
        # **AFTER the act returned**, never inside the door that creates: an
        # item refused by ``create_entry`` rolls its whole SAVEPOINT back, and
        # a registry written one line above that refusal hands the NEXT line an
        # id the rollback has already taken.  Measured -- the sweep died on
        # ``NoneType`` -- which is why the remembering lives out here.
        # EVERY recorded purchase, not only one that created its envelope:
        # a first firing that converged on a placed envelope of its name has
        # a definition the rest of the press must learn (``remember``'s
        # docstring carries what the ``envelope_created`` gate cost).
        minted.remember(creation, recorded)
        # **Counted by DIRECTION, off the field the door stated** (ruling
        # **bank_import:R-II**, plan step ``bank_import:X-gj-2b-3``).  One
        # count reported both, and the receipt's caption for it -- *recorded as
        # a purchase your records did not have, dated the day your bank took
        # it* -- is false of a refund in both halves.  The direction is
        # ``CreatedPurchase.records_a_refund``, which the create door resolved
        # through ``_rules.is_inflow`` while it held the line, so nothing here
        # tests a sign.
        # **One of the card's own charges is in none of the three**
        # (step#1247): no purchase, no refund, and the row its item placed is
        # no envelope of the owner's.  The outcome counts it off the applied
        # item below (:attr:`~._outcome.BatchOutcome.charged_under`).
        if recorded.card_item is None:
            if recorded.records_a_refund:
                tally.refunded += 1
            else:
                tally.recorded += 1
            tally.envelopes += 1 if recorded.envelope_created else 0
        tally.applied.append(AppliedItem(
            line_ids=line_ids, summary=created_summary(recorded),
            # **NEGATED, onto the bank's convention.**
            # ``CreatedPurchase.amount`` is the purchase's own figure and the
            # bank states the same movement with the opposite sign, so the
            # receipt negates it back.  **Sign-general by construction**: the
            # negation is what the bank's convention is, not an assumption that
            # the purchase is positive, so a refund recorded at ``-28.29``
            # reports the ``+28.29`` the statement shows (ruling
            # **bank_import:R-II**).  Refunds DO reach this door since plan
            # step ``bank_import:X-gj-2b-2``, so the general case is the
            # ordinary one rather than a future one.
            amount=-recorded.amount,
            # **The merchant the door filed FOR, onto the receipt** (plan step
            # ``bank_import:X-gx``): the standing-rule offer is derived from
            # the applied items, so it names the merchant the locked row held
            # and not the one the page's derivation hydrated before the lock.
            merchant=recorded.merchant,
            charge_item=(
                None if recorded.card_item is None else recorded.envelope_label
            ),
        ))


def _apply_incomes(tally, batch: ReviewedBatch, adds: AddPass) -> None:
    """Record every ticked deposit, in the order it was submitted.

    Args:
        tally: The running receipt.
        batch: What the owner ticked.
        adds: What the creation arm was given.
    """
    for income in batch.incomes:
        line_ids = (income.line_id,)
        deposited = _run(
            tally, line_ids,
            lambda i=income: record_income_from_line(i, adds),
        )
        if deposited is None:
            continue
        # **A redemption is counted by the item it is ON, never here**
        # (step#1038): the door says which it recorded
        # (``RecordedIncome.filed_under``), and the outcome reads the
        # redemptions off the applied items below, so this count holds only
        # the deposits its captions are true of.
        filed_under = deposited.filed_under
        if filed_under.cash_back_item is None:
            tally.deposited += 1
            # The ones the owner still has to file: a rule's answer files the
            # rest, on this press as at import (task#5678).
            tally.uncategorized += 1 if filed_under.category is None else 0
        tally.applied.append(AppliedItem(
            line_ids=line_ids, summary=income_summary(deposited),
            # **Already the BANK's own direction**, the line's own figure as the
            # door recorded it: positive for a deposit or a redemption, below
            # zero for cash back the card took back (task#5679).  So unlike the
            # purchase arm above there is no sign to flip -- and flipping one
            # here would report a deposit as a withdrawal.
            amount=deposited.amount,
            cash_back_item=filed_under.cash_back_item,
        ))


def _apply_transfers(
    tally, batch: ReviewedBatch, scope: ReviewScope,
    review: ReviewSet | None,
) -> None:
    """Make every ticked line the transfer it is, in the order it was submitted.

    Args:
        tally: The running receipt.
        batch: What the owner ticked.
        scope: The pass's derived offer set.
        review: The review as the matches left it
            (:func:`_after_the_matches`), never ``None`` where the
            pass holds a TRANSFER.
    """
    for creation in batch.transfers:
        line_ids = (creation.line_id,)
        made = _run(
            tally, line_ids,
            lambda c=creation: make_transfer_from_line(c, scope, review),
        )
        if made is None:
            continue
        tally.transferred += 1
        tally.applied.append(AppliedItem(
            line_ids=line_ids, summary=transfer_summary(made),
            # **Already the BANK's own signed figure**: the door read it off
            # the payment the settle wrote on this account, whose cash effect
            # is signed as the line is, so there is no sign to flip.
            amount=made.amount,
        ))


def _apply_skips(tally, batch: ReviewedBatch, scope: ReviewScope) -> None:
    """Record every ticked line as explained by nothing.

    **Called LAST**, and :mod:`._batch`'s header carries the reason: a line a
    match in this same pass has just answered must lose the SKIP rather than
    the match, which is the developer's 2026-08-19 precedence ruling one verb
    over.

    Args:
        tally: The running receipt.
        batch: What the owner ticked.
        scope: The pass's derived offer set.
    """
    for skip in batch.skips:
        line_ids = (skip.line_id,)
        recorded_skip = _run(
            tally, line_ids,
            lambda s=skip: skip_line(
                s.line_id, scope.owner_id, scope.account_id,
            ),
        )
        if recorded_skip is None:
            continue
        # **A repeat wrote NOTHING, so it counts as nothing** -- see
        # :attr:`~._outcome.BatchOutcome.skipped_count`.  It is still an APPLIED item: the
        # door did not refuse it, the decision the owner asked for stands, and
        # its own sentence says which of the two happened.
        if recorded_skip.was_already_skipped:
            tally.already_skipped += 1
        else:
            tally.skipped += 1
        tally.applied.append(AppliedItem(
            line_ids=line_ids, summary=skip_summary(recorded_skip),
            # **Already the BANK's own signed figure**, straight off the line
            # the door held, so there is no sign to flip: a skip has no
            # app-side figure of its own to convert FROM, which is the whole
            # difference between this arm and the creation arm above.
            amount=recorded_skip.line.amount,
        ))


def apply_reviewed(
    batch: ReviewedBatch, scope: ReviewScope,
    review: ReviewSet | None = None,
) -> BatchOutcome:
    """Apply every act the owner ticked, and report each one.

    Does NOT commit -- the route owns the session boundary, so a request that
    fails outside a designed refusal writes nothing at all.

    **It does not LOG the pass either**, and that is the same boundary: an
    event asserting "a reviewed pass was applied" must not sit in the log when
    the transaction that would have applied it failed, so the route emits it
    after its commit -- exactly as ``statements.record_statement``'s own
    business event is emitted by its route rather than by its service.

    Args:
        batch: What the owner ticked.
        scope: The pass's derived offer set (:class:`~._scope.ReviewScope`).
            **The ROUTE builds it, exactly as only a route builds a
            ``BalanceContext``**, and this door takes it like every door
            beneath it.  A first draft built its own, which is the same shape
            one tier up as the per-act derivation this step exists to remove:
            the route needs that scope too -- to render the refusal a rolled-
            back pass leaves behind -- and a door that derives privately forces
            the caller to derive again.
        review: The review *batch* was worked out from, where the caller read
            it from *scope* in this same transaction and has written nothing
            since: an import's filing (:func:`~._filing.file_new_swipes`).
            ``None`` for a page's press, whose review is the one an owner read
            some time ago.

    Returns:
        The :class:`~._outcome.BatchOutcome`.
    """
    # **EVERY ROW LOCK FIRST, in one order** (plan step ``bank_import:X-gi-5``,
    # finding **N-471**; the argument is :func:`~._resolve.lock_lines`'s).
    # Before any arm, because an item that ran ahead of it would lock its
    # line in submission order, which is the cycle this removes.
    lock_lines(scope.account_id, batch.line_ids)
    tally = Tally(applied=[], refused=[])
    _apply_matches(tally, batch, scope)
    left, after = _after_the_matches(batch, scope, review)
    _apply_adds(tally, batch, left, after)
    _apply_transfers(tally, batch, left, after)
    # **LAST, and the module header says why**: a line a match in this
    # same pass has just answered must lose the skip rather than the
    # match, which is the 2026-08-19 precedence ruling one verb over.
    _apply_skips(tally, batch, scope)

    outcome = BatchOutcome(
        applied=tuple(tally.applied),
        refused=tuple(tally.refused),
        settled_count=tally.settled,
        corrected_count=tally.corrected,
        redated_count=tally.redated,
        repriced_count=tally.repriced,
        recorded_count=tally.recorded,
        refunded_count=tally.refunded,
        envelopes_created=tally.envelopes,
        deposited_count=tally.deposited,
        uncategorized_count=tally.uncategorized,
        residual_count=tally.residuals,
        residual_total=tally.residual_total,
        skipped_count=tally.skipped,
        already_skipped_count=tally.already_skipped,
        transferred_count=tally.transferred,
    )
    return outcome
