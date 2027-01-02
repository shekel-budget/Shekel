"""What a screen says about a statement that was just recorded, and how firmly it is held.

The wording of the import's receipt, and of the badge both the statements page and the
comparison page wear for the same fact, and the clauses the two removal receipts share (an
import's delete and one line's Remove, step#1241).  It reads what the services answer and
says it; it asks nothing, writes nothing and logs nothing, so the doors in
:mod:`app.routes.accounts.statements` and :mod:`app.routes.accounts.statement_lines` keep
every act.

Split out of that module as it neared pylint's 1,000-line ceiling (ruling#3544).
"""

from dataclasses import dataclass

from app.enums import StatementBalanceEvidenceEnum
from app.services.statement_import import DayFinding
from app.services.statement_match import listed
from app.utils.money import money_text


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


#: What the statements page's badge says of a balance no day holds, by what the
#: stored import still tells (:attr:`~app.services.statement_import
#: .ImportedBalance.finding`).  ``None`` is a cause only the import itself knew:
#: a recorded balance reached the file and no day reconciled the two, or none
#: did, whether days between were never imported or the lines before it hold no
#: standing balance (**finding#4905**).  So that sentence names both and says how
#: to read the cause again: a file refused against a wrong first balance stays
#: refused however many later ones come (task#5054).  Importing again changes
#: nothing for the other two, which turn on the file's own days alone.
NOT_PLACED_COPY = {
    DayFinding.BEFORE_THE_FILE: (
        "This balance is as of a day earlier than any this file covers, so it "
        "does not say what the account held on any of them."
    ),
    DayFinding.AFTER_THE_FILE: (
        "This balance is as of a day later than any this file covers, so it "
        "does not say what the account held on any of them."
    ),
    None: (
        "No day holds this figure: either no day this file covers reconciled it "
        "with what was already recorded before it was imported, or nothing "
        "already recorded gave a balance that reaches this file, so there was "
        "none to check it against. Importing the file again says which, and "
        "what to do about it."
    ),
}


def _apart(balance):
    """Return how far a balance is from the one it disagrees with, as text.

    Args:
        balance: The :class:`~app.services.statement_import.ImportedBalance`,
            its disagreement present.

    Returns:
        The unsigned difference on the day the two are compared.
    """
    return f"{abs(balance.stated - balance.disagreement.comes_to)} apart"


def _compared(balance):
    """Return the other balance, what it comes to on this one's day, and the gap.

    **"Its balance for", and not "on"**: the day is the one the app holds the
    figure on, which for a SECU file is worked out and is often not the day the
    file's header names.

    Args:
        balance: The :class:`~app.services.statement_import.ImportedBalance`,
            its disagreement present.

    Returns:
        The sentence.
    """
    recorded = balance.disagreement.recorded
    return (
        f"{recorded.file_name} states {recorded.balance}, its balance for "
        f"{recorded.day}, which the lines carry to "
        f"{balance.disagreement.comes_to} on {balance.disagreement.on}: "
        f"{_apart(balance)}."
    )


def _unplaced_sentence(outcome):
    """Return what the receipt says of a stated balance no day could hold.

    Args:
        outcome: The :class:`~app.services.statement_import.ImportOutcome`,
            whose balance was placed nowhere.

    Returns:
        The reason, and what the owner can do about it.

    **Four reasons, calling for different acts** (ruling
    **bank_import:R-BI35**).  Where the balance is dated before the file's own
    days, no act here can place it (**finding#5090**).  Where it is dated after
    them, the remedy is a file that runs to the day it is downloaded
    (**ruling#5117**).  Where no recorded balance reaches the file, it is the
    span nobody imported.  Where a recorded balance did reach it and no day
    reconciled the two, the sentence names that balance, its file and how far
    apart they are (task#5054): a first import has nothing to be checked against, so one whose
    own figure is a cent out is recorded, and until this named it every right
    file after it was refused with no way to find out why.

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
    if balance.finding is DayFinding.BEFORE_THE_FILE:
        return (
            f"{stated}, earlier than any day this file covers (it starts on "
            f"{outcome.declared_start}), so it does not say what the account "
            f"held on any of them and no balance was recorded from it."
        )
    if balance.finding is DayFinding.AFTER_THE_FILE:
        return (
            f"{stated}, later than any day this file covers (it ends on "
            f"{outcome.declared_end}), so it does not say what the account "
            f"held on any of them and no balance was recorded from it.  A file "
            f"whose days run to the day you download it states one that can be "
            f"recorded."
        )
    if balance.finding is DayFinding.BEYOND_A_GAP:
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
    # **"Before it was imported" and not "before it"**: the record checked
    # against may lie INSIDE the file's own days, its opening worked back from
    # there (**ruling#4859** and **ruling#4870**).
    reason = (
        f"{stated}, which no day it covers reconciles with what was already "
        f"recorded before it was imported, so no balance was recorded from it.  "
        f"{_compared(balance)}"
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
        f"{_apart(balance)} from it too, it is {recorded.file_name}: delete that "
        f"import, import this file again, and then import "
        f"{recorded.file_name} again to put back any line only it held."
    )


def _placed_sentence(balance):
    """Return what the receipt says of a balance the import placed on a day.

    Args:
        balance: The :class:`~app.services.statement_import.ImportedBalance`.

    Returns:
        How firmly it is held, then whatever the owner has to judge: a day that
        is not the one the file names, a day that was guessed, or a recorded
        balance it disagrees with.

    **The gap between the two days is stated for every evidence level** rather
    than only the weakest.  An ordinary export's header sits a day past its last
    line; the developer's 2026-01-02..2026-03-31 export, pulled 2026-08-23, sits
    **145 days** past it and `$255.41` out.  A gap the owner can see is a gap the
    owner can judge.

    **A balance that disagrees is kept, and it offers no act** (**ruling#5117**):
    nothing has to be deleted or imported again for the next right file to be
    placed.
    """
    sentences = [EVIDENCE_COPY[balance.evidence].sentence]
    if balance.effective_on != balance.stated_on:
        sentences.append(
            f"The figure is placed at {balance.effective_on}, where "
            f"the file states it as of {balance.stated_on}."
        )
    if balance.finding is DayFinding.ASSUMED:
        # **A GUESSED day is said out loud** (plan step ``bank_import:X-gc``,
        # ruling **R-GN**).  The evidence level cannot carry it: a figure whose
        # day was solved can read ``uncorroborated`` too, once the balance it was
        # checked against is withdrawn.
        #
        # **It says no balance could check it, and never that nothing recorded
        # reaches the file** (**finding#4905**): the days before it can all be
        # recorded, the balance they held withdrawn.
        sentences.append(
            "Its day was taken from the file rather than worked out: this "
            "account held no balance from another statement to check it "
            "against."
        )
    if balance.disagreement is not None:
        sentences.append(_compared(balance))
        sentences.append(
            "Both balances are kept, and Books vs bank shows which one the app "
            "goes by."
        )
    return "  ".join(sentences)


def _balance_sentence(outcome):
    """Return what the receipt says about the file's own stated balance.

    Args:
        outcome: The :class:`~app.services.statement_import.ImportOutcome`.

    Returns:
        The sentences for a file stating none, for one placed nowhere, or for
        one on a day.
    """
    if outcome.balance is None:
        return "It states no balance, so there was none to check."
    if not outcome.balance.is_anchored:
        return _unplaced_sentence(outcome)
    return _placed_sentence(outcome.balance)


def import_flash(outcome):
    """Return the flash text and category for a successful import.

    **Three things about a file's figure earn a warning rather than a green
    tick**: no balance was recorded from it, whether because it states none or
    for any of :func:`_unplaced_sentence`'s reasons; its day was GUESSED (ruling
    **R-GN**, 2026-08-25); or it was recorded and disagrees with another
    statement held at least as firmly (**ruling#5117**).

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
    :attr:`~app.services.statement_import.ImportedBalance.finding` is the
    fact that separates them, and :func:`_balance_sentence` says it in words
    beside this colour.  A source that states its balance's own day never
    guesses one, so a card's first import earns no warning here.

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
        or outcome.balance.finding is DayFinding.ASSUMED
        or outcome.balance.disagreement is not None
    )
    balance = f"  {_balance_sentence(outcome)}"
    if not outcome.line_count:
        # A source that states the days it covers can cover a quiet month, and
        # what it recorded is those days: "nothing new" is false of it, and no
        # line of it was *already recorded* (task#5115).
        return (
            f"Recorded the days from {outcome.declared_start} to "
            f"{outcome.declared_end}.  This file holds no lines, so your bank "
            f"shows nothing posted on them.{balance}",
            "warning" if unproven else "success",
        )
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

    **A reason that ends in a full stop is printed without it**, because the
    caller puts one after the last and this puts a semicolon after the rest.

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
        said = reason.removesuffix(".")
        counts[said] = counts.get(said, 0) + 1
    return "; ".join(
        reason if count == 1 else f"{reason} ({count} lines)"
        for reason, count in counts.items()
    )


def _matches_sentence(filing) -> str:
    """Return what the receipt says of the matches the import made (step#7760, ruling#7756).

    **It names everything that was marked paid**, however many, since nobody pressed for any of
    it, and counts the rest: every match is in Done, below it on the page the import lands on.

    Args:
        filing: The :class:`~app.services.statement_match.ImportFiling`.

    Returns:
        The sentence, or the empty string where the import matched nothing.
    """
    count = filing.matched.applied_count
    if not count:
        return ""
    items = "an item" if count == 1 else "items"
    marked = f", which marked {filing.marked_paid}" if filing.newly_paid else ""
    return f"  {count} of the new lines matched {items} you already had{marked}."


def _rules_sentence(filing) -> str:
    """Return what the receipt says the owner's standing rules filed.

    **The DIRECTIONS are named separately, and none is assumed** (ruling
    **R-HT(a)**, plan step ``bank_import:X-gj-2a``).  This read "filed N of
    them as purchases worth X" while a rule could only ever file spending; a
    rule also files a DEPOSIT a standing income answer covers (**R-HT(a)**)
    and a merchant CREDIT (ruling **bank_import:R-II**, plan step
    ``bank_import:X-gj-2b-3``), and the flat sentence called each of those a
    purchase.  The figure is stated as a net rather than as spending, because
    a pass carrying several can come to any sign.

    **A card's cash back is not among them** (step#1038, ruling#5675): no
    rule files it, so it is :func:`_cash_back_sentence`'s, with its own
    figure, and this sentence's is :attr:`~app.services.statement_match
    .ImportFiling.rules_total`, which leaves it out.  Nor is a charge added to a
    bill already paid (:func:`_bill_charges_sentence`).

    Args:
        filing: The :class:`~app.services.statement_match.ImportFiling`.

    Returns:
        The sentence, or the empty string where the rules filed nothing.
    """
    outcome = filing.outcome
    classes = []
    if outcome.recorded_count:
        classes.append(f"{outcome.recorded_count} as purchases")
    if outcome.refunded_count:
        classes.append(f"{outcome.refunded_count} as refunds")
    if outcome.deposited_count:
        classes.append(f"{outcome.deposited_count} as income")
    if outcome.charged_count:
        # The card's own charges (step#1247): a merchant's rule files them,
        # under the item the card owns and in no envelope.
        classes.append(f"{outcome.charged_count} as interest or fees")
    if not classes:
        return ""
    # Only a rule mints an envelope (a NEW-ENVELOPE answer), so the clause
    # rides this sentence and never the cash back's.
    envelopes = (
        f", creating {outcome.envelopes_created} budget line(s) to hold them"
        if outcome.envelopes_created else ""
    )
    return (
        f"  Your standing rules filed {' and '.join(classes)}, "
        f"{filing.rules_total:+,.2f} in total{envelopes}."
    )


def _cash_back_sentence(filing) -> str:
    """Return what the receipt says of the card's cash back the import recorded.

    Step#1038, ruling#5675: a line the card's statement calls cash back is
    recorded with no rule of the owner's, so the sentence names what did it
    and where the money went -- the card's Cash back item, by the name the
    income door wrote it under -- and its own figure
    (:attr:`~app.services.statement_match.ImportFiling.redeemed_total`).

    Args:
        filing: The :class:`~app.services.statement_match.ImportFiling`.

    Returns:
        The sentence, or the empty string where the import recorded no cash
        back.
    """
    item = filing.outcome.cash_back_item
    if item is None:
        return ""
    return (
        f"  Recorded {filing.outcome.redeemed_count} line(s) of this card's "
        f"cash back under its {item} item, "
        f"{filing.redeemed_total:+,.2f} in total."
    )


def _bill_charges_sentence(filing) -> str:
    """Return what the receipt says of the charges the import added to bills already paid.

    Step#8039, ruling#8048.  **It names every bill, each with its charge**, for the reason
    :func:`_matches_sentence` names what was marked paid: nobody pressed for any of it.

    Args:
        filing: The :class:`~app.services.statement_match.ImportFiling`.

    Returns:
        The sentence, or the empty string where the import added none.
    """
    charges = filing.outcome.bill_charges
    if not charges:
        return ""
    bills = listed([
        f"{charge.charged_bill} ({money_text(abs(charge.amount))})" for charge in charges
    ])
    if len(charges) == 1:
        return (
            f"  1 of the new lines was exactly what was left of a bill you had paid, and was "
            f"added to it: {bills}."
        )
    return (
        f"  {len(charges)} of the new lines were exactly what was left of bills you had paid, "
        f"and were added to them: {bills}."
    )


def filing_sentence(filing) -> str:
    """Return what the import receipt says it did with no press.

    **What it matched comes first and apart from what it filed** (step#7760): a match adds
    nothing to his records, so no count or figure of what was filed has one in it
    (:func:`_matches_sentence`).

    **It names MONEY and not only a count** (ruling **R-GD(a)**'s rule, on the
    one act in this app nobody presses): a receipt for work the owner did not
    ask for in this request has to say what it moved, or it is a consent to an
    amount nobody stated.

    **What the owner's rules filed and the card's cash back are two
    sentences** (step#1038, ruling#5726), each with its own figure, because
    no rule files the cash back (ruling#5675): one sentence over both said
    *your standing rules filed* of a card holding no rule.  Both figures are
    read off the acts that landed (:attr:`~app.services.statement_match
    .ImportFiling.rules_total` and ``redeemed_total``), never tallied beside
    them.

    **It says what was WITHHELD in the same breath**, because a bound that
    says nothing about what it dropped reads as a clean sweep -- the sentence
    :class:`~app.services.statement_match.ReviewBounds` is built around.  A
    line this pass would file and did not is not a silence: it is the
    difference between *the import filed it* and *the import filed some of
    it*.  The withheld and refused lead-ins are true of a rule's line and of
    cash back alike; each reason says which it was (``_filing._held_back``).

    Args:
        filing: The :class:`~app.services.statement_match.ImportFiling`.

    Returns:
        One or more sentences, or the empty string for a pass with nothing to
        report -- which is every re-import of an overlapping span, because it
        records no fresh line and nothing is filed but a fresh one (**R-GI**).
    """
    if filing.says_nothing:
        return ""
    if filing.unavailable is not None:
        # **Neither "your standing rules" nor "filed" alone** (step#1038,
        # step#7760): the pass that could not run matches too, and files a
        # card's cash back, each with no rule.
        return f"  Matching and filing at import did not run: {filing.unavailable}."
    parts = []
    if filing.matched.applied or filing.outcome.applied:
        parts.append(_matches_sentence(filing))
        parts.append(_bill_charges_sentence(filing))
        parts.append(_rules_sentence(filing))
        parts.append(_cash_back_sentence(filing))
        # The import lands on Reconcile (step#7759), whose Done lists every line answered since
        # the newest import, with no bound.
        parts.append("  Each is under Done on this page, with an Undo.")
    if filing.withheld:
        parts.append(
            f"  {len(filing.withheld)} line(s) this import would have filed "
            f"were left for you to review instead: "
            f"{_counted([item.reason for item in filing.withheld])}."
        )
        # What to do about a row on another account, each thing once however
        # many lines it is about (``AlreadyHeld.said_once``).
        parts.extend(dict.fromkeys(
            f"  {advice}"
            for item in filing.withheld for advice in item.said_once
        ))
    if filing.matched.refused:
        parts.append(
            f"  {filing.matched.refused_count} line(s) this import tried to "
            f"match were refused, and still wait for you: "
            f"{_counted([item.reason for item in filing.matched.refused])}."
        )
    if filing.outcome.refused:
        parts.append(
            f"  {filing.outcome.refused_count} line(s) this import tried to "
            f"file were refused: "
            f"{_counted([item.reason for item in filing.outcome.refused])}."
        )
    return "".join(parts)


#: What a withdrawn placement leaves the account with, said once for both
#: removal receipts: an import's delete releases the balances other imports
#: had placed on its lines, and one line's Remove those worked out over its
#: day, and both leave the same state behind.
NO_CHECKED_BALANCE_LEFT = (
    "the account holds no checked balance from them; a later import can "
    "place one again."
)


def forgotten_merchants_sentence(count: int) -> str:
    """Return the receipt's clause for the merchants a removal forgot.

    **Merchants nothing has a reason to remember** (plan step
    ``bank_import:X-gd-1``): named by no surviving line and carrying no
    standing answer, so keeping them would be the table with no ceiling.  A
    merchant the owner HAS answered for stays, answer and all, which is why
    the count is of the unanswered ones alone.  Said once for both removal
    receipts, an import's delete and one line's Remove, since both forget by
    the one rule (``statement_import._reads._orphan_merchants_by``).

    Args:
        count: How many merchants the removal forgot.

    Returns:
        The clause with its two leading spaces, or ``""`` when it forgot
        none: rendered unconditionally the receipt would read "0
        merchant(s)" on every removal.
    """
    if count == 0:
        return ""
    return (
        f"  {count} merchant(s) were forgotten: nothing else named them and "
        f"you had stated no rule for them."
    )
