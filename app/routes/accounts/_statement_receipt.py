"""What a screen says about a statement that was just recorded, and how firmly it is held.

The wording of the import's receipt, and of the badge both the statements page and the
comparison page wear for the same fact.  It reads what the services answer and says it; it
asks nothing, writes nothing and logs nothing, so the doors in
:mod:`app.routes.accounts.statements` keep every act.

Split out of that module as it neared pylint's 1,000-line ceiling (ruling plan#3544).
"""

from dataclasses import dataclass

from app.enums import StatementBalanceEvidenceEnum


@dataclass(frozen=True)
class _EvidenceCopy:
    """What a screen says about one way a stated balance was pinned.

    Attributes:
        label: The short form, for a table cell.
        sentence: The full form, for the import receipt and the cell's title.
        badge: The Bootstrap class the label wears.  **It lives here rather
            than in a template conditional** so no surface has to ask which
            level it is holding: a template testing
            ``evidence is StatementBalanceEvidenceEnum.UNCORROBORATED`` would
            be one more place to update when a fourth rung exists, and the
            display decision is the display layer's to make once.  (This named
            an ``ASSUMED_LAST_DAY`` member until plan step
            ``bank_import:X-gc``; no such member has existed since X-f6e-1
            replaced that enum with
            :class:`~app.enums.StatementBalanceEvidenceEnum`.)
    """

    label: str
    sentence: str
    badge: str


#: What the screens say about each way a file's stated balance was pinned.
#: **Keyed by the enum MEMBER, not by its ``name`` string**, so the
#: project-wide IDs-for-logic rule holds here exactly as it does in a query --
#: the template subscripts this map with the member the service handed it and
#: compares no string at all.  ONE map rather than one per surface: the receipt
#: and the imports table say the same thing about the same fact, and two
#: spellings would be two places for a fourth basis to be forgotten.
#: **PUBLIC because it has readers in two route modules** -- this page's
#: receipt and imports table, and the books-vs-bank page, which names the
#: same fact about the same anchor.  A message with two readers is part of
#: the interface, which is finding **N-33**'s shape stated rather than left
#: to a convention (:mod:`app.routes.accounts.difference` imports
#: ``LOAN_ANCHOR_REFUSAL`` from ``_door_meaning`` for the same reason).
EVIDENCE_COPY = {
    StatementBalanceEvidenceEnum.FILE_CHAIN: _EvidenceCopy(
        label="proved by the file",
        sentence=(
            "Its stated balance is proved by the file's own per-line running "
            "balance, so nothing outside it was needed."
        ),
        badge="text-bg-secondary",
    ),
    StatementBalanceEvidenceEnum.CORROBORATED: _EvidenceCopy(
        label="corroborated",
        sentence=(
            "Its stated balance agrees to the cent with another statement "
            "recorded for this account, so two of them say the same thing."
        ),
        badge="text-bg-secondary",
    ),
    # **The badge is neutral like its two siblings** (plan step
    # ``bank_import:X-gc``), and the sentence states the RULE: what would
    # confirm it is another statement agreeing across at least one line
    # (**ruling#5087**).  It never sends the owner to their bank for a
    # running-balance option, which SECU dropped and no Capital One file has.
    StatementBalanceEvidenceEnum.UNCORROBORATED: _EvidenceCopy(
        label="uncorroborated",
        sentence=(
            "Nothing has confirmed its stated balance, so it is taken at face "
            "value.  Another statement whose balance agrees with it to the "
            "cent confirms it, as long as at least one line lies between "
            "their two days."
        ),
        badge="text-bg-secondary",
    ),
}


def _unplaced_sentence(outcome):
    """Return what the receipt says of a stated balance no day could hold.

    Args:
        outcome: The :class:`~app.services.statement_import.ImportOutcome`,
            whose balance was placed nowhere.

    Returns:
        The reason, and what the owner can do about it.

    **Three reasons, calling for different acts** (ruling
    **bank_import:R-BI35**).  Where the balance is dated before the file's own
    days, no act here can place it (**finding#5090**).  Where nothing recorded
    reaches the file, the remedy is the span nobody imported.  Where a recorded
    balance did reach it and no day reconciled the two, the sentence names that
    balance, its file and how far apart they are (task#5054): a first import has
    nothing to be checked against, so one whose own figure is a cent out is
    recorded, and until this named it every right file after it was refused with
    no way to find out why.

    **It asserts no cause** (finding **BI-489**, developer ruling 2026-09-12):
    a date-range export states a balance its lines stop short of, and an
    ordinary one can meet a recorded balance that is itself wrong, and the solve
    cannot tell the two apart.  So the way out is offered only where the
    recorded balance is one nothing has confirmed, and with the test that tells
    the two apart: a later statement out by the same amount agrees with this one
    and not with that.  The earlier file is imported AGAIN at the end because its delete
    takes the lines only it held; checked against the right figure by then, its
    own is the one not placed.  Where this file's own lines withdrew that
    balance there is nothing to delete, and it says so instead.
    """
    balance = outcome.balance
    stated = f"It states {balance.stated} as of {balance.stated_on}"
    if outcome.balance_predates_it:
        return (
            f"{stated}, earlier than any day this file covers (it starts on "
            f"{outcome.declared_start}), so it does not say what the account "
            f"held on any of them and no balance was recorded from it."
        )
    if balance.disagreement is None:
        # **"Give no balance for", and not "cover"**: a second file after the
        # gap follows on from the first, whose lines DO cover the day before it
        # and whose own figure was placed nowhere.
        return (
            f"{stated}, but the statements already "
            f"recorded for this account give no balance for the day before "
            f"{outcome.declared_start}, so the figure could not be "
            f"checked and no balance was recorded from it.  Importing "
            f"the span that is missing lets a later import place one."
        )
    recorded = balance.disagreement.recorded
    apart = abs(balance.stated - balance.disagreement.comes_to)
    # **"Before it was imported" and not "before it"**: the record checked
    # against may lie INSIDE the file's own days, its opening worked back from
    # there (rulings **plan#4859** and **plan#4870**).
    reason = (
        f"{stated}, which no day it covers reconciles with what was already "
        f"recorded before it was imported, so no balance was recorded from it.  "
        f"{recorded.file_name} states {recorded.balance} on {recorded.day}, "
        f"which the lines carry to {balance.disagreement.comes_to} on "
        f"{balance.disagreement.on}: {apart} apart."
    )
    if not balance.disagreement.still_stands:
        return (
            f"{reason}  This file adds a line that balance was worked out "
            f"without, so it no longer stands: import this file again to have "
            f"its own looked at afresh."
        )
    if not recorded.unconfirmed:
        return reason
    return (
        f"{reason}  Nothing has confirmed the balance in {recorded.file_name}, "
        f"so either file may be the one that is wrong.  If a later statement is "
        f"{apart} apart from it too, it is {recorded.file_name}: delete that "
        f"import, import this file again, and then import "
        f"{recorded.file_name} again to put back any line only it held."
    )


def _balance_sentence(outcome):
    """Return what the receipt says about the file's own stated balance.

    Args:
        outcome: The :class:`~app.services.statement_import.ImportOutcome`.

    Returns:
        One sentence, plus the PLACEMENT whenever the day the figure is placed
        at differs from the day the file names.

    **The gap between those two days is the number the owner has to judge**,
    and it is stated for every evidence level rather than only the weakest.  An
    ordinary export's header sits a day past its last line; the developer's
    2026-01-02..2026-03-31 export, pulled 2026-08-23, sits **145 days** past it
    and `$255.41` out.  A gap the owner can see is a gap the owner can judge.
    """
    if outcome.balance is None:
        return "It states no balance, so there was none to check."
    if not outcome.balance.is_anchored:
        return _unplaced_sentence(outcome)
    copy = EVIDENCE_COPY[outcome.balance.evidence]
    placement = (
        ""
        if outcome.balance.effective_on == outcome.balance.stated_on
        else (
            f"  The figure is placed at {outcome.balance.effective_on}, where "
            f"the file states it as of {outcome.balance.stated_on}."
        )
    )
    # **A GUESSED day is said out loud** (plan step ``bank_import:X-gc``,
    # ruling **R-GN**).  The evidence level cannot carry it: a figure whose day
    # was solved can read ``uncorroborated`` too, once the balance it was
    # checked against is withdrawn.
    #
    # **It says no balance could check it, and never that nothing recorded
    # reaches the file** (**finding#4905**): the days before it can all be
    # recorded, the balance they held withdrawn.  Nor that the day is its last
    # line's: a file that declares its own window is placed at the window's end.
    guessed = (
        ""
        if outcome.balance.day_is_solved
        else (
            "  Its day was taken from the file rather than worked out: this "
            "account held no balance from another statement to check it "
            "against."
        )
    )
    return f"{copy.sentence}{placement}{guessed}"


def import_flash(outcome):
    """Return the flash text and category for a successful import.

    **A file whose figure the app could not CHECK gets a warning, not a green
    tick**, and there are four such states.  Three are absences: a file
    stating no balance at all, one stating a balance no day it covers
    reconciles with what was already recorded, and one the record could not
    check because a span nobody imported lies between them (ruling
    **bank_import:R-BI35**).  The fourth is a placement the app GUESSED
    (ruling **R-GN**, 2026-08-25).

    **The evidence level cannot tell a guess from a proof, and reading it alone
    was measured wrong.**  ``uncorroborated`` is what a figure reads in two
    states: its day was solved, and the balance it was solved against no longer
    stands or has no line between them; or there was nothing to solve against
    and the day was taken from the file.  A first version of this predicate
    exempted the level
    outright, which green-ticked the second -- reproduced 2026-08-25 through
    the real producers on the developer's own 2026-01-02..2026-03-31 export,
    whose header names a day **145 days** past its last line and `$255.41` from
    what its own 139 lines imply: as an account's first import it came back
    ``effective_on=2026-03-31``, ``is_anchored=True``, category ``success``.
    :attr:`~app.services.statement_import.ImportedBalance.day_is_solved` is the
    fact that separates them, and :func:`_balance_sentence` says it in words
    beside this colour.

    **What the ruling removed, and what it did not.**  It removed the warning
    that fired on the corroboration LEVEL, which SECU's dropped running-balance
    column had made the developer's permanent normal state -- the badge still
    reads ``uncorroborated`` and the sentence still says nothing has confirmed
    the figure.  It did not remove the warning on a guessed day, which is
    ACTIONABLE where the other was not: a guess is made only where the record
    prices no day at all, so the next import that continues this one has a
    balance to solve against, and that does not depend on that column
    returning.  Measured on the
    developer's real books 2026-08-25 -- one contiguous recorded run,
    2026-01-02 to 2026-08-21, so his next import's day is SOLVED and reports
    green.

    **The signal used to be ``opening_balance is None`` and that was measured
    WRONG too** (plan step ``bank_import:X-f6e-1``).  That column was derived
    from the per-line running-balance chain, which SECU stopped exporting
    between the developer's 2026-07-19 and 2026-08-16 pulls -- so the warning
    fired on every modern import, claiming "a missing line would not have been
    detected" while ``_secu_csv._verify_against_totals`` had already checked
    the line list against the file's own ``Totals:`` row and would have
    detected exactly that.

    **It says which OTHER imports' placements this one released** (plan step
    ``bank_import:X-gr``, finding **BI-488**), the way :func:`_removal_flash`
    has said it for the delete door since ``aa31bedf``.  A fresh line recorded
    on a day another import's placement was worked out over means that
    placement was worked out without it, so
    :func:`~app.services.statement_import.record_statement` releases it --
    and until this clause the receipt said nothing, leaving the
    owner to learn that an import had taken a checked balance away from an
    earlier one from the imports table's badge, if they looked.  The clause
    renders only when the count is non-zero, and only on the branch that
    recorded a fresh line, because a line already recorded undercuts nothing.

    Args:
        outcome: The :class:`~app.services.statement_import.ImportOutcome`.

    Returns:
        ``(message, category)``.
    """
    unproven = (
        outcome.balance is None
        or not outcome.balance.is_anchored
        or not outcome.balance.day_is_solved
    )
    balance = f"  {_balance_sentence(outcome)}"
    if not outcome.recorded_count:
        # **The balance sentence belongs on THIS branch too**, and leaving it
        # off was a defect only driving the real app exposed: re-importing the
        # developer's own 2026-08-16 export added 0 of its 361 lines and yet
        # RECORDED an anchor -- its stated `$4,747.63` placed at 2026-08-13 --
        # while the receipt said "Nothing new" and nothing else.  A line is not
        # the only thing an import can learn.
        return (
            f"Nothing new: all {outcome.line_count} line(s) in this file were "
            f"already recorded.{balance}",
            "warning" if unproven else "info",
        )
    known = (
        f", and {outcome.already_known} were already known."
        if outcome.already_known else "."
    )
    released = (
        f"  {outcome.anchors_released} other import(s) had placed a stated "
        f"balance worked out from days this file adds a line to, so those "
        f"placements were released: they were worked out without these "
        f"lines, and the account holds no checked balance from them."
        if outcome.anchors_released else ""
    )
    return (
        f"Recorded {outcome.recorded_count} new line(s) from "
        f"{outcome.declared_start} to {outcome.declared_end}{known}{balance}"
        f"{released}",
        "warning" if unproven else "success",
    )


def _counted(reasons: "list[str]") -> str:
    """Return *reasons* as one sentence, de-duplicated and counted.

    **Forty copies of one sentence is not forty facts** -- the rule
    :func:`~app.routes.accounts._statement_doors.refusal_sentence` already
    applies to a schema's own errors, applied here to the reasons a filing pass
    gives.  It is what bounds this flash: the search bounds are a closed set of
    four sentences and a door's refusal repeats across every line it refuses,
    so a pass over a whole year's statement still says each thing once.

    Args:
        reasons: One sentence per line, in the pass's own order, with
            repetitions.

    Returns:
        The sentences joined, each carrying how many lines gave it, in first
        sighting order.  Empty string for no reasons, so a caller can splice it
        without a guard.
    """
    counts: "dict[str, int]" = {}
    for reason in reasons:
        counts[reason] = counts.get(reason, 0) + 1
    return "; ".join(
        reason if count == 1 else f"{reason} ({count} lines)"
        for reason, count in counts.items()
    )


def filing_sentence(filing) -> str:
    """Return what the import receipt says about the owner's standing rules.

    **It names MONEY and not only a count** (ruling **R-GD(a)**'s rule, on the
    one act in this app nobody presses): a receipt for work the owner did not
    ask for in this request has to say what it moved, or it is a consent to an
    amount nobody stated.

    **It says what was WITHHELD in the same breath**, because a bound that
    says nothing about what it dropped reads as a clean sweep -- the sentence
    :class:`~app.services.statement_match.ReviewBounds` is built around.  A
    line a rule answers for and this pass would not file is not a silence: it
    is the difference between *your rules ran* and *your rules ran on some of
    it*.

    Args:
        filing: The :class:`~app.services.statement_match.RuleFiling`.

    Returns:
        One or more sentences, or the empty string for a pass with nothing to
        report -- which is every re-import of an overlapping span, because it
        records no fresh line and a rule fires on nothing else (**R-GI**).
    """
    if filing.says_nothing:
        return ""
    if filing.unavailable is not None:
        return f"  Your standing rules did not run: {filing.unavailable}."
    parts = []
    if filing.outcome.applied:
        envelopes = (
            f", creating {filing.outcome.envelopes_created} budget line(s) to "
            f"hold them"
            if filing.outcome.envelopes_created else ""
        )
        # **The card below is BOUNDED and this sentence may not promise it is
        # not.**  A first version read "each one is listed under 'Filed by your
        # rules' below and can be undone there", which the step's own
        # measurement makes false by 60 on the developer's first real import:
        # 80 lines file and ``RECEIPT_LIMIT`` shows 20.  The place every act is
        # listed without a bound is the REGISTER's accepted list -- and only
        # behind its own *show everything* link, the tab itself rendering the
        # newest 50 (ruling **bank_import:R-GX**) -- so the TAB is where the
        # sentence sends an owner who wants all of them.  It said "the review
        # screen" until plan step ``bank_import:X-gf-2`` moved those acts off
        # it, at which point the sentence named a page listing none of them;
        # and it said "the page of what you have already decided" -- the
        # register -- until ``bank_import:X-gj-1c`` split those acts into two
        # TABS by who agreed to them (**R-GT**).  The acts this receipt is
        # about are the ones nobody pressed, so the tab that holds all of them
        # is *Filed by rules* and the other one holds none.  Twice now the
        # destination has moved and the sentence has had to move with it,
        # which is why it names a place rather than describing one.
        # **The two DIRECTIONS are named separately, and neither is assumed**
        # (ruling **R-HT(a)**, plan step ``bank_import:X-gj-2a``).  This read
        # "filed N of them as purchases worth X" while a rule could only ever
        # file spending; a rule now also files a DEPOSIT a standing income
        # answer covers, so the flat sentence would have called income a
        # purchase and -- because ``filed_count`` then read ``recorded_count``
        # alone -- reported "0" for a pass that filed only deposits.  The net
        # figure is stated as a net rather than as spending, because a pass
        # carrying both can come to any sign.
        # **A THIRD direction since plan step ``bank_import:X-gj-2b-3``**
        # (ruling **bank_import:R-II**): a rule also files a merchant CREDIT,
        # which this sentence would have called a purchase.  Named separately
        # for the reason the paragraph above names the second: the flat
        # sentence describes an act half its members did not perform.
        classes = []
        if filing.outcome.recorded_count:
            classes.append(
                f"{filing.outcome.recorded_count} as purchases"
            )
        if filing.outcome.refunded_count:
            classes.append(
                f"{filing.outcome.refunded_count} as refunds"
            )
        if filing.outcome.deposited_count:
            classes.append(
                f"{filing.outcome.deposited_count} as income"
            )
        parts.append(
            f"  Your standing rules filed {' and '.join(classes)}, "
            f"{filing.filed_total:+,.2f} in total{envelopes}.  The most "
            f"recent are under 'Filed by your rules' below, each with an undo; "
            f"every one of them is on the Filed by rules tab of the "
            f"Reconcile screen."
        )
    if filing.withheld:
        parts.append(
            f"  {len(filing.withheld)} line(s) your rules answer for were "
            f"left for you to review instead: "
            f"{_counted([item.reason for item in filing.withheld])}."
        )
    if filing.outcome.refused:
        parts.append(
            f"  {filing.outcome.refused_count} line(s) your rules answer for "
            f"could not be filed: "
            f"{_counted([item.reason for item in filing.outcome.refused])}."
        )
    return "".join(parts)
