"""The ONE place a match is recorded, and the only place here that MOVES MONEY.

An accepted match asserts that a set of bank lines and a set of the app's own
rows are ONE movement.  Two things follow from that assertion, and this module
now owns the second and ORCHESTRATES the first:

* every member row reads the bank's posted day and its figure.  A row still
  Projected is SETTLED on them (:mod:`._moving`); one recorded already is not
  written, and reads them off its line for as long as the match stands
  (step#7252, ``app.models._line_word``);
* the correspondence itself is recorded, so a re-import does not re-propose it,
  an undo has something to delete, and plan steps ``balance:X-f3a-2`` and
  ``balance:X-f3c`` have the provenance ruling **R-FT** promised them.

**It writes TWO relations, and they are not the same set** (plan step
``bank_import:X-f6f``, ruling **R-GG**): the MEMBERS this act asserts are one
movement, and the rows it brought into EXISTENCE.  A group's residual is both;
so is a purchase recorded from a bank line; the budget line that purchase was
created to sit in is created and never named, because naming an envelope
beside its own purchase counts the same money twice.  :mod:`._release` is what
reads the second relation.

**Every MEMBER an act records is a MOVEMENT** (plan step
``credit_card:CC-5-4a-1``, ruling **R-CC43**, developer 2026-09-21): a
purchase, or a row's covering movement -- the one the settle wrote for the
Projected row the owner ticked, read back after :func:`~._moving.move_members`
has run (:func:`_as_recorded`), or the one the screen offered as a
SETTLEMENT because the row was settled already.  A settled row's money IS its
movement (ruling **R-BAL80**), on whichever account it moved through, and
naming the movement is what lets a bill charged to the card be matched on the
card's statement at all: the member key held a row member to the ROW's
account.  The rows an act CREATES are still recorded as rows (a residual, a
minted envelope): what the act made and what it names are two relations, and
the second names the money.  Acts recorded before that step named rows until
plan step ``credit_card:CC-5-4a-2`` re-keyed each onto its payment and dropped
the member table's row column (ruling **R-CC45**).

**It does NOT write ``reconciled_by_id``, and that is ruling R-FV.**  That
column names an ``account_anchor_history`` row -- a balance the owner asserted
by hand -- and a bank line is not one.  What it records, *which declared
balance already contains this row*, is DERIVABLE from the match once a
statement carries the line, where the match is not derivable from it; so this
door stores the fact and leaves the derivation alone.

**RESOLVING and RECORDING are two acts, split in prose at plan step
``bank_import:X-f6a-3c-2`` and in the FILE LAYOUT at ``bank_import:X-f6d-3``.**
:func:`~._resolve.resolve_rows` turns a submission into priced rows under the
owner's own scope and lives in :mod:`._resolve`; :func:`record_match` takes
rows a caller already holds and writes the match.  :func:`accept_match` is the
form door and does both.  Nothing crossed the seam when it became two files --
the resolution half called nothing here and this half calls nothing there --
so what moved is the boundary the paragraph already claimed.

**The split is not tidiness**: ``_create`` creates a purchase
and then records a match naming it, and a row an act has just created cannot be
in a scope derived before it -- measured, all 91 of the developer's creatable
lines were refused as "no longer available to match" the first time a whole
statement ran against one shared derivation.  What that door needed was never a
scope proof (it built the row itself) but the recording, so it now calls the
recording.  **There is still exactly ONE function that writes a match**, which
is what rulings **R-FT** and **R-FV** actually ask for.

**RESOLVING, RECORDING, MOVING and the MONEY GAP are four subjects in four
files.**  :mod:`._resolve` refuses what a submission may not NAME; this module
records the correspondence and sequences the act; :mod:`._moving` pays the
members still planned, through each one's own settle door; and
:mod:`._variance` owns everything about the two sides disagreeing -- measuring
the gap, refusing the gaps that cannot be honestly recorded, and deciding
where a recordable one LANDS (on the member the match attributes it to, or in
the ordinary row a group with no named member mints).  The gap file is plan
step ``bank_import:X-f6d-4``'s and the moving file is
``bank_import:X-gj-3a``'s; **each seam is a subject rather than a line count**,
which the second one has to say twice because a line count is what FORCED it:
every function in ``_variance`` reads the two SUMS and nothing here does, and
every function in ``_moving`` calls a settle verb and nothing here does.

**FOUR refusals live in this module.**  One is about the submission's SHAPE
-- a side with nothing in it -- and reads no figure.  One is about the days the
lines state (:func:`_reject_a_day_no_record_can_show`, step#7252).  The last two are
about what the act did: :func:`_reject_paid_otherwise`, of what it paid each plan at,
and :func:`_reject_read_otherwise`, of what each member reads once it is done.  *(The
count is stated because this arc has shipped a taxonomy that did not add up
before; one added here is what has to change this sentence.  It was FOUR until
plan step ``bank_import:X-f6f``, when the UNDO's left -- :mod:`._release` states
its own now, beside the rest of that subject -- TWO until step#7252, and THREE
between them, until plan step ``credit_card:CC-5-4a-5``'s leaf
5c-2c-1 deleted the refusal of an envelope named beside a purchase inside it
(finding **CC-386**, ruling **R-CC144**, developer 2026-10-05, amending
**bank_import:R-FY**): no door could reach it.  A row holding a purchase is
worth ``$0.00`` to the offer and is never offered (ruling **R-BAL81**), a bill
that has been paid is no candidate itself (:func:`~._valuation.repriced`), the
two building doors name only the money they recorded, and a batch runs every
match before any creation.
:mod:`._resolve` and :mod:`._variance` each state theirs.)*

**Every refusal but the last two fires before anything is written.**  The ids are
re-derived under the owner's own scope (:mod:`._resolve`) and reconciled with the
state the screen showed, the two sides are checked against each other
(:mod:`._variance`), and only then does a settle verb run, the same discipline
``statement_import.record_statement`` states for itself.  What a plan was paid at and
what each member reads with its line joined cannot be asked before, so those two rest
on the batch's savepoint.

**What is ALREADY EXPLAINED is read by the ACT, never by the scope**, so a batch
applying 215 items cannot hand its fourth item a line or a record its third has
just matched (:mod:`._resolve`).

**This door applies no DATE bound, and that asymmetry is deliberate.**  The
proposer refuses to OFFER a pairing outside the row's own window
(``_pairing.within_window``, ruling **R-FY**); the hand-build form on the
review screen exists precisely so an owner may assert a grouping the proposer
would not guess, so refusing one here on a date would refuse the act ruling
**R-FP** reserves to them.  What this door does enforce is the SCOPE: every id
is resolved against the pass's own offer set (:class:`~._scope.ReviewScope`), so
no request can reach a row the screen could not have shown.  Stated because an
adversarial review read the missing bound as an oversight 2026-08-19, which is
what an unstated deliberate asymmetry looks like.

**The settle verbs are the app's own, never restated -- and the dispatch that
chooses between them is** :mod:`._moving` **'s now**, not this module's.  An
ordinary row goes through ``transaction_service.apply_requested_status``, the
route layer's one status entry point; one side of a TRANSFER (a LEG or a
leg's payment) through ``transfer_service`` on the TRANSFER, because every
write of a transfer goes through it (the transfer paragraph of ``CLAUDE.md``'s
Architecture).  A matcher that stamped
``settled_on`` itself would be a fourth settle door, which is exactly what
ruling **R-FA** exists to prevent.  It is restated here rather than deleted
because :func:`record_match` still owns the ORDER those doors run in and the
refusals that must precede them.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import.  It MUTATES and does NOT commit -- the
route owns the unit of work.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.money_writer import Joined, Made, attach
from app.services.status_seam import day_is_in_the_future
from app.services.transfer_legs import leg_of
from app.services.transfer_service import BalanceAnswer
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_MATCHED,
    log_event,
)
from app.utils.money import round_money

from ._cash_back_lines import reject_a_new_row, reject_not_a_redemption
from ._made_transfers import MadeTransfers
from ._moving import TransferActs, move_members
from ._paying_day import paying_days
from ._payment_asks import heard_answers
from ._offers import (
    CandidateRow,
    MatchDays,
    RowKind,
    corrected_purchase_day,
)
from ._sides import MatchSides
from ._variance import (
    DifferenceLanding,
    mint,
    reject_unrecordable,
)
from ._resolve import resolve_lines, resolve_rows
from ._scope import ReviewScope, future_line_refusal
from ._submission import MatchSubmission
from ._valuation import payment_row, repriced

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AcceptedMatch:  # pylint: disable=too-many-instance-attributes
    """What accepting one match did.

    Pylint: too-many-instance-attributes (9/7) -- **nine because a receipt
    for this act has nine things to say**, not because the value wants
    splitting.  The eighth is ``repriced_count``, and it is the one that made
    the panel say *"Nothing moved."* about a rewritten figure until
    2026-08-22; dropping a count to satisfy a limit is how that sentence came
    to be false in the first place.  The ninth is ``residual``, which is the
    only field here naming money the app did not have at all, and the same
    argument covers it: a receipt silent about a row this act CREATED would be
    false in the same way.  ``CandidateRow`` carries the same disable for the
    same reason.

    Attributes:
        match_id: The ``budget.statement_matches`` row recording the act.
        posts_on: The day every member row now records the money as having
            moved.
        amount: The signed figure both sides agreed on.
        settled_count: How many member rows were still Projected and are now
            settled -- the bank's evidence that money moved, applied.
        corrected_count: How many were already settled and had a day moved --
            the posting day, the PURCHASE day (ruling **R-FW**), or both.  The
            two counts partition the rows that changed; a settled row already
            carrying the bank's own posting day and needing no purchase-day
            correction is in neither, and reporting it as "corrected" would
            claim work that did not happen.
        line_count: How many bank lines the act explains.
        repriced_count: How many member rows had their FIGURE moved onto the
            bank's (ruling **R-GD(a)**, plan step ``bank_import:X-f6d-1``).
            **It cuts ACROSS the day partition exactly as ``redated_count``
            does, and for a sharper reason**: a repricing whose row already
            carried the bank's day reports ``unchanged`` on every day count, so
            without this the receipt said *"confirmed what you already had"*
            about a request that had just rewritten what a payment cost.  The
            day counts are silent there and the SENTENCE was false, which is
            worse than the silence ``redated_count`` was added to fix.  Found
            by adversarial design review 2026-08-22.
        redated_count: How many member PURCHASES had their purchase day moved
            onto the bank's (ruling **R-FW**).  **It cuts ACROSS the partition
            above rather than joining it**, and it has to: a purchase that was
            still Projected is reported as ``settled``, so without its own
            count the step's own motivating case -- six purchases typed in one
            bookkeeping session, none of them settled -- would re-date silently
            and the receipt would say only that a row was marked as having
            happened.  The two largest moves measured on the developer's own
            data, 40 and 59 days, are exactly that case.  Found by two
            independent adversarial reviews 2026-08-18.
        residual: The signed difference this act recorded as an ordinary
            uncategorized row, or ``None`` where the two sides already agreed
            (plan step ``bank_import:X-f6d-4``, ruling **R-FN**).  **A FIGURE
            rather than a count**, and the counts beside it are why: a match
            records at most one residual, so a count could only ever be 0 or
            1, and what the owner needs told is HOW MUCH money this act put
            into the Uncategorized bucket.  It is also the only field here
            naming money the app did not hold at all -- every other one
            re-dates or re-prices a row that already existed.
    """

    match_id: int
    posts_on: date
    amount: Decimal
    settled_count: int
    corrected_count: int
    line_count: int
    redated_count: int
    repriced_count: int
    residual: "Decimal | None"


def _reject_empty_side(
    lines: "list[BankStatementLine]", rows: "list[CandidateRow]",
) -> None:
    """Refuse a match missing either half.

    A match is a claim that two things are the SAME movement, so one thing is
    not a match: a bank line with no app row is what plan step
    ``bank_import:X-f6a-3b`` turns into a purchase, and an app row with no bank
    line is a row the statement did not show.

    Args:
        lines: The submitted bank lines.
        rows: The submitted app rows.

    Raises:
        ValidationError: When either side is empty.
    """
    if not lines or not rows:
        raise ValidationError(
            "A match needs at least one statement line and at least one row "
            "from your budget.  Nothing was changed."
        )


def _reject_a_day_no_record_can_show(
    rows: "list[CandidateRow]", days: MatchDays,
) -> None:
    """Refuse lines whose days no record can be read by, before anything is written.

    A recorded row is matched without being written (step#7252), so no door it would have
    gone through grades the bank's days.  Two are refused:

    * **a posting day still to come**: the money has not moved, and a balance counting from
      that day would read as if it had never left;
    * **a purchase the lines refute** (:func:`~._offers.corrected_purchase_day`) **that they
      date after they posted**: money cannot be spent after the bank took it, so they say no
      day it was bought.  A day he gives it on or before the posting one is not refuted, so
      that is the way on.

    Args:
        rows: The rows the match's lines explain.
        days: The days the lines state.

    Raises:
        ValidationError: As above.
    """
    if day_is_in_the_future(days.posts_on):
        raise ValidationError(f"{future_line_refusal(days.posts_on)}  Nothing was changed.")
    if days.happened_on <= days.posts_on:
        return
    for row in rows:
        if corrected_purchase_day(row, days) is not None:
            raise ValidationError(
                f"Your bank says {row.name} was bought on {days.happened_on.isoformat()} and "
                f"that it took the money on {days.posts_on.isoformat()}, which is before "
                "that, so it does not say when you bought it.  Nothing was changed.  Change "
                f"the day you bought it to {days.posted_first.isoformat()} or earlier, then "
                "match it."
            )


def _would_read(
    member: CandidateRow, reviewed: Decimal, reads: Decimal | None, because: str,
) -> ValidationError:
    """Return the refusal of a match that leaves *member* at another amount than was reviewed.

    Args:
        member: The member, as the match records it.
        reviewed: The amount the owner agreed to for it, signed into the account.
        reads: What it would come to, or ``None`` for nothing.
        because: What moved it, to follow the word "because".
    """
    amount = "nothing" if reads is None else f"{reads:+,.2f}"
    return ValidationError(
        f"{member.name} would not read as you reviewed it: {reviewed:+,.2f} on this page, and "
        f"{amount} once matched, because {because}.  This match was not made.  Reload the page "
        "and check each amount before you match it again."
    )


def _reject_paid_otherwise(
    rows: "list[CandidateRow]", members: "list[CandidateRow]", landing: DifferenceLanding,
) -> None:
    """Refuse a match that paid a plan at another amount than was reviewed for it.

    **Paying one item can move another's price.**  One Apply matches a bill on the card at the
    bank's figure and, after it, the card's worked-out payment, which the bill's new figure
    raised (task#2859; ``_scope`` says why the pass cannot see it).  The settle booked the new
    price, and the record keeps what it booked, so an undo would show an amount neither the
    bank nor the owner gave it.

    **Asked before the line is joined**, since from then on a record alone on its line reads
    the line's amount whatever it was booked at.  A record that was there before the match is
    not asked: nothing was written on it.

    Args:
        rows: The rows the match was reviewed with.
        members: Those rows as their records, in the same order.
        landing: Where the difference landed.

    Raises:
        ValidationError: Naming the first such plan and both amounts.  The act's other
            writes go with it: its caller rolls the item back.
    """
    for row, member in zip(rows, members, strict=True):
        reviewed = landing.agreed_for(row)
        if not row.kind.names_an_entry and (
            round_money(member.cash_amount) != round_money(reviewed)
        ):
            raise _would_read(
                member, reviewed, member.cash_amount,
                "something matched just before it changed what it comes to",
            )


def _reject_read_otherwise(
    scope: ReviewScope, members: "list[CandidateRow]", agreed: "list[Decimal]",
) -> None:
    """Refuse a match a member of which reads another amount than it was reviewed at.

    Asked once the lines are joined, of each member by itself (step#7252).  **Their sum says
    nothing any more**: one of them takes whatever the others leave of the bank's figure
    (:func:`_takes_the_rest`), so they always add up, and what is wrong is wrong in one of
    them and made up for in another.

    **What parts one from what was reviewed is a transfer sharing a line on each of its
    accounts.**  Neither line says how much it moved, so what it stores is taken for it
    (``app.models._line_word``).  Where a difference on the first line fell on it, that is
    another amount than its page shows, and the item taking the rest here would be out by as
    much.

    **Every member is read again rather than such transfers looked for**, since a list of what
    moves a row is a guard the next unlisted one reopens.  An act names one to four.

    Args:
        scope: The pass, for the calendar and basis a row is read with.
        members: Each member as the match recorded it.
        agreed: The amount reviewed for each, in the same order, signed into the account.

    Raises:
        ValidationError: Naming the first such member and both amounts.  The act's other
            writes go with it: its caller rolls the item back.
    """
    for member, reviewed in zip(members, agreed, strict=True):
        now = repriced(member, scope.calendar, scope.basis, scope.account_id)
        reads = None if now is None else now.cash_amount
        if reads is None or round_money(reads) != round_money(reviewed):
            raise _would_read(
                member, reviewed, reads, "of what else shares its bank lines",
            )


def _named_records(members: "list[CandidateRow]") -> tuple[int, ...]:
    """Return the ids of the records a match names, in order.

    A record of money that moved, always (ruling **R-CC43**): the caller has already read
    a ticked plan back as the payment its settle wrote (:func:`_as_recorded`).

    Args:
        members: The match's rows as it will record them.

    Returns:
        Their ids, as ``money_moved.Side.id`` names them.

    Raises:
        RuntimeError: When a plan reaches this unconverted, whose id would name some other
            record: a programming error.
    """
    for row in members:
        if not row.kind.names_an_entry:
            raise RuntimeError(
                f"A match member must be a movement; {row.kind.value} "
                f"{row.row_id} reached the writer unconverted."
            )
    return tuple(row.row_id for row in members)


def _takes_the_rest(
    rows: "list[CandidateRow]",
    members: "list[CandidateRow]",
    landing: DifferenceLanding,
) -> CandidateRow:
    """Return the member that takes what the others leave of the bank's figure.

    The one the difference landed on, since its amount is the bank's less the others
    already.  Where nothing differed and several rows were ticked, no act says which: they
    come to what the bank says as they stand, so the newest record does as well as any.

    Args:
        rows: The rows the match was reviewed with.
        members: Those rows as their records, in the same order, then the row made for a
            difference that landed on none of them.
        landing: Where the difference landed.

    Returns:
        One of *members*.
    """
    if len(members) > len(rows):
        return members[-1]
    if landing.on_row is not None:
        landed = (landing.on_row.kind, landing.on_row.row_id)
        for row, member in zip(rows, members, strict=True):
            if (row.kind, row.row_id) == landed:
                return member
    return max(members, key=lambda member: member.row_id)


def _as_recorded(row: CandidateRow, scope: ReviewScope) -> CandidateRow:
    """Return *row* as the act will RECORD it: a ticked plan as the payment it now holds.

    Plan step ``credit_card:CC-5-4a-1``, ruling **R-CC43**.  Money already
    recorded passes through.  A planned bill or transfer was one when the screen
    offered it, and :func:`~._moving.move_members` has since settled it through
    its own door, so it holds the payment that settle wrote; that payment is the
    subject the act names, built by the constructor the offer set would have used
    had the plan been paid when the screen was drawn.

    **It reads back rather than assumes**, and it cannot fail to find the payment
    on any path this door admits: a plan the offer set prices at ``0`` is never a
    candidate, and the bank's figure for a member is refused at ``0`` before any
    settle runs (:func:`~._variance.reject_unrecordable`).

    Args:
        row: A member :func:`~._moving.move_members` has just moved.
        scope: The pass, for the calendar the candidate is built with and the
            account whose screen it is on.

    Returns:
        The member to record.

    Raises:
        RuntimeError: When a settled plan holds no payment a match could name
            (:func:`~._valuation.payment_row`): a broken invariant rather than a
            state an owner can reach.
    """
    if row.kind.names_an_entry:
        return row
    # The payments a settle wrote are staged and need their ids: the member
    # names one by id, and what each reads after the join is asked by id.
    db.session.flush()
    if row.kind is RowKind.LEG:
        plan = leg_of(
            db.session.get(Transfer, row.transfer_id), scope.account_id,
        )
    else:
        plan = db.session.get(Transaction, row.row_id)
    return payment_row(plan, scope.calendar)


@dataclass(frozen=True)
class MatchContent:
    """What ONE act is MADE OF, as the writer takes it.

    A parameter object rather than four more positional arguments (plan step
    ``bank_import:X-f6f``): :func:`record_match` reached six when the created
    rows joined it, and this project's rule for a public function past the
    bound is to name what the arguments are collectively rather than to
    disable the check.  They are collectively one thing -- the two sides of a
    correspondence, plus what the caller made and what the owner agreed to --
    where *scope* is whose pass this is, which is not content.

    Attributes:
        lines: The bank lines this match explains, already scoped by
            :func:`~._resolve.load_lines`.
        rows: The app rows that explain them, already priced -- resolved by
            :func:`~._resolve.resolve_rows` or built by the door that created
            one.
        created: What the caller brought into existence for this act (ruling
            **R-GG**).  ``()`` is what the form door passes: a submission
            names rows that already existed.  A group's minted residual is
            :func:`record_match`'s own, and joins these on the way to the
            writer.
        residual: The difference the owner reviewed and agreed to record, or
            ``None`` -- which is what every caller but the form door passes,
            because a door that BUILT its row built it at the bank's own figure
            and has no difference to explain.
        attributed: Which member the difference BELONGS to, as a
            ``(kind, row_id)``, or ``None`` where nothing says (plan step
            ``bank_import:X-gj-3a``).  It travels beside :attr:`residual`
            because the two are one decision seen from two sides -- *how much*
            and *whose* -- and a door given one without the other would be
            deciding the second itself.

            **The two building doors pass ``None`` and cannot pass anything
            else**: each names exactly one row, where ruling **R-GD(a)**'s
            determinacy answers the question.  It is the SUBJECT key rather
            than the reviewed row :class:`~._submission.MatchSubmission`
            carries, because by this tier the rows have been resolved and
            re-priced and the reviewed state has already done its work.
        answers: What the owner said of each payment into a card among
            :attr:`rows`, by transfer id
            (:attr:`~._submission.MatchSubmission.answers`).  Empty from the
            building doors, whose rows were just made and hold no unpaid payment.
        openings: What the owner said of the balances each transfer's accounts were
            opened with, by transfer id
            (:attr:`~._submission.MatchSubmission.openings`).  Empty from the building
            doors too: the Transfer button asks before it makes one.
    """

    lines: "list[BankStatementLine]"
    rows: "list[CandidateRow]"
    created: tuple[Made, ...] = ()
    residual: "Decimal | None" = None
    attributed: "tuple[RowKind, int] | None" = None
    answers: "dict[int, BalanceAnswer]" = field(default_factory=dict)
    openings: "dict[int, tuple[BalanceAnswer, ...]]" = field(default_factory=dict)


def record_match(
    scope: ReviewScope,
    content: MatchContent,
    *,
    filed_at_import: bool,
) -> AcceptedMatch:
    """Record that these bank lines ARE these app rows, and move the day.

    **The ONE function that writes a match**, and the half of the old
    ``accept_match`` that does not care where its rows came from (plan step
    X-f6a-3c-2).  Its three callers hold their rows for different reasons:
    :func:`accept_match` resolved them from submitted ids under the pass's
    scope, and :func:`~._create.create_purchase_from_line` and
    :func:`~._income.record_income_from_line` just created the one each
    names.  All reach the same guards, the same day derivation, the same
    settle verbs and the same record, which is what rulings **R-FT** and
    **R-FV** ask for.

    **It takes no claims since plan step ``credit_card:CC-5-4a-5``'s leaf
    5c-2c-1** (finding **CC-386**, ruling **R-CC144**): the one refusal here
    that read them, an envelope named beside a purchase inside it, is deleted
    as unreachable (module docstring), and each caller's claims already
    narrowed the lines and rows it hands in.

    The order its refusals have to happen in: both sides are checked for
    presence; a line the card calls cash back for being matched to its
    redemptions alone, and for leaving no row over outside them
    (:mod:`._cash_back_lines`, task#6256: asked here so that every door that
    writes a match asks it); both sides for what their difference means
    (:func:`~._variance.reject_unrecordable`); then the EARLIEST of the bank
    days is checked against the day the account's books open
    (:meth:`~._scope.ReviewScope.reject_line_before_books_open`, plan step
    **balance:X-f3c-2b-2b**), which is the one refusal a settle door cannot
    make for it; then the paychecks this act places by, each of which can
    refuse: a minted residual's, and that of a transfer the Transfer button
    made, which matching its paying account's line moves (ruling#5260,
    :mod:`._paying_day`); then what he says of each payment into a card
    (ruling#6760, :mod:`._payment_asks`); and only then does any settle door run.  The order
    the MEMBERS move in is :func:`~._moving.move_members`'.

    **A transfer the Transfer button made is read once, before any write**
    (:class:`~._made_transfers.MadeTransfers`): its record says where the
    transfer moves, and once the act's last write is done the record is
    RESTAMPED at the revision this match left the transfer, where it was
    still current (ruling#5259), so the undo does not read this match's own
    writes as the owner's edit.

    **A GROUP's difference is a MEMBER this function mints**, not an exception
    to the balance it checks (plan step ``bank_import:X-f6d-4``, ruling
    **R-FN**).  Where several rows explain one line and fall short of it, the
    shortfall is money the bank moved that no row of the owner's accounts for,
    so it is recorded as an ordinary uncategorized row and joins the match --
    and ``Sigma(lines) == Sigma(members)`` then holds BY CONSTRUCTION rather
    than by a refusal.  It is minted AFTER every refusal has fired, so the
    module's own promise that a refused match leaves the database exactly as it
    was is kept without depending on the batch's savepoint.

    **The minted row does NOT go through** :func:`~._moving._apply_day`, and that is
    about the RECEIPT rather than about the write.  It is born on the bank's
    own day, so passing it through would report it as one more row "marked as
    having happened" -- claiming the bank's evidence was applied to a record
    the owner already had, when this act is the only reason the record exists.
    It settles through the same verb ``_moving._apply_day`` uses
    (:func:`~._variance.mint`), so there is still no fourth settle door, and it
    is reported as its own figure on :attr:`AcceptedMatch.residual`.

    Does NOT commit -- the caller owns the session boundary.

    Args:
        scope: The pass, which is the ONE statement of whose account this act
            is on and which carries the pay calendar a minted residual is
            placed by.  **It was ``owner_id`` and ``account_id`` until plan
            step X-f6d-4**: both callers already held a scope and passed its
            two fields, so the pair was a second spelling of it that a caller
            could get out of step with the rows it priced.
        content: What this act is made of (:class:`MatchContent`) -- the two
            sides, what the caller created, and the difference the owner
            agreed to.
        filed_at_import: Whether an import performed this act with no press
            rather than a person ticking it (ruling **R-GT**).  **Keyword-only,
            required, and with no default anywhere on this path**: the fact it
            records is who consented, and a door added later that simply did
            not think about consent would, under a default of ``False``, record
            that the owner had given it.  The one value this app cannot afford
            to infer is the one it would infer.  :func:`accept_match` states
            ``False``, and the two ADD doors pass their pass's own
            (:attr:`~._adding.AddPass.filed_at_import`).

    Returns:
        The :class:`AcceptedMatch`.

    Raises:
        ValidationError: On any of this function's refusals or a settle door's.
            A 400: every one of them is reachable by an ordinary owner working
            from a stale page.
    """
    lines, rows = content.lines, content.rows
    _reject_empty_side(lines, rows)
    reject_not_a_redemption(lines, rows, scope)
    # ONE derivation of what the two halves come to, for the whole act -- the
    # refusal below and the residual it may let through are the same
    # subtraction, and summing money twice on the two sides of a gate is this
    # arc's own root cause 1.
    sides = MatchSides.of(lines, rows)
    # **DERIVED BEFORE THE REFUSALS AND HANDED TO THEM**, which is the whole
    # of why it moved up from below :func:`MatchDays.of` (plan step
    # ``bank_import:X-gj-3a``, second pass).  One of those refusals is about
    # the landing itself -- a member whose own row cannot hold the figure the
    # bank leaves it -- and a refusal derived after the first settle verb has
    # run would be caught, if at all, by an invariant guard reporting a drift
    # that did not happen.  It writes nothing and reads nothing, so deriving
    # it first costs a subtraction.
    #
    # **It is ALSO what makes the two remedies exclusive.**
    # :class:`~._variance.DifferenceLanding` names a member exactly where the
    # difference is attributable to one and names none exactly where it is
    # not, so correcting a row and minting a member for the same gap is
    # unrepresentable rather than merely avoided.  A first version of plan step
    # ``bank_import:X-f6d-4`` gated the mint on the owner's consent alone, and
    # a one-row match carrying one then did BOTH -- the row corrected to the
    # bank's figure and the same difference booked again to Uncategorized.
    #
    # **It was ``bank_cash_for(sides, rows)`` until plan step
    # ``bank_import:X-gj-3a``**, which is the same rule over a wider set: that
    # function answered the bank total for a lone row, and the bank total is
    # what a lone row is left when nothing else is ticked.  What is new is the
    # middle arm -- a match naming SEVERAL rows and one member to carry the
    # gap, which is ruling **R-HT(b)**'s *onto a named row, re-pricing it*.
    landing = DifferenceLanding.of(sides, rows, content.attributed)
    reject_a_new_row(lines, sides, landing, scope)
    reject_unrecordable(rows, sides, content.residual, landing)

    # THE LATEST bank day for the posting, the EARLIEST stated day for the
    # purchase -- derived ONCE for the whole act, so no two members can be moved
    # onto two answers to the same question.  See :class:`MatchDays` for why the
    # two ends are opposite.
    days = MatchDays.of([line.days for line in lines])

    # **The EARLIEST posting day, against the day this account's books open**
    # (plan step **balance:X-f3c-2b-2b**, finding **N-383**).  Asked here
    # because ``posted_first`` is what it needs and this is the first line at
    # which that exists -- and before ``_moving.move_members``, which is the first
    # thing in this function that writes.
    #
    # **``posted_first`` and never ``posts_on``, and the difference is the
    # whole defect.**  Every member settles on the LATEST of the bank days, so
    # a group holding one pre-opening line and one later line settles after
    # the books open and clears ``reject_movement_before_books_open``
    # untouched -- while the pre-opening line's money is already inside the
    # opening equity, and is now inside a settled row as well.  Measured on a
    # restored production clone 2026-08-31: lines of 2026-03-26 (`-$15.96`)
    # and 2026-08-17 (`-$64.04`) matched to one `$80.00` envelope were
    # ACCEPTED against books opening 2026-03-26 at `$689.16`.  A one-line
    # match refuses today only because ``max`` over one line is that line's
    # own day, which is an accident of the derivation and not a rule.
    scope.reject_line_before_books_open(days.posted_first, "this match")
    _reject_a_day_no_record_can_show(rows, days)

    # **The residual's PAY PERIOD is resolved here, before any member moves**,
    # because that lookup can refuse: a line posted past the owner's last SAVED
    # pay period reaches this door (the review screen splits off only the
    # lines BEFORE the calendar opens and the ones the books cannot hold,
    # neither of which is a day PAST the horizon), and a refusal raised
    # after the settle verbs
    # had run would leave written work behind -- which this module's own
    # promise says it does not, savepoint or no savepoint.  Found by
    # adversarial financial review 2026-08-23.
    residual_period = (
        scope.period_holding(days.posts_on, "the difference on this match")
        if landing.mints_a_row and sides.difference
        else None
    )
    # **Where a transfer the Transfer button made MOVES, resolved here for the
    # residual's reason** (ruling#5260): matching the paying account's line
    # moves such a transfer to the paycheck holding that line's day, and that
    # lookup can refuse too, as an argument resolved before ``move_members``
    # writes anything.  Its record is read BEFORE the writes, which is when
    # whether its revision is still current can be told.
    made = MadeTransfers.among(scope, rows)

    moved = move_members(
        scope, rows, landing, days,
        TransferActs(
            moves=paying_days(scope, made, days),
            heard=heard_answers(scope, content, days, landing, made),
        ),
    )
    # **AFTER the member rows have moved, and that ordering is deliberate.**
    # A settle verb can still refuse -- a future day, a posting day before its
    # purchase -- and a row minted before one did would be a record of money
    # nobody accepted, left behind by an act that never happened.
    #
    # **What a settle verb writes can move a member's price, and a first
    # version of this comment claimed it could not.**  That claim is the one
    # ``_scope`` and ``_resolve`` both record as MEASURED FALSE on 2026-08-19:
    # settling a matched purchase re-derived a SIBLING CC Payback's amount
    # then, a row no reading of a parent and its own purchase saw, and
    # settling a bill on a card moves the card's worked-out payment now.  So
    # each member is asked again below rather than argued about.  Found by two
    # independent adversarial reviews 2026-08-23.
    minted = (
        mint(sides.difference, residual_period, scope, lines, days)
        if residual_period is not None
        else None
    )
    # **What the act RECORDS is the MOVEMENTS** (ruling **R-CC43**): every
    # ticked row has settled by now and holds the covering movement its
    # settle wrote, and that movement -- not the row -- is the member.
    members = [_as_recorded(row, scope) for row in rows]
    _reject_paid_otherwise(rows, members, landing)
    if minted is not None:
        members.append(minted.payment)
    # **What it names and what it made are not the same set** (ruling **R-GG**).
    # The records it names are ONE movement, so their amounts have to add up;
    # what it made includes an envelope, which naming beside its own purchase
    # would count twice, and a transfer, named only as its payment here.
    match_id = attach(Joined(
        account_id=scope.account_id,
        owner_id=scope.owner_id,
        line_ids=tuple(line.id for line in lines),
        side_ids=_named_records(members),
        filed_at_import=filed_at_import,
        made=(
            content.created if minted is None
            else (*content.created, minted.created)
        ),
        still_unedited=made.current,
    ), rest_side_id=_takes_the_rest(rows, members, landing).row_id)
    _reject_read_otherwise(scope, members, [
        *(landing.agreed_for(row) for row in rows),
        *(() if minted is None else (sides.difference,)),
    ])

    accepted = AcceptedMatch(
        match_id=match_id,
        posts_on=days.posts_on,
        amount=sides.bank,
        settled_count=moved.outcomes.count("settled"),
        corrected_count=moved.outcomes.count("corrected"),
        line_count=len(lines),
        redated_count=moved.redated_count,
        repriced_count=moved.repriced_count,
        residual=None if minted is None else sides.difference,
    )
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_MATCHED, BUSINESS,
        "A bank statement's lines were matched to the rows they explain.",
        user_id=scope.owner_id,
        account_id=scope.account_id,
        match_id=accepted.match_id,
        posts_on=days.posts_on.isoformat(),
        happened_on=days.happened_on.isoformat(),
        line_count=accepted.line_count,
        row_count=len(members),
        settled_count=accepted.settled_count,
        corrected_count=accepted.corrected_count,
        redated_count=accepted.redated_count,
        repriced_count=accepted.repriced_count,
        residual=None if minted is None else str(sides.difference),
    )
    return accepted


def accept_match(
    submission: MatchSubmission, scope: ReviewScope,
) -> AcceptedMatch:
    """Record that the SUBMITTED bank lines ARE the SUBMITTED app rows.

    The form door: it turns ids into scoped, priced subjects and hands them to
    :func:`record_match`.  Nothing a request posts can reach a row the review
    screen could not have shown, because both sides are read under the same
    *scope* the screen was rendered from.

    Does NOT commit -- the caller owns the session boundary.

    Args:
        submission: What the owner accepted -- the ids, the state each row was
            REVIEWED in, and what they agreed to about the difference
            (:attr:`~._submission.MatchSubmission.consent`).
        scope: The pass's derived offer set (:class:`~._scope.ReviewScope`).
            **Required rather than defaulted**: a door that could build its own
            is a door a batch will accidentally call 215 times, which is the
            12.88 minutes plan step X-f6a-3c-2 exists to remove.  **It is also
            the ONE statement of whose account this is** -- the submission
            names only WHAT, never WHOSE, so no id here can be scoped by one
            account and written against another.

    Returns:
        The :class:`AcceptedMatch`.

    Raises:
        ValidationError: On any refusal of this door's or a settle door's.
    """
    return record_match(
        scope,
        MatchContent(
            # The lines AS THE SCREEN SHOWED THEM (ruling **R-BI14**): the
            # locked read, then the reviewed day reconciled against it.
            lines=resolve_lines(submission, scope.account_id, for_write=True),
            rows=resolve_rows(submission, scope),
            # **Nothing, and that is the form door's whole character**: it
            # names rows the owner already had.  The one row this act can
            # bring into existence is a GROUP's residual, and
            # :func:`record_match` mints that itself.
            #
            # **The figure and the member are two halves of ONE submitted
            # value** (plan step ``bank_import:X-gp``), read apart here
            # because the writer takes the figure it compares and the subject
            # it lands on as two facts.  ``resolve_rows`` above has already
            # refused a submission whose consent names a row that is not one
            # of its own, so the subject names a member of ``rows`` by
            # construction, and the landing :func:`record_match` derives from
            # it is the one the option the owner ticked was labelled with.
            residual=(
                None if submission.consent is None
                else submission.consent.figure
            ),
            attributed=submission.attributed_subject,
            answers=submission.answers,
            openings=submission.openings,
        ),
        # A TICK, always: this door exists because a person reviewed a proposal
        # and pressed Apply (ruling **R-FP**, amended by **R-GH** for the
        # CREATE class only).  No import reaches it.
        filed_at_import=False,
    )
