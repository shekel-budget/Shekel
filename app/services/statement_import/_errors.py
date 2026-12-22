"""The statement import's refusals: every exception the import door can raise.

**Moved here verbatim from** :mod:`app.exceptions` (step#2232,
ruling **R-IR**: pylint's 1,000-line module ceiling stays, and the session
that breaks a module is the one that splits it).  That module stood at 975
lines, and the refusal step#2232 adds would have taken it past the ceiling;
the import's family is the one cut that is a subject of its own -- raised
only by this package, caught only by the statement routes through
:class:`StatementImportError` -- so it lives beside the door that raises it,
as :class:`~app.services.pay_calendar._eras.PayCalendarError` does beside
its own.  The classes moved byte-for-byte from :mod:`app.exceptions` in a
commit of their own, and only their import site changed: a module of this
package reads them from here, and every other importer from
:mod:`app.services.statement_import`.  The same plan step then changed
:class:`StatementLineIdMoved`'s advice and added
:class:`StatementLineIdsShareALine`, in its own later commit.  step#1241
gave the three refusals a recorded line stands behind a base of their own,
:class:`StatementLineInTheWay`, whose day the import door leads to.

Services-boundary discipline (``CLAUDE.md`` Architecture): no ``flask``
import; a route renders the message.
"""

from datetime import date
from decimal import Decimal

from app.exceptions import ShekelError


class StatementImportError(ShekelError):
    """A statement import was refused.  The base every refusal shares.

    Every subclass below REFUSES THE WHOLE IMPORT and writes nothing: the
    import door runs inside one unit of work, so a file that is wrong in one
    line leaves the database exactly as it was.  That is deliberate rather than
    convenient -- a half-recorded statement is a statement whose running-balance
    chain no longer closes, and the chain is the only self-check the app has
    over a record it did not author.

    Routes catch THIS and render the message; the subclasses exist so that a
    raise site says which refusal it is, and so a caller that wants to tell
    "not this account" from "the file contradicts itself" can.
    """


class StatementParseError(StatementImportError):
    """The uploaded file is not the shape its chosen adapter reads.

    A wrong file, a wrong source, or an export the institution has changed.
    Raised before anything is looked up, so it says nothing about the account.
    """


class StatementIntegrityError(StatementImportError):
    """The file contradicts ITSELF: its running-balance chain does not close.

    A source carrying a per-line running balance states the same account twice
    -- once as a sequence of amounts and once as a sequence of balances -- and
    the two must agree (``previous balance + this amount = this balance``).
    When they do not, one of three things is true: the export is missing lines,
    the adapter has ordered them wrongly, or the file has been edited.  All
    three make the record untrustworthy, and this is the one moment the app can
    tell.

    Attributes:
        break_count: How many consecutive pairs failed.
        first_break: A human-readable description of the earliest one.
    """

    def __init__(self, break_count, first_break):
        self.break_count = break_count
        self.first_break = first_break
        super().__init__(
            f"This statement does not add up: {break_count} place(s) where "
            f"the running balance does not follow from the line before it.  "
            f"The first is {first_break}.  Nothing was imported.  Re-export "
            f"the full span from your bank rather than a partial one."
        )


class StatementBalanceUnexplained(StatementImportError):
    """The file's own running-balance CHAIN reaches its header figure on no day.

    :class:`StatementIntegrityError`'s sibling, and separate from it because
    the two name different defects in the same chain and a shared message would
    state the wrong cause.  That one is a BREAK -- one line's balance does not
    follow from the line before it -- and points at the pair.  This one is a
    chain that is internally sound and still cannot produce the figure the
    file's own header states.

    A statement claims a balance and lists lines.  Where the file states a
    balance beside every line it states its own opening, so the claim is
    reconciled by the day ``d`` where ``stated - sum(lines up to d) == opening``
    (plan step ``bank_import:X-f6e-1``, ruling **R-GF**).  Real exports need
    that flexibility: the developer's 2026-08-16 file states 2026-08-13's
    closing over a list containing two 2026-08-14 lines, and it reconciles at
    08-13.  When NO day does, the file disagrees with itself, and a re-export
    is the answer.

    **It fires ONLY against the file's own chain, never against what the app
    has recorded**, and that bound is the whole of its honesty.  A mismatch
    with recorded history has innocent explanations the file cannot be blamed
    for -- a date-range export states the CURRENT balance, so the movements
    explaining it are simply not in the file -- and an earlier draft refused on
    that too.  An adversarial review reproduced it rejecting an honest export
    and telling the owner to delete an import, with a figure the bank's file
    had never asserted (2026-08-23).  An unplaceable claim is recorded
    unanchored instead.

    Attributes:
        stated: What the file's header claims the account held.
        implied: What its own chain puts the account at after its last line.
        detail: The sentence naming both, for the person who uploaded it.
    """

    def __init__(self, stated, implied, detail):
        self.stated = stated
        self.implied = implied
        self.detail = detail
        super().__init__(
            f"This statement disagrees with itself: {detail}.  Nothing was "
            f"imported.  Re-export the full span from your bank."
        )


class StatementAccountKindMismatch(StatementImportError):
    """The source exports one KIND of account and this account is another.

    A card's export chosen on an account that is not a card, or a bank
    account's export chosen on a debt (plan step ``bank_import:X-hf``,
    step#1242).  :class:`StatementAccountMismatch` cannot catch it: that one
    compares the file's own account name with the one recorded before, and a
    FIRST import has none recorded, so the wrong account would be learned as
    the right one.

    **It is also what keeps a debt's balance in the held sign**
    (**finding#1512**, ruling **credit_card:R-CC47**).  A bank that states what is
    OWED as a positive figure would otherwise have it recorded as money the
    account holds, off by twice the debt; only a reader built for a card's
    file has answered for that sign.

    Attributes:
        account_name: The Shekel account the file was offered to.
        for_a_card: Whether the source exports a card's statement.
    """

    def __init__(self, account_name, *, for_a_card):
        self.account_name = account_name
        self.for_a_card = for_a_card
        cause, remedy = (
            (
                f"This kind of file is a credit card's statement, and "
                f"'{account_name}' is not a credit card.",
                "Import it on the statements page of the card it is for.",
            )
            if for_a_card else
            (
                f"This kind of file is a bank account's statement, and "
                f"'{account_name}' is an account you owe money on.",
                "Import it on the statements page of the bank account it is "
                "for.",
            )
        )
        super().__init__(f"{cause}  Nothing was imported.  {remedy}")


class StatementAccountMismatch(StatementImportError):
    """The file names an account other than the one it is being imported into.

    Ruling **R-FP** makes the source-account mapping a FACT rather than a
    guess: the first import for an account records what its source calls that
    account, and every import after it is checked against the record.  This is
    that check failing -- importing the card's export into Checking, or one
    person's export into another's account.

    **It fires in two arms, and each names whose pairing is in the way**
    (:func:`~._identity.verify_identity`): this account was paired with
    another of the source's accounts (*recorded*), or another of the owner's
    accounts is paired with the file's (*claimed_by*).  Exactly one is given.
    *Until step#1241 the second arm passed a phrase where the first passes a
    pairing, and the sentence read that this account "has been imported from
    'another of your own accounts, which has already imported it' before",
    which is false: in that arm this account has no pairing at all.*

    **The message names the repair, because the mapping itself can be the
    thing that is wrong** (plan step ``bank_import:X-f6a-4``, finding
    **N-302**).  It is learned from a FIRST import and was, until that step,
    unremovable -- so an owner who chose the wrong Shekel account once could
    never import that account's statements again.  Deleting every import an
    account holds from a source now clears the mapping with the last of them,
    and the next import learns it afresh.

    Attributes:
        submitted: What the uploaded file calls its account.
        recorded: What the source called THIS account when its pairing was
            first recorded, or ``None`` in the other arm.
        claimed_by: The name of the owner's OTHER account paired with
            *submitted*, or ``None`` in the first arm.  The owner's own, so
            naming it discloses nothing (both lookups are owner-scoped).
    """

    def __init__(
        self, submitted: str, *,
        recorded: "str | None" = None, claimed_by: "str | None" = None,
    ):
        self.submitted = submitted
        self.recorded = recorded
        self.claimed_by = claimed_by
        # **The repair is on whichever account HOLDS the pairing, and the two
        # arms hold it in different places** -- so the sentence naming it is
        # per arm rather than appended to both.  A first version appended one
        # sentence pointing at "this account's statements page", which is right
        # for the first arm and WRONG for the one that fires when another of
        # the owner's accounts claims the file: there this account has no
        # pairing at all, and deleting its imports clears nothing.  That is the
        # arm the repair door exists for -- import into the wrong account, then
        # try the right one -- so it was the arm the sentence had to serve.
        # Found by adversarial security review 2026-08-20.
        if claimed_by is None:
            cause = (
                f"This file is for account '{submitted}', but this Shekel "
                f"account has been imported from '{recorded}' before."
            )
            repair = (
                "If the recorded pairing is itself wrong, delete this "
                "account's imports on its statements page: the last one takes "
                "the pairing with it."
            )
        else:
            cause = (
                f"This file is for account '{submitted}', which your Shekel "
                f"account '{claimed_by}' has already been imported from."
            )
            repair = (
                f"If that pairing is wrong, it is on '{claimed_by}', so that "
                f"is where to clear it: delete its imports on its own "
                f"statements page, and the last one takes the pairing with it."
            )
        super().__init__(
            f"{cause}  Nothing was imported.  Choose the matching account, or "
            f"check that you exported the right one.  {repair}"
        )


def _quoted(wordings: "tuple[str, ...]") -> str:
    """Return *wordings* quoted and joined as a sentence lists them.

    Args:
        wordings: One wording or more, in the order to name them.

    Returns:
        ``'A'``, ``'A' and 'B'``, or ``'A', 'B' and 'C'``.
    """
    quoted = [f"'{wording}'" for wording in wordings]
    if len(quoted) == 1:
        return quoted[0]
    return f"{', '.join(quoted[:-1])} and {quoted[-1]}"


class StatementLineInTheWay(StatementImportError):
    """A refusal that a RECORDED line stands behind, repaired by removing it.

    step#1241 (finding#1458, ruling#5281).  :class:`StatementLineConflict`,
    :class:`StatementLineIdMoved` and :class:`StatementLineIdsShareALine`
    each refuse a file because of what the app already holds in ONE
    ``(day, amount)`` group, and each is repaired by removing the recorded
    line, or lines, in the way and importing the file again.  The import
    door sends the owner to the page of the lines posted on that day, each
    with its own Remove (``accounts.statement_lines``), and the sentence
    this class ends every one of them with says so.

    **The sentence used to say to delete imports, and that repaired nothing
    it named.**  From plan step ``bank_import:X-f6b-1`` until step#1241 a
    line went only with the LAST import showing it, its ids with it
    (**ruling#2233**), so deleting "the import that recorded it" left the
    file refused while another import still showed the line, and deleting
    every import that did took every line and accepted match those imports
    alone held.

    **Removing the lines named clears this refusal, and every one is
    needed.**  Each refusal names every recorded line whose presence refuses
    the file in its group: one line for the two id refusals (the line
    holding the id), and for a restatement every line of this source the
    file no longer states, since one left beside a line the file states that
    the app does not hold refuses the file again.  A file can hold more than
    one such group, and the door refuses on the first it meets, so importing
    it again can name another.

    Attributes:
        recorded: ``(posted_on, amount)`` -- the group of the recorded line,
            or lines, in the way.  The reconciliation's own group key
            (:func:`app.services.statement_import.group_key`).
    """

    def __init__(
        self, recorded: "tuple[date, Decimal]", cause: str,
        in_the_way: int = 1,
    ):
        """Store the group and end *cause* with the repair.

        Args:
            recorded: The group of the recorded line(s) in the way.
            cause: What the file states against them, ending "Nothing was
                imported." and why the app will not record it.
            in_the_way: How many recorded lines must go for the file to be
                recorded; one for every refusal but a restatement.
        """
        self.recorded = recorded
        day = recorded[0]
        repair = (
            f"If the recorded line is the wrong one, remove it on the page of "
            f"bank lines posted on {day}, then import this file again."
            if in_the_way == 1 else
            f"If those {in_the_way} recorded lines are the wrong ones, remove "
            f"all {in_the_way} on the page of bank lines posted on {day}, "
            f"then import this file again."
        )
        super().__init__(f"{cause}  {repair}")

    @property
    def posted_on(self) -> date:
        """Return the day the recorded line(s) in the way posted.

        The day of the page the import door sends the owner to.
        """
        return self.recorded[0]


class StatementLineIdMoved(StatementLineInTheWay):
    """A source's own id for a line now names a different day or amount.

    Plan step ``bank_import:X-f6b-1``, ruling **R-BI10**.  A source that
    carries its own line ids (an OFX ``FITID``) has ONE
    line per id, and the reconciliation pairs an incoming line to the line
    this source holds that id on before it compares any wording.  That
    pairing is within a ``(day, amount)`` group, so a file stating a held id
    on a DIFFERENT day or amount is the one shape it cannot pair and must not
    record: the file means a second line under an id this source holds on
    one.  The door refuses it here, before the pairing
    (``_plan._refuse_moved_ids``); ``uq_line_source_ids_account_source_external``
    (step#2232) refuses the same state to a writer outside the
    door and to two imports racing through it.

    **The line in the way is the one holding the id**, on the day the
    source first showed it (:class:`StatementLineInTheWay`): removing it
    takes the id with it, and the file's line is then new.

    Attributes:
        external_id: The id the source reused.
        recorded: ``(posted_on, amount)`` -- the line this source holds the id
            on (:attr:`StatementLineInTheWay.recorded`), because that is
            exactly the pair the id failed to agree with.
        stated: ``(posted_on, amount)`` this file states for it.
    """

    def __init__(
        self, external_id: str, recorded: "tuple[date, Decimal]",
        stated: "tuple[date, Decimal]",
    ):
        self.external_id = external_id
        self.stated = stated
        super().__init__(
            recorded,
            f"This file states line id '{external_id}' on {stated[0]} for "
            f"{stated[1]}, while this source has already shown that id on "
            f"{recorded[0]} for {recorded[1]}.  Nothing was imported.  A "
            f"source names one line per id, so while that line is recorded "
            f"the app will not record a second under it.",
        )


class StatementLineIdsShareALine(StatementLineInTheWay):
    """A file states two ids as two lines that this source holds on ONE line.

    step#2232.  A recorded line can hold two ids from one source:
    the reconciliation pairs by this source's id first and by its wording
    after (ruling **R-BI10**), so a file whose line carried a NEW id and the
    wording of a held line was paired to that line, and the line gained the
    second id.  A later file that states BOTH ids, as two lines of one
    ``(day, amount)`` group, says the two are separate transactions where the
    app holds one.  The id step pairs both to that one line, which would be
    two sightings of it from one import
    (``uq_statement_line_sightings_line_import``), and recording either on
    another line would put a held id on a second line
    (``uq_line_source_ids_account_source_external``), so the door refuses the
    file first (``_plan._refuse_ids_sharing_a_line``).  *Until that key
    existed the id step paired only the first, the second fell to the steps
    after it, and the door recorded it on another line silently -- the state
    the key exists to refuse.*

    **It refuses rather than moving an id to a new line**, because the app
    cannot tell which earlier pairing was the mistake, and an observation
    quietly rewritten is what ruling **R-FL** exists to prevent.

    **The line in the way is the one holding both ids**
    (:class:`StatementLineInTheWay`): removing it takes both, and the file's
    two lines are then new.

    Attributes:
        external_ids: The two ids, in the order the file states them.
        recorded: ``(posted_on, amount)`` -- the one line this source holds
            both on (:attr:`StatementLineInTheWay.recorded`).
    """

    def __init__(
        self, external_ids: "tuple[str, str]",
        recorded: "tuple[date, Decimal]",
    ):
        self.external_ids = external_ids
        first, second = external_ids
        super().__init__(
            recorded,
            f"This file states line ids '{first}' and '{second}' as two lines "
            f"on {recorded[0]} for {recorded[1]}, while this source has "
            f"already shown both ids on one recorded line.  Nothing was "
            f"imported.  A source names one line per id, so while that line "
            f"is recorded the app will not record a second line under "
            f"either.",
        )


class StatementLineConflict(StatementLineInTheWay):
    """A line already recorded now states something DIFFERENT.

    The app holds a line the file no longer states, and the file states a line
    at the same day and amount that the app cannot account for.  The bank has
    RESTATED a line the app recorded as an observation -- and an observation
    quietly rewritten is exactly what ruling **R-FL** exists to prevent.

    **That is a claim about a GROUP, not about a slot** (plan step
    ``bank_import:X-f6a-4``).  A line's stored identity ends in an ordinal this
    app mints, and comparing an incoming line against whatever sits at its
    ordinal fired on two events the bank had not restated at all: two same-day
    same-amount lines listed in the other order, and a genuinely new line the
    bank inserted ahead of a recorded one.  Both refused a whole file.  The
    reconciliation now pairs on the wording the bank itself wrote
    (:func:`app.services.statement_import.pair_by_statement`), so what reaches
    here is a contradiction rather than a re-ordering.

    **It refuses rather than overwriting, and refuses rather than ignoring**,
    which is a deliberate choice between three bad options on an event that has
    never been observed: across the developer's 2026-07-19, 2026-08-16 and
    2026-08-18 exports -- 1,041 lines, 0 groups holding more than one member --
    there were 0 restatements.  Overwriting would destroy the original
    observation with no record; ignoring would leave the app holding a line the
    bank no longer states.  Refusing puts a human in front of the only case
    where those differ.

    **It names EVERY recorded line in the way, and one of the file's.**
    The reconciliation declined to pair the two sides, so there is no
    correspondence to name, and a message asserting one would be a true
    sentence about the wrong problem.  But the recorded side is the repair
    (:class:`StatementLineInTheWay`): any one of them left beside a line the
    file states and the app does not hold refuses the file again, so naming
    one of several sent the owner back to a refusal.  *Until step#1241 it
    named one example of each side.*  The file's side is one example, since
    no repair is made to the file.

    Attributes:
        recorded: ``(posted_on, amount)`` -- the group both sides are in
            (:attr:`StatementLineInTheWay.recorded`).
        unstated: What THIS source last called each recorded line of the
            group the file no longer states, in the order they were recorded:
            the lines in the way.
        submitted: One wording the file states that the app does not hold.
    """

    def __init__(
        self, recorded: "tuple[date, Decimal]", unstated: "tuple[str, ...]",
        submitted: str,
    ):
        self.unstated = unstated
        self.submitted = submitted
        posted_on, amount = recorded
        held = (
            _quoted(unstated) if len(unstated) == 1 else
            f"{len(unstated)} lines, {_quoted(unstated)},"
        )
        super().__init__(
            recorded,
            f"On {posted_on} this file states '{submitted}' for {amount}, "
            f"which this account does not hold -- while it holds {held} for "
            f"that day and amount, which this file does not state.  Nothing "
            f"was imported.  A statement line is a record of what your bank "
            f"showed, so the app will not overwrite one.",
            in_the_way=len(unstated),
        )
