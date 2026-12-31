"""
Shekel Budget App -- The Books Boundary

ONE boundary, read two ways (ruling **balance:R-HG**: an account's books open
at the CLOSE of their opening day).  They state a closing BALANCE for that day
and every later one (:func:`books_state_balance`), and they hold MOVEMENT only
from the day after (:func:`books_hold`, whose first day is
:func:`first_movement_day`, the one spelling of "the day after") -- and,
beside them, the one statement of WHICH day of a planned row the movement
test is asked of (:func:`row_books_day`, rulings **R-PC86** and **R-PC89**) and
of whether an item's accounts hold it (:class:`BooksFloor`).
Pure date arithmetic -- no Flask, no SQLAlchemy, no clock -- so it imports
cleanly into the recurrence package, which is pure by design, and into
:mod:`app.services.cash_ledger` alike.

**Why a module of its own** (plan step ``pay_calendar:C18-a``, ruling
**R-PC85**).  :func:`books_hold` lived in ``cash_ledger._books`` while every
reader of it sat in or beside the cash ledger.  R-PC85 gave it a reader the
cash ledger cannot serve: the recurrence walk, which drops an occurrence whose
row would land on or before the books of an account the definition moves
money in (ruling **R-PC86**: compared on the day the row's money moves, with a
day ON the opening inside it).  That walk is pure and may not import an ORM package, so
the leaf moved to the tier both can reach -- ``CLAUDE.md`` rule 14's placement
clause, the move ``recurrence._row_date`` made for ``compute_due_date`` one
step over.  ``cash_ledger`` imports it back and re-exports it under its old
name, so every existing ``cash_ledger.books_hold`` reader is unchanged.
"""

from datetime import date, timedelta
from typing import NamedTuple

#: One civil day: the books open at the CLOSE of ``opened_on`` (ruling
#: **R-HG**), so the first day they can hold a movement is the next one.
_ONE_DAY = timedelta(days=1)


def first_movement_day(opened_on: date) -> date:
    """Return the first day books opening on *opened_on* may hold a movement.

    **"The day after the books open", spelled ONCE** (rule 14, plan step
    ``balance:X-f3c-2b-2c``).  The opening equity is the balance at the CLOSE
    of ``opened_on`` (ruling **R-HG**), so a movement dated on it is already
    inside the figure and the first day one may be dated is the next.  Two
    readers ask it: :func:`books_hold`, and
    :attr:`~app.services.balance_at.CashOutstandingDifference.span`, whose
    :class:`~app.services.balance_at.BooksSpan` starts on it.  *That span
    added a day of its own until this step, a second spelling of the boundary
    that every claim "a day of the books span is a books day" rested on
    staying in step with this one.*

    Args:
        opened_on: The day the account's books open.

    Returns:
        The day after *opened_on*.
    """
    return opened_on + _ONE_DAY


def books_state_balance(opened_on: date, day: date) -> bool:
    """Return whether books opening on *opened_on* state a balance for *day*.

    **The BALANCE half of R-HG** (ruling **R-BAL286**, plan step
    ``balance:X-f3c-2b-2c``).  The opening equity IS the closing balance of
    ``opened_on``, so the books know their balance from that day on -- one
    day EARLIER than they hold a movement (:func:`books_hold`).  A day before
    it has no balance the books ever stated, because they did not exist yet:
    no figure the fold carries there is a balance they held, whether the
    opening level read flat backwards or a declaration back-dated below the
    opening (finding **N-400**: under books opened Jan 1 at ``500.00``, the
    app before this step showed ``500.00`` on Dec 19 and ``510.00`` on Dec 20,
    the day a ``510.00`` declaration was dated).  The books-vs-bank
    comparison (:mod:`app.services.bank_agreement`) is its one reader.

    Args:
        opened_on: The day the account's books open.
        day: The civil day whose closing balance is asked about.

    Returns:
        ``True`` when *day* is the opening day or later.
    """
    return day >= opened_on


def books_hold(opened_on: date, day: date) -> bool:
    """Return whether books opening on *opened_on* may record money on *day*.

    **THE movement comparison the books boundary is about, stated once**
    (ruling **R-HG**; the BALANCE reading beside it is
    :func:`books_state_balance`).  An account's opening equity is the balance
    at the CLOSE of ``opened_on``, so a day on or before it is ALREADY INSIDE
    the figure and recording money there counts it twice.  Every refusal in
    ``cash_ledger._books`` asks this and none re-spells it.

    **It is ``>`` and not ``>=`` -- spelled as "on or after**
    :func:`first_movement_day` **" so the day after has one home -- and that
    is the whole of R-HG's ruled half.**  The ruling weighed the start-of-day
    reading -- refuse only a STRICTLY earlier movement -- and rejected it,
    because
    ``account_service.create_account`` stores the balance a human typed *as
    of* a day, which is that day's close, and admitting a same-day movement
    leaves the harm alive for exactly the rows finding **N-378** measured: on
    a MODELLED account the correction that heals the double count books to
    ``unrealized_change``, so a transfer becomes market performance that never
    unwinds.  Stating it in one function is what stops the two readings
    drifting apart across its call sites -- every refusal in
    ``cash_ledger._books``; ``statement_match`` (``_gaps._split_at_books_open``);
    a planned item's own day, by :meth:`BooksFloor.holding` alone, for the
    recurrence walk (``ResolvedRecurrence.held_by_the_books``,
    plan step ``pay_calendar:C18-a``: ruling **R-PC86** chose this same strict
    reading for a GENERATED row, so a bill due on the opening day is inside
    the opening exactly as a movement settled that day is) and for a saved row
    (``definition_unarchive.own_day_held``); and
    ``bank_agreement`` (on which days the books' MOVEMENT is known to the
    books-vs-bank comparison, plan step ``balance:X-f3c-2b-2c``, rulings
    **R-BAL285** and **R-BAL291**: a bank line on the opening day is inside
    the opening, and every later day is the books'), the sites a grep finds
    on 2026-10-14 -- and across the SQL tier, which
    states it once too, as ``budget.books_hold``, which every predicate
    there asks rather than re-spelling.  *It said TWO in
    ``statement_match``, the second being ``_undisposed.awaiting_review_count``
    open-coding the same ``>`` as a COLUMN EXPRESSION because a SQL filter
    cannot call a Python predicate.*  Plan step ``bank_import:X-gm`` deleted
    that count in favour of a walk over the rows ``_split_at_books_open``
    already bounds, so the exception it stated no longer exists and this
    census is re-read rather than decremented.  It was open-coded in five
    PL/pgSQL predicates until plan step X-f3c-2b-2b's adversarial design
    review counted them, three of which that step had just added under a
    docstring claiming the comparison was stated once.

    Args:
        opened_on: The day the account's books open.
        day: The civil day money is claimed to have moved.

    Returns:
        ``True`` when *day* falls after the books opened -- on or after
        :func:`first_movement_day`, the one spelling of that day -- so the
        movement is outside the opening equity and may be recorded.
    """
    return day >= first_movement_day(opened_on)


class BooksDay(NamedTuple):
    """The day of a planned row that the books are compared with, and which day it is.

    :func:`row_books_day`'s answer, carried whole because a sentence quoting the
    day has to say which it is to be true.  **The two travel together**: one item
    can be compared on its paycheck's last day in one paycheck and on the day its
    money moves in the next (its answer for money left over is dated, step#6530),
    so nothing can say it for the item.

    Attributes:
        day: The day :func:`books_hold` is asked of.
        ends_a_paycheck: Whether *day* is the row's paycheck's last day (an
            envelope, ruling **R-PC89**) rather than the day its money moves.
        due_on: The day it is due, where a closed bank moves its money off that
            day (:mod:`app.utils.money_day`); ``None`` where *day* says it all.
    """

    day: date
    ends_a_paycheck: bool
    due_on: date | None = None

    @property
    def named(self) -> date:
        """The day a page knows it by: the one it is due, or its paycheck's last."""
        return self.day if self.due_on is None else self.due_on

    def where(self) -> str:
        """Return the day in a sentence.

        ``due 2026-01-01``, or ``in the paycheck ending 2026-09-23``.  Where a closed
        bank moves its money, both days: ``due 2026-01-18 (its money moves 2026-01-16)``.
        """
        if self.ends_a_paycheck:
            return f"in the paycheck ending {self.day.isoformat()}"
        moves = "" if self.due_on is None else f" (its money moves {self.day.isoformat()})"
        return f"due {self.named.isoformat()}{moves}"

    def on_a_loan(self) -> "BooksDay":
        """Return the day a LOAN's start is compared with: the earlier of its two.

        A payment due on or before the day the loan began is none of its installments,
        whenever the bank takes it, and money that moves on or before that day is inside
        what the loan began owing.
        """
        if self.due_on is None or self.day < self.due_on:
            return self
        return BooksDay(self.due_on, ends_a_paycheck=False)


class HeldByBooks(NamedTuple):
    """A planned item some account's start holds: it is counted there already.

    Attributes:
        compared: The day of it that start holds.
        opened_on: The day that account's books start.
    """

    compared: BooksDay
    opened_on: date


class BooksFloor(NamedTuple):
    """Where the books of the accounts an item moves money in start.

    **A loan is asked two questions where every other account is asked one** (step#1253's
    Decision).  An opening balance says what the bank had taken by the end of its day, so
    it is compared with the day the money moves.  A loan's start says that and which
    installments the loan has, which goes by the day each is due.  $100.00 due Sunday,
    Jan 18 and taken on Tuesday the 20th is owed from checking opened on the 19th, and is
    no payment of a loan begun that day.

    Attributes:
        opened_on: The latest day any of them starts, or ``None`` where none does.
        loan_began: The latest day a loan among them began, or ``None`` for no loan.
    """

    opened_on: date | None
    loan_began: date | None = None

    def holding(self, compared: BooksDay) -> HeldByBooks | None:
        """Return the day and the start that hold an item compared on *compared*, if any do.

        Args:
            compared: :func:`row_books_day`'s answer for it.

        Returns:
            Those of the latest start that holds it, the one an owner has to move it past,
            the loan's where two start one day; or ``None`` where it falls after them all.
        """
        held = [
            HeldByBooks(day, start)
            for start, day in (
                (self.loan_began, compared.on_a_loan()), (self.opened_on, compared),
            )
            if start is not None and not books_hold(start, day.day)
        ]
        return max(held, key=lambda one: one.opened_on, default=None)


def row_books_day(
    due_on: date, moves_on: date, period_end: date, *, is_envelope: bool,
) -> BooksDay:
    """Return the day of a planned row that the books are compared with.

    **THE one statement of which day that is** (plan step
    ``pay_calendar:C18-a``), asked by its two readers.  The recurrence walk
    asks it of the day the regeneration WOULD give a row
    (``recurrence._placement._lands_inside_the_books``, through
    ``ResolvedRecurrence.books_day``), and the doors that refuse to strand a
    still-projected row below the books (``app.services.planned_rows_books``:
    the opening restatement, ruling **R-PC88**; a recurring definition's
    edit, rulings **R-PC90** / **R-PC91**; a revert, ruling **R-PC97**; the
    unarchive) ask the WALK which occurrences its books drop, since the
    regeneration re-dates every row its walk names -- a door reading only a
    row's stored day, which the first cut did, would let through a save the
    walk strands a row by.  Each door also asks it of the row's STORED day
    (``definition_unarchive.own_books_day``) against the books of the
    account the row sits on, because the balance counts a row there, on the
    day it carries: first for the rows no walk names -- a rule-less or
    undated row at an unarchive (ruling **R-PC96**), an orphan a rule edit
    left behind (ruling **R-PC98**) -- and since ruling **R-PC99** for every
    planned row.

    **A bill is compared on the day its MONEY MOVES** (ruling **R-PC86**, and
    step#1253's Decision for a closed bank): the day it is due, unless its bank is
    closed then (:func:`~app.utils.money_day.money_day`).  An opening balance holds
    what the bank had taken by the end of its day.  $500.00 due Sunday, Jan 18 and
    taken the business day before is in a balance of Friday, Jan 16; taken the
    business day after, on Tuesday the 20th, it is not in one of the 19th.  On a
    card its money moves the day it is due, never earlier than the day the
    row came onto it (ruling#4836, ruling#4837), which each reader has
    settled before it asks: the walk in ``ResolvedRecurrence.row_date``, a
    stored row in its own ``due_date``.  **An envelope is compared on its paycheck's LAST
    day** (ruling **R-PC89**): its row is dated on one day but its money is
    spent across the whole paycheck, so an envelope in the paycheck the books
    open inside is still owed from the opening onward.  The ruling accepted
    the cost: whatever of it was spent before the opening sits inside the
    opening balance too, reserved twice until the owner lowers it.

    Args:
        due_on: The row's due day.
        moves_on: The day its money moves, *due_on* itself where no closed bank moves it.
        period_end: The last day of the paycheck the row lives in.
        is_envelope: Whether the row takes purchases in that paycheck (its
            definition's :meth:`~app.utils.leftover.LeftoverSetting.is_envelope_on`).
            A transfer never does.

    Returns:
        The :class:`BooksDay`.
    """
    if is_envelope:
        return BooksDay(period_end, ends_a_paycheck=True)
    return BooksDay(
        moves_on, ends_a_paycheck=False, due_on=None if moves_on == due_on else due_on,
    )
