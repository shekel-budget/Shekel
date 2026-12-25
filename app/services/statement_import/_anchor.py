"""Which day is a stated balance the balance FOR, where its file cannot say?

**This serves a source whose header names only the day of the export**
(:attr:`~._adapters.SourceAdapter.balance_day_is_exact` ``False``), which is
SECU's checking CSV and no other.  A source that states its balance's own day has
nothing to work out, and :mod:`._stated_day` places it; what both hand back
(:class:`ImportedBalance`) is here, and so is the release, which reaches the
placements worked out here and no others.

**SECU states its balance as of the EXPORT INSTANT and labels it with the
export's own day, so the day on the header is not the day the figure is for.**
Measured on the developer's own SECU exports: the 2026-08-21 file reads
``Balance as of 08/21/2026,2501.310000`` while its last line is 08-18 and
``2501.31`` is 08-18's closing; the 2026-08-16 file reads ``$4,747.63``, which
is 2026-08-13's closing, over a list containing two 2026-08-14 lines worth
``-$1,006.72``.  Ruling **R-GF**, plan step ``bank_import:X-f6e-1``.

**So the claim and the day it is for are two facts, and the LINES solve the
second.**  Given a known opening -- the balance before the file's first line --
the stated figure is effective at day ``d`` exactly when::

    stated - sum(lines posted on or before d) == opening

over the candidates ``{the day before the declared window} + {every line
day} + {the day the window ends, or the day the header names if earlier}``,
bounded above by the day the header itself names.  **The line days and the
stated day, NOT every day of the window** (ruling **R-BAL74**, amending
**R-BAL71**'s candidate clause; developer 2026-09-18 on X-f6b-1's adversarial
review).  The build's first cut took EVERY day of the window and named the
LATEST satisfying one, which put a figure that lags its file onto the last QUIET
day after the line it is the closing of -- and that is money, not naming: the
cash walk treats an app row settled on or before a level's day as already inside
the bank's figure, so on the developer's own 08-16 lag shape over a weekend a
purchase settled on the Saturday was absorbed into Friday's closing and Monday's
derived balance read `$25.00` high until the next assertion.  Found by
adversarial review 2026-09-18.

**This module places a figure on a day and says nothing of how firmly it is
held.**  That turns on which other balances stand and on the lines between them,
so it is worked out from the record each time it is asked (:mod:`._evidence`,
**ruling#5086**).  Until then the solve minted a label as it placed, the weakest
link in the chain behind the opening, and the label outlived the balance it had
been checked against (**finding#4894**).

**A file may legitimately state a balance NO day of its own explains**, and
that is measured rather than allowed for: a DATE-RANGE export states the
CURRENT balance, not the range's closing.  The developer's own
2026-01-02..2026-03-31 export, pulled 2026-08-23, reads
``Balance as of 08/23/2026,2459.600000`` -- 145 days past its last line and
`$255.41` from the `$2,715.01` its 139 lines imply.  Such a file records its
CLAIM with no anchor, which is the honest absence rather than a guess.

**Only a file that contradicts ITSELF is refused**, and that needs no evidence
from outside it: a per-line running balance states what the account held on
every day the file covers, so a header the chain reaches on no such day is a
file disagreeing with itself.  An earlier draft refused on a mismatch against
RECORDED history too, and an adversarial review reproduced it rejecting an
honest export while blaming the file for the app's own stale anchor.

**An anchor placed here is a conclusion drawn from lines, so the doors that
CHANGE lines release it** (:func:`release_anchors_from`).  Recording a line inside the
unbroken stretch of days that were imported when an anchor was worked out
means that anchor was solved without it; deleting an import means the lines it
was solved against are gone.  Both were reproduced as silently wrong openings
-- `$150.00` on the delete path -- before the release existed.  A line outside
that stretch changes nothing the anchor rests on, and releases nothing
(:class:`LineChange`, **ruling#4890**).  Releasing rather than re-solving
is deliberate: the next import re-establishes an anchor from evidence that is
present, where a re-solve would be the app inferring its way around facts that
moved underneath it.

**A placed anchor is a LEVEL, and a release is an APPENDED withdrawal** (plan
step ``balance:X-bj-1``, rulings **R-IS** and **R-JN**).  The solved day was a
column on ``budget.statement_imports`` until that step, nulled by UPDATE to
release; it is a row in the level relation
(:class:`~app.models.account.AccountAnchorHistory`, ``statement_import_id``
set, its amount locked to the file's own claim by key) beside the owner's
true-ups, and a release is an :class:`~app.models.anchor_release.AnchorRelease`
naming the level and the import whose lines undercut it.  A level STANDS when
no release names it; :func:`~._balance.bank_levels` is the one read of that,
and :func:`~._balance.standing_bank_levels` its narrowing.  What this bought: the badge on
the statements page can name a release's cause (finding **BAL-485**), and the
relation is append-only at the database tier as its siblings are.

**Deriving a balance from a recorded anchor is :mod:`._balance`'s**, not this
module's, and the split is the walk/fold one the cash side already pays for: a
FOLD is a balance, a walk is a fact.  This module decides which DAY a claimed
figure is for; that one turns a settled anchor plus the recorded lines into a
balance for any day, and :func:`window_opening` is one of its two
readers.  Keeping the arithmetic there is what stops the report added at plan
step ``bank_import:X-f6e-2`` becoming a second statement of it.

Services-boundary discipline: no Flask import, no clock read.  It DOES query,
which is :mod:`._identity`'s shape in this package and for the same reason: the
recorded-history half of one subject is not a different subject.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum

from app.enums import StatementBalanceEvidenceEnum
from app.extensions import db
from app.models.anchor_release import AnchorRelease

from ._balance import (
    BankAnchor,
    BankBalances,
    Placement,
    fold_bank_balances,
    placements_of,
    standing_bank_levels,
    walk_rank,
)
from ._errors import StatementBalanceUnexplained
from ._integrity import opening_balance
from ._line import ParsedStatement

_ONE_DAY = timedelta(days=1)


class DayFinding(Enum):
    """What an import found out about the day a stated balance is for.

    One answer rather than several to infer from: the receipt words each of the
    seven differently, and warns on some.  The first three PLACED the balance.

    Attributes:
        STATED: The source states the balance's own day, and the file covers it.
        WORKED_OUT: The lines solved it against a balance already known.
        ASSUMED: Nothing recorded could check it, so the file's last day was
            taken: a guess, which earns a warning (ruling **R-GN**).
        BEFORE_THE_FILE: Dated too early for the file to vouch for
            (**finding#5090**).
        AFTER_THE_FILE: The source states the balance's own day, and it is later
            than any the file covers (**ruling#5117**).
        BEYOND_A_GAP: A span nobody imported lies between the file and every
            recorded balance (:class:`CoverageGap`).
        UNRECONCILED: A recorded balance reached the file, and no day of it
            agreed (:class:`Disagreement`).
    """

    STATED = "stated"
    WORKED_OUT = "worked_out"
    ASSUMED = "assumed"
    BEFORE_THE_FILE = "before_the_file"
    AFTER_THE_FILE = "after_the_file"
    BEYOND_A_GAP = "beyond_a_gap"
    UNRECONCILED = "unreconciled"


@dataclass(frozen=True)
class PlacementRelease:
    """Why a placed figure no longer stands, as the statements page shows it.

    A reading of one :class:`~app.models.anchor_release.AnchorRelease` (plan
    step ``balance:X-bj-1``, finding **BAL-485**): the badge that read *not
    placed* for a figure the app itself had withdrawn could not name the
    cause, because the release was an UPDATE that kept nothing.  It is a row
    now, and this is what the page reads off it.

    Attributes:
        placed_on: The day the figure HAD been placed on -- the withdrawn
            level's own ``observed_on``, which the level relation keeps
            because a release edits nothing.
        by_file_name: The file of the import whose fresh lines undercut the
            level, or ``None`` when what changed them no longer exists -- a
            delete released this level, the releasing import was itself
            deleted since, or one line was removed on its own (step#1241).
            Those are the only three events that leave the cause unnamed, so
            ``None`` is a fact and not a gap.
        lines_changed_from: The earliest day whose recorded lines changed;
            what the badge names when the import cannot be.
        released_at: When the release was recorded.
    """

    placed_on: date
    by_file_name: "str | None"
    lines_changed_from: date
    released_at: datetime


@dataclass(frozen=True)
class Disagreement:
    """The recorded balance a file's own does not agree with.

    What the receipt names so the owner can judge which of the two files is
    wrong (task#5054).  **What it means for the file turns on its source**:

    * One whose day has to be worked out was placed NOWHERE because of it, and
      it is known at the resolve (:func:`resolve_anchor`).  A first import whose
      own stated balance is wrong is placed, since nothing can check it, and
      every right file after it is then refused a place.
    * One that states its own day is placed all the same (**ruling#5117**), and
      this is read off the record once the import is in it
      (:func:`~._stated_day.disagreement_on_record`).

    Attributes:
        recorded: The other balance, and the statement that stated it.
        on: The day the two figures are compared: the day the file's balance is
            on, or the last it could be stating it for
            (:func:`_day_stated_for`).
        comes_to: What :attr:`recorded` comes to at the end of that day, over the
            lines.
        still_stands: Whether :attr:`recorded` stands once the import is
            recorded.  ``False`` when the file adds a line that balance was
            worked out without, which withdraws it
            (:func:`release_anchors_from`): there is then nothing for the owner
            to delete.  ``True`` on the plan, before anything is written.
    """

    recorded: BankAnchor
    on: date
    comes_to: Decimal
    still_stands: bool = True


@dataclass(frozen=True)
class ImportedBalance:
    """A file's balance CLAIM and what the import made of it, as one value.

    **Two of its fields are the claim's own columns, one is the level row's,
    and their nullability is the schema's** (plan step ``balance:X-bj-1``):
    ``ck_statement_imports_stated_balance_paired`` holds the claim together,
    and a placed figure is a :class:`~app.models.account.AccountAnchorHistory`
    row whose ``observed_on`` is NOT NULL, so :attr:`effective_on` is ``None``
    exactly when no level stands.  One value rather than a parameter per fact
    threaded through the door, its receipt and the page, because every one of
    those surfaces needs the same facts together.

    **:attr:`finding` is stored NOWHERE and that is a stated limit rather
    than an oversight** (plan step ``bank_import:X-gc``).  It
    records HOW this import reached its day, which only the import knows, and
    most of it is not derivable afterwards: an assumed day is
    ``min(declared_end, stated_balance_on)``, and a worked-out day can land on
    that same value by coincidence, so a reader comparing the stored columns
    would call a proven placement a guess.  So the receipt -- which holds this
    value -- can say it and the imports TABLE, which reads stored rows, cannot.
    Giving it a column is a schema decision this step did not take.  **Only a
    balance dated outside its file's days says so in the stored columns**
    (:func:`dated_outside`), and the table names that much.
    :attr:`disagreement` is the same kind of fact for the same reason (plan
    step ``bank_import:X-f6b-2``, ruling **bank_import:R-BI35**).

    Attributes:
        stated: The figure the file's header claims, verbatim.
        stated_on: The day that header names: the EXPORT's day, or the balance's
            own where the source states it (:mod:`._stated_day`).
        effective_on: The day the figure IS the balance for, or ``None`` where
            the import placed it on none.  NOT a copy of :attr:`stated_on`: on
            the developer's 2026-08-16 SECU export the two are three days apart,
            and on his 2026-01-02..2026-03-31 one this is ``None`` because that
            header states TODAY's balance, 145 days past the file's last line.
        finding: How :attr:`effective_on` was reached, or why it was not
            (:class:`DayFinding`).  On a value read back from the record, only
            what the stored columns still say: ``None`` for a figure that was
            ever placed, and for one not placed for a cause only its import
            knew.

            **It and the evidence are not the same quality of fact.**
            ``uncorroborated`` is what a figure reads both where its day is
            known and nothing confirms it, and where its day was guessed
            outright.  A receipt reading the level alone reports those
            identically, which is what
            :func:`~app.routes.accounts._statement_receipt.import_flash` was
            measured doing on 2026-08-25: the developer's
            2026-01-02..2026-03-31 export, whose header names a day **145 days**
            past its last line and `$255.41` from what its own 139 lines imply,
            reported as an ordinary success when it was an account's FIRST
            import.
        evidence: How firmly the figure is held, as a
            :class:`~app.enums.StatementBalanceEvidenceEnum` member, read off
            the record it stands in (:attr:`~._balance.BankRecord.evidence`).
            ``None`` for an unplaced figure, and on the plan, before the import
            has recorded it: nothing is held until then.
        release: Why a once-placed figure no longer stands
            (:class:`PlacementRelease`), or ``None``.  Set only by the
            statements page's read model (:func:`~._reads.import_history`),
            which is the one surface that shows a figure after the act; the
            receipt reads an import whose level has just been written and
            can carry no release.  ``None`` with :attr:`effective_on` ``None``
            means the figure was never placed.
        disagreement: The recorded balance this one does not agree with
            (:class:`Disagreement`), or ``None``.  Known only to the import, like
            :attr:`finding`, so the read model leaves it ``None``.
    """

    stated: Decimal
    stated_on: date
    effective_on: date | None
    finding: DayFinding | None
    evidence: StatementBalanceEvidenceEnum | None = None
    disagreement: Disagreement | None = None
    release: PlacementRelease | None = None

    @property
    def is_anchored(self) -> bool:
        """Return whether this import placed its own figure on a day."""
        return self.effective_on is not None


@dataclass(frozen=True)
class KnownOpening:
    """A balance before a file's first line, and the recorded one it came from.

    **The recorded balance travels WITH the figure**, so a file no day
    reconciles with it can say which statement it disagrees with
    (:class:`Disagreement`).

    Attributes:
        amount: The balance before the file's first line.
        worked_from: The recorded balance it was worked from.
    """

    amount: Decimal
    worked_from: BankAnchor


@dataclass(frozen=True)
class CoverageGap:
    """Nothing recorded reaches this window, though the record prices other days.

    Ruling **bank_import:R-BI35** (plan step ``bank_import:X-f6b-2``): what
    :func:`window_opening` answers when no run of the account's recorded
    lines prices the day before a window's first day or any day inside the
    window, while some run IS anchored -- a span nobody imported lies between
    them.  *It answered a window the record reached only from INSIDE the same
    way until **ruling#4859** and **ruling#4870***.  A value of its own
    rather than the ``None`` a first import gets, because the two send
    :func:`resolve_anchor` to different arms: a first import has nothing to
    check against and ASSUMES a day, saying so; a window after a gap has a
    record that could have checked it and did not reach, so its claim is
    recorded UNSOLVED and places no level.  It carries nothing: the window's
    own first day is the receipt's to name.
    """


def _cumulative_by_day(lines: list) -> "dict[date, Decimal]":
    """Return, per day the file covers, the sum of every line up to and including it.

    Args:
        lines: :class:`~._line.StatementLine` values in chronological order.

    Returns:
        ``{day: sum of lines posted on or before day}``, one entry per DISTINCT
        day.  Keyed by day rather than by line index because the solve's
        candidates are days: a balance is a fact about a day's end, so a
        candidate that split a day between two of its lines would name a moment
        no bank reports.
    """
    running = Decimal("0.00")
    totals: "dict[date, Decimal]" = {}
    for line in lines:
        running += line.amount
        totals[line.posted_on] = running
    return totals


def _lines_through(parsed: ParsedStatement, day: date) -> Decimal:
    """Return the sum of the file's own lines posted on or before *day*.

    Args:
        parsed: The file.
        day: The last day whose lines count.

    Returns:
        The signed sum, ``0.00`` where no line is that early.
    """
    return sum(
        (line.amount for line in parsed.lines if line.posted_on <= day),
        Decimal("0.00"),
    )


def _day_stated_for(parsed: ParsedStatement) -> date:
    """Return the last day the file could be stating its balance for.

    The window's end, or the day the header names where that is earlier: a bank
    cannot state a balance for a day it had not reached.

    Args:
        parsed: The file, with its claim present.

    Returns:
        The day, never before the day before the declared window, which is the
        earliest day the file can vouch for a balance on
        (:func:`dated_outside`).
    """
    return max(
        parsed.declared_start - _ONE_DAY,
        min(parsed.declared_end, parsed.stated_balance_on),
    )


def dated_outside(
    window: "tuple[date, date]", stated_on: date, *, day_is_exact: bool,
) -> "DayFinding | None":
    """Return on which side of its file's days a balance is dated, if either.

    The day before the window is the earliest a file can vouch for: that is the
    balance its first line moved.  Anything earlier leaves a stretch the file
    says nothing about between the two, and ``budget.level_lies_within_file``
    refuses a level there.

    **Later than the window counts only where the day is the balance's own.**
    SECU's header names the day of the export, which is ordinarily past the
    last line, and the lines are what say which day the figure is for.

    Args:
        window: The first and last day the file covers.
        stated_on: The day it states a balance as of.
        day_is_exact: Whether that is the day the balance is for
            (:attr:`~._adapters.SourceAdapter.balance_day_is_exact`).

    Returns:
        :attr:`DayFinding.BEFORE_THE_FILE` or :attr:`DayFinding.AFTER_THE_FILE`
        where the claim can be placed on no day of the file, else ``None``.
    """
    first_day, last_day = window
    if stated_on < first_day - _ONE_DAY:
        return DayFinding.BEFORE_THE_FILE
    if day_is_exact and stated_on > last_day:
        return DayFinding.AFTER_THE_FILE
    return None


def _candidate_days(parsed: ParsedStatement) -> "list[date]":
    """Return the days the stated figure may be placed on, ascending.

    The day before the declared window (a figure that IS the opening states a
    balance no line has moved), every day the file shows a line on, and the
    last day the bank could be stating for (:func:`_day_stated_for`), which is
    a quiet day where the header is dated between two lines.  Deduplicated: a
    CSV's window ends on its last line's day.

    Args:
        parsed: The file, with its claim present.

    Returns:
        The candidates, ascending, each at most once.
    """
    return sorted({
        parsed.declared_start - _ONE_DAY,
        *(line.posted_on for line in parsed.lines),
        _day_stated_for(parsed),
    })


def solve_effective_day(
    parsed: ParsedStatement, opening: Decimal,
) -> "date | None":
    """Return the day the file's stated balance is the balance for, or ``None``.

    Args:
        parsed: The file: its lines in chronological order, the window it
            declares, and the claim its header makes.  The claim must be
            present -- :func:`resolve_anchor` answers ``None`` for a file
            stating none before reaching here.
        opening: The balance before the window's first day, known
            independently of the stated balance.

    Returns:
        The LATEST of :func:`_candidate_days`, at or before the day the
        header names, satisfying ``stated - sum(lines up to it) == opening``;
        or ``None`` when no candidate day does.

    **The header's day is a BOUND rather than a filter applied afterwards**:
    a bank cannot state a balance for a day it has not reached, and
    ``budget.level_lies_within_file`` refuses such a row, so an unbounded
    solve turned a describable file into a 500.  Found by two independent
    adversarial reviews, 2026-08-23.

    **Two satisfying days are harmless for the BANK's own walk and that is
    proven rather than assumed.**  If ``d1 < d2`` both satisfy it then the
    lines in ``(d1, d2]`` sum to zero, so for any day ``D`` the balance
    derived from the anchor at ``d1`` is ``stated + sum((d1, D])`` and the
    one derived from ``d2`` is ``stated - (sum((d1, d2]) - sum((d1, D]))``,
    which is the same value.  Measured: 0 of the developer's 5 real exports
    admit two.  **It is NOT harmless for the CASH walk**, which absorbs app
    rows by their settle day, and that is why the candidates are the line
    days and the stated day rather than every day of the window (ruling
    **R-BAL74**; the module docstring): a quiet day is never named when a
    line day solves.
    """
    totals = _cumulative_by_day(parsed.lines)
    not_after = parsed.stated_balance_on
    solved = None
    running = Decimal("0.00")
    for day in _candidate_days(parsed):
        if day > not_after:
            break
        # A candidate with no line carries the total through the day before
        # it: the day before the window, and a quiet stated day.
        running = totals.get(day, running)
        if parsed.stated_balance - running == opening:
            solved = day
    return solved


def _refuse_self_contradiction(
    lines: list, stated_balance: Decimal, opening: Decimal,
) -> None:
    """Raise because the file's own CHAIN reaches its header figure on no day.

    Args:
        lines: The file's lines, chronological, carrying a running balance.
        stated_balance: What its header claims.
        opening: The balance its own chain states before the first line.

    Raises:
        StatementBalanceUnexplained: Always.  It carries BOTH figures, because
            the pair is what tells the owner the file disagrees with ITSELF
            rather than with anything the app believes -- which is the only
            disagreement a re-export can be expected to fix.
    """
    implied = opening + _cumulative_by_day(lines)[lines[-1].posted_on]
    raise StatementBalanceUnexplained(
        stated_balance,
        implied,
        f"its header says the account held {stated_balance}, while its own "
        f"per-line running balance puts it at {implied} after "
        f"{lines[-1].posted_on} and reaches that header figure on no day it "
        f"covers",
    )


def _held_at_end_of(
    folded: BankBalances, day: date,
) -> "KnownOpening | None":
    """Return the balance *folded* priced at the end of *day*, as an opening.

    The one place a priced day becomes a :class:`KnownOpening`.  It names the
    anchor that PRICED the day (plan step ``balance:X-bj-1b``, ruling
    **R-BAL66**): the walk anchors per run, and
    :meth:`~._balance.BankBalances.anchor_for` reads that anchor off the same
    membership the price came from.  A checkpoint in that run that disagrees with
    the walk changes nothing here: it is reported on the agreement page, and by
    rank it is the weaker of the two figures.

    Args:
        folded: A fold that sampled *day*.
        day: The day whose end balance is wanted.

    Returns:
        The :class:`KnownOpening`, or ``None`` when no run prices the day.
    """
    balance = folded.balances.get(day)
    if balance is None:
        return None
    return KnownOpening(amount=balance, worked_from=folded.anchor_for(day))


def _opening_worked_back(
    parsed: ParsedStatement, folded: BankBalances,
) -> "KnownOpening | None":
    """Return the file's opening worked back from a balance known INSIDE its window.

    **ruling#4859** and **ruling#4870**: a file that starts before an
    earlier one holds the lines nobody had recorded, so a balance the record
    already prices on one of the file's days reaches the file's first day
    through the file's own lines::

        opening = balance at the end of day d - sum(file lines through d)

    File 1 holds 03-05 ``-10.00`` and 03-10 ``-5.00`` and placed ``965.00``
    on 03-10; file 2 runs 03-01 to 03-12 and adds ``-20.00`` on 03-01.  The
    record prices 03-04 at ``965.00 + 15.00 = 980.00``, so the account held
    ``980.00 + 20.00 = 1,000.00`` before 03-01.  Until the rulings that window
    read as a :class:`CoverageGap`: its claim was placed nowhere while its
    fresh lines withdrew the ``965.00``.

    **``d`` is the day before a recorded run's first day**, which the run
    prices and which is inside the window whenever the run reaches the window
    and not the day before it.  So the recorded days are walked by the one
    fold, over the lines their balance was worked out with, exactly as they
    are when the record reaches the day before the window; the file's own
    lines carry only the days nothing recorded.  Where the file adds a line
    inside the recorded stretch, the opening is therefore unmoved by it.

    **Two runs may begin inside one window, and the walk's own rule picks**
    (:func:`~._balance.walk_rank`: the strongest anchor, then the latest),
    because the import is about to merge them into one run that rule anchors.
    Where the two disagree the weaker moves nothing (ruling **R-BAL66**); it
    is the agreement page's checkpoint to report while it stands.

    Args:
        parsed: The file: its lines and the window it declares.
        folded: The fold over every day of that window, in which the day
            before the window is unpriced.

    Returns:
        The :class:`KnownOpening`, or ``None`` when no anchored run begins
        inside the window.
    """
    begun_inside = [
        run for run in folded.runs
        if run.anchor is not None
        and parsed.declared_start
        <= run.first_day - _ONE_DAY
        <= parsed.declared_end
    ]
    if not begun_inside:
        return None
    run = max(
        begun_inside,
        key=lambda run: walk_rank(run.anchor.evidence, run.anchor.day),
    )
    known_on = run.first_day - _ONE_DAY
    held = _held_at_end_of(folded, known_on)
    return replace(held, amount=held.amount - _lines_through(parsed, known_on))


def window_opening(
    account_id: int, parsed: ParsedStatement,
) -> "KnownOpening | CoverageGap | None":
    """Return what this account's RECORDED statements say *parsed* opens on.

    **The balance before the window's first line is the balance at the END of
    the day before it**, so this asks :func:`~._balance.fold_bank_balances` for
    that day rather than restating the walk.  That is not tidiness: this
    function and the report added at plan step ``bank_import:X-f6e-2`` both
    answer "what does the bank's own record say this account held", and two
    spellings of one quantity is the shape that put ``$15.96`` between the cash
    scalar and the cash series on the real Checking account.

    **Three answers, from the ONE fold** (ruling **bank_import:R-BI35**, plan
    step ``bank_import:X-f6b-2``): the opening, priced -- on the day before
    the window, or failing that worked back from a day inside it
    (:func:`_opening_worked_back`, **ruling#4859** and **ruling#4870**);
    a :class:`CoverageGap`, when the record prices neither while some run of
    it is anchored; or ``None``, when no run is anchored at all and so the
    record prices no day.  The import door resolves a file's claim against
    this (:func:`resolve_anchor`), and the last two are why: a true first
    import has nothing to check against, and a window after a gap had a record
    that did not reach it.  Whether ANY run is anchored is read off the same
    fold (:attr:`~._balance.BankBalances.prices_any_day`) rather than by
    asking for the standing levels a second time -- the held cut of this step
    did that, and also counted a standing level no run reaches, which prices
    nothing and would have left every later claim unsolved for good.

    Args:
        account_id: The account to walk.
        parsed: The file being imported, none of it recorded yet: its window,
            and the lines a balance inside the window is worked back over.

    Returns:
        The :class:`KnownOpening`, a :class:`CoverageGap`, or ``None``, as
        above.

    **It must be read before the file's own lines are recorded**: they extend
    the runs this reads, and they can withdraw the very level it works back
    from (:func:`release_anchors_from`).
    """
    day_before = parsed.declared_start - _ONE_DAY
    folded = fold_bank_balances(
        account_id,
        [
            day_before + _ONE_DAY * count
            for count in range((parsed.declared_end - day_before).days + 1)
        ],
    )
    opening = _held_at_end_of(folded, day_before)
    if opening is not None:
        return opening
    if not folded.prices_any_day:
        return None
    worked_back = _opening_worked_back(parsed, folded)
    return CoverageGap() if worked_back is None else worked_back


@dataclass(frozen=True)
class LineChange:
    """Which recorded days one act changes lines on.

    **A placement rests on the days that were imported when it was worked
    out** (:class:`~._balance.Placement`, **ruling#4890**), and a change
    on any other day leaves it exactly as well founded as it was: the day lies
    after it, before its stretch began, across a span nobody had imported, or
    in a file imported since.

    A March file added beside an August one is the case: August proves
    ``1,985.00`` on 08-21 over a stretch opening 08-03, and March's lines are
    in no part of it.  Until **ruling#4869** every placement at or after
    the earliest changed day went, so the older file withdrew August's proven
    balance and left August priced by nothing (**finding#4871**).  Until
    **ruling#4890** the stretch was read as it stood at the act, so importing
    03-01..03-12 beside a 03-05..03-10 file and deleting it again withdrew the
    ``965.00`` the shorter file had proved alone.

    Attributes:
        days: EVERY day the act records a line on, or removes one from.  One
            placement may rest on some of them and another on others, so no
            single day answers for the act.
        import_id: The import whose lines these are, whose OWN placement is
            left alone, or ``None`` to leave none out: a line removed on its
            own (``_line_removal.remove_line``), whose imports all STAND, so
            none has a level that goes with it or new lines it was worked out
            with.  Which placements go is still whether each rests on the day.
    """

    days: "tuple[date, ...]"
    import_id: "int | None" = None

    def undercuts_from(self, placement: Placement) -> "date | None":
        """Return the earliest changed day *placement* rests on.

        Args:
            placement: The placement asked about.

        Returns:
            The day, or ``None`` when the act changes nothing it rests on.
        """
        return min(
            (day for day in self.days if placement.rests_on(day)),
            default=None,
        )


def resting_on(
    standing: "list[Placement]", change: LineChange,
) -> "list[Placement]":
    """Return which of *standing* rest on lines *change* changes.

    **THE predicate, stated once** (plan step ``bank_import:X-gr``, finding
    **BI-490**, rule 14).  A placement is a conclusion drawn from the lines in
    the stretch of days that were imported when it was worked out
    (:meth:`LineChange.undercuts_from`, **ruling#4890**).
    :func:`release_anchors_from` acts on this list;
    the delete confirmation counts it BEFORE the rows go
    (:func:`~._reads.import_history`), and the receipt counts it after -- and
    because both reach this one function, the confirmation cannot count
    differently from the act it confirms.  It lived inline in the release as a
    SQL filter until this step, which would have left a preview as a second
    spelling of the same question.

    Args:
        standing: :func:`~._balance.placements_of` over
            :func:`~._balance.standing_bank_levels`' rows.
        change: The act's :class:`LineChange`.

    Returns:
        The members of *standing* the change undercuts, in *standing*'s order.
    """
    return [
        placement for placement in standing
        if placement.level.statement_import_id != change.import_id
        and change.undercuts_from(placement) is not None
    ]


def release_anchors_from(account_id: int, change: LineChange) -> int:
    """Withdraw every standing anchor *change* undercut.

    **An anchor is a conclusion drawn from the lines recorded over the days
    that were imported when it was worked out, so a write that changes those
    lines takes the conclusion with it.**  The three doors that change them
    call this: :func:`~._record.record_statement` with every day it freshly
    recorded a line on, :func:`~._undo.delete_import` with every day it is
    about to remove one from, and :func:`~._line_removal.remove_line` with the
    one line's day, before the imports that showed the line stop covering it
    (:mod:`app.services.bank_file_coverage`, **ruling#5438**).  A balance whose file states its own
    day was drawn from no line, so no write withdraws it
    (:func:`~._balance.placements_of`, **ruling#5117**): what keeps one from
    being walked across a removed line's day is that day's gap.  Which levels
    go is :func:`resting_on`'s answer over
    :func:`~._balance.standing_bank_levels`; this function only writes.

    **It writes a release row per level and edits nothing** (plan step
    ``balance:X-bj-1``): the level relation is append-only at the database
    tier, and a withdrawal that stays beside the level it withdrew is what
    lets the statements page say WHY a figure is no longer placed.

    Args:
        account_id: The account whose anchors to examine.
        change: The act's :class:`LineChange`.  Its ``import_id`` is the
            import whose lines changed -- the cause the release
            records, and the import whose OWN level is never released by its
            own lines.  ONE field for both roles because they are one
            import at both doors: the recording import solved its level
            against its own complete line list, so those lines never undercut
            it; the delete door names the DOOMED import here before deleting
            it, so the cause reaches ``system.audit_log`` before the key's
            ``SET NULL`` takes it off the row, and that import's own level is
            about to cascade rather than be withdrawn.  The line door names
            none, because every import that showed the line stands and its
            own balance resting on the day was worked out with the line; its
            releases have no cause.

    Returns:
        How many anchors were released.

    **Reproduced as money before this existed**, by two independent adversarial
    reviews on 2026-08-23.  A later export inserting a line into a day an
    earlier anchor had already priced left that anchor believing a balance the
    bank had since restated, and the next import solved its own day against it
    -- storing a day two days early under a *corroborated* badge, and refusing
    an honest export with a figure the bank's file never asserted.  Deleting an
    import removed the lines an anchor rested on while a later overlapping
    import kept its span, so the coverage test reported "covered" over a
    `$150.00` hole.  One rule closes both: the evidence moved, so the
    conclusion goes.

    **Released rather than re-solved, deliberately.**  Re-solving would be the
    app inferring its way around facts that have changed underneath it; the
    next import re-establishes an anchor from evidence that is actually
    present, and until then the account honestly holds none.
    """
    released = resting_on(
        placements_of(account_id, standing_bank_levels(account_id)), change,
    )
    for placement in released:
        db.session.add(AnchorRelease(
            account_id=account_id,
            anchor_id=placement.level.id,
            released_by_import_id=change.import_id,
            # The day THIS level was undercut from, not the act's earliest: a
            # long export can add a line before the stretch and another inside
            # it, and the badge says "a line this was worked out without".
            lines_changed_from=change.undercuts_from(placement),
        ))
    return len(released)


def _disagreement(
    parsed: ParsedStatement, opening: KnownOpening,
) -> Disagreement:
    """Return which recorded balance *parsed*'s own could not be reconciled with.

    Compared on the one day both figures can be for: the recorded balance is
    carried to the last day the file could be stating its own for, over the lines
    recorded and then the file's.  **It says how far apart the two are and never
    why**: a date-range export states a balance its lines stop short of, and an
    ordinary one can meet a recorded balance that is itself wrong (finding
    **BI-489**).

    Args:
        parsed: The file, whose balance no candidate day reconciled.
        opening: What the record says it opens on.

    Returns:
        The :class:`Disagreement`.
    """
    on = _day_stated_for(parsed)
    return Disagreement(
        recorded=opening.worked_from,
        on=on,
        comes_to=opening.amount + _lines_through(parsed, on),
    )


def resolve_anchor(
    parsed: ParsedStatement, recorded: "KnownOpening | CoverageGap | None",
) -> "ImportedBalance | None":
    """Return which day this file's stated balance is for, if any.

    Args:
        parsed: The file -- its lines in chronological order, the window it
            declares and the claim its header makes, or none.  The two claim
            fields are ``None`` together, which the adapter holds and this
            refuses to depend on: a function whose whole job is to be total
            over its inputs may not rest a guard on another module's
            invariant.
        recorded: What the account's already-recorded statements say this
            window opens on (:func:`window_opening`): the balance held the day
            before its first day, and the recorded balance it was worked from; a
            :class:`CoverageGap`, when the record prices other days and does
            not reach this window; or ``None``, when the record prices no day
            at all -- a true first import.

    Returns:
        The :class:`ImportedBalance`, or ``None`` when the file states no
        balance at all.  A file that DOES state one but whose own lines cannot
        reach the day it claims, whose opening lies in a coverage gap, or whose
        claim is dated before its own days, gets
        a value with ``effective_on`` ``None`` -- the claim recorded, the
        anchor undetermined, which is the honest absence rather than a guess.
        :attr:`~ImportedBalance.finding` says which arm answered;
        :attr:`~ImportedBalance.disagreement` names the recorded balance an
        unplaced one was checked against.  **It never states the evidence**:
        that is a reading of the record the import is about to change.

    Raises:
        StatementBalanceUnexplained: When the file carries a per-line running
            balance that reaches its own header figure on no day it covers.
            **Only that**: a mismatch against RECORDED history is not the
            file's fault, and an earlier draft refused honest exports for it.

    **A claim dated before the file's own days is answered before any of the
    four arms** (**finding#5090**), because every one of them would answer it
    wrongly: placing it where the schema refuses a level, calling the file
    contradictory when it is not, or comparing it with a recorded balance on a
    day it does not state.

    **Four arms, and each is named rather than reached by falling out of a
    loop.**  A first draft iterated ``(chain, recorded)`` and returned on the
    first non-``None``, which stated a fallback that did not exist -- a chain
    that failed to solve never tried the recorded opening, correctly, but the
    shape said otherwise.  Found by adversarial review 2026-08-23.

    **The assumed arm is a true first import's alone** (ruling
    **bank_import:R-BI35**).  Until then it fired whenever the opening was
    unpriced, a gap included, so a CSV imported after a gap placed an exact
    figure on a GUESSED day, badged uncorroborated, though the account had a
    record that could have checked it; the developer's 2026-08-16 lag shape
    shows the guess can be wrong by the lines it ignores (-1,006.72 there).
    Recorded unsolved, the claim is on the receipt and the statements page,
    and it places nothing.  The cost is stated: every later claim of that run
    stays unsolved until someone imports the missing span.
    """
    if parsed.stated_balance is None or parsed.stated_balance_on is None:
        return None
    claim = {
        "stated": parsed.stated_balance, "stated_on": parsed.stated_balance_on,
    }
    outside = dated_outside(
        (parsed.declared_start, parsed.declared_end), parsed.stated_balance_on,
        day_is_exact=False,
    )
    if outside is not None:
        return ImportedBalance(**claim, effective_on=None, finding=outside)
    chain = opening_balance(parsed.lines)
    if chain is not None:
        # The file states the opening itself, so it is answerable from the file
        # alone -- and a failure to solve is the file contradicting itself.
        solved = solve_effective_day(parsed, chain)
        if solved is None:
            _refuse_self_contradiction(
                parsed.lines, parsed.stated_balance, chain,
            )
        return ImportedBalance(
            **claim, effective_on=solved, finding=DayFinding.WORKED_OUT,
        )
    if isinstance(recorded, KnownOpening):
        # What the account already holds decides, and no failure to solve is
        # the file's fault: the movements explaining a date-range export's
        # header are simply not in it.
        solved = solve_effective_day(parsed, recorded.amount)
        reconciled = solved is not None
        return ImportedBalance(
            **claim, effective_on=solved,
            finding=(
                DayFinding.WORKED_OUT if reconciled else DayFinding.UNRECONCILED
            ),
            disagreement=(
                None if reconciled else _disagreement(parsed, recorded)
            ),
        )
    if isinstance(recorded, CoverageGap):
        # The record prices other days and reaches neither the day before this
        # window nor any day in it: a span nobody imported.  Assuming a day
        # here would place the claim as a level with no check (ruling
        # **R-BI35**); recorded unsolved, it is visible and governs nothing.
        # Once someone imports the missing span, a later window's opening is
        # priced and solves its own.
        return ImportedBalance(
            **claim, effective_on=None, finding=DayFinding.BEYOND_A_GAP,
        )
    # Nothing constrains it: the record prices no day at all, which is what a
    # FIRST import is -- or an account whose every level has since been
    # released, which the next import re-establishes from.  The figure is
    # taken as the balance at the end of its last line's day -- what the bank
    # means when nothing is pending -- bounded by the day the header names,
    # because a balance cannot be effective on a day the bank had not reached.
    # **This arm ASSUMES a day rather than solving one, and it says so.**
    return ImportedBalance(
        **claim,
        effective_on=_day_stated_for(parsed),
        finding=DayFinding.ASSUMED,
    )
