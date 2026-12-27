"""
Shekel Budget App -- The Rows a Definition's Unarchive Brings Back

ONE statement of which rows unarchiving a recurring definition restores (plan
step ``pay_calendar:C18-a``, rulings **R-PC93** and **R-PC95**, developer
2026-09-23), read by the one act that restores them
(``routes/_unarchive_act.unarchive_definition``) and by the
doors that refuse to strand a planned row below an account's books
(``app.services.planned_rows_books``).

**Why the refusal reads it.**  Archiving a definition hides its still-Projected
rows, and unarchiving brings them back.  A books move made while the
definition was archived saw no live row to strand, so it went through; the
unarchive then restored rows inside the opening balance, and a recurring
transfer's unarchive -- whose maintain pass retires a row the rule no longer
names -- deleted the current paycheck's row without a word, measured by the
C18-a round-2 review.  R-PC93 treats the rows an unarchive would bring back as
planned rows at every door that moves a definition's books.  That holds only
while the refusal counts EXACTLY the rows the unarchive restores, which is why
both read :class:`UnarchiveScope`: two spellings of one scope are two homes
that have to agree (``CLAUDE.md`` rule 14).

**A row its definition's books already drop STAYS DELETED** (ruling
**R-PC95**, the C18-a round-3 review's H-C).  The archive's hide and the
owner's own delete of one occurrence write the same flag -- a hand delete of
a recurring row is a SOFT delete, whose tombstone keeps the maintain pass from
re-creating the occurrence -- and nothing on the row tells the two apart.  So
an unarchive that restored every soft-deleted row also restored one its owner
deleted while the definition was active, below the books when those had
since moved past it (allowed: a deleted row is not planned), inside the
opening balance: measured through the real routes, on dev and on this step
alike, the row's $10.00 counted a second time.  Now the rows answering an
occurrence the books drop, as they stand when the definition is unarchived,
are left deleted, and the unarchive says so (:func:`stays_deleted_notice`),
naming every one.  **The scope judges each hidden row as it stands and never
asks how the row got there.**  A hand delete made before a books move is one
way; the C18-a round-4 review measured another -- an unpaid copy revived by a
status revert (refused since ruling **R-PC97**) and then hidden by the
archive -- and it refuted the sentence this paragraph used to end on, that
such a row "can only be one its owner deleted by hand".  So no argument about
which writers can leave one is made here.

**A row a walk names is judged by the WALK for what its schedule drops**
(the round-1 review's finding H1): :func:`dropped_by_the_books` asks
:func:`~app.services.recurrence.occurrence_walk` which occurrences the books
drop, and a row is matched to one by its date, ``occurs_on`` -- the same
question, of the same producer, the refusals ask.  By its date and not by its
place in the line, which the maintain pass matches by first (step#5216):
which side of the books a day falls on is one answer for every row on it.  The
day a row is DUE would be wrong for THAT question, because the regeneration
re-dates every row its walk still names.

**Every row is ALSO judged by its OWN day, against the books of the account
it SITS ON** (:func:`own_day_held`; rulings **R-PC96**, **R-PC98** and
**R-PC99**).  R-PC96 (the round-4 review's H1) began it for the rows NO walk
names: a rule-less definition's rows -- an item that no longer repeats, a
one-time transfer -- and a recurring definition's rows answering no
occurrence (``occurs_on`` ``NULL``, a carried-forward leftover) have no
occurrence to look up, and the scope used to restore every one of them:
measured, an archived $50.00 transfer whose cadence was cleared while it was
archived came back due ON its books after a restatement onto that day,
$50.00 counted a second time.  R-PC98 (the round-5 review's H2) added the
ORPHAN, a recurring definition's row whose ``occurs_on`` its CURRENT walk
names nowhere, left behind by a rule edit -- measured, a start moved later
while archived, the books restated onto the second old row's day, and the
unarchive restoring both old rows inside the opening, ``-$20.00`` counted a
second time.  No regeneration re-dates either, so the stored day IS the day:
the one picker (:func:`~app.utils.books_boundary.row_books_day`: the due
day, or the paycheck's last day for an envelope) gives the day
:func:`~app.utils.books_boundary.books_hold` compares.  **R-PC99** (the
round-6 review's H1) fixed WHICH books: the ones of the account the row
sits on (:func:`~app.services.balance_at.row_books_opened_on`), which the
balance counts it in, never its definition's.  A definition's account move
leaves the rows of paychecks that had already ended on the account it left;
measured, that account restated past two such rows committed with the
forecast at ``-$100.00`` where the books rule gives ``-$80.00``, orphans and
named rows alike.  So the own-day judgment asks every hidden row, named or
not, and the walk's judgment above asks the named ones as well.  Every door
that bounds a planned row by the books asks the same two questions, not only
here (``app.services.planned_rows_books``).

**A row that came due while its item was archived does not come back** (**ruling#5206**,
:class:`~app.services.time_archived.TimeArchived`), so a door that moves the books of an item
still archived counts none (:attr:`UnarchiveScope.given_up`).  $50.00 on the 10th archived Mar
15 holds back no opening moved to Jun 30 on Jul 20: April's to June's are owed by nobody.  The
unarchive has removed them by the time it asks (:mod:`app.services.definition_return`).

**A hidden row is on the account it comes back on when it is asked** (step#5218's
Decision, from **ruling#5375**): the unarchive and the chooser's "use" first put each one
that follows its definition on the account that gives its day
(:func:`hidden_rows_that_follow`), as a save does a row it can see.  A door that refuses a
move of the books asks of it where it was hidden.

**The conflict chooser's "use the template" restores by this scope too**
(ruling **R-BAL253**, developer 2026-10-09, "Leave it deleted, both kinds"):
both engines' ``resolve_conflicts`` ask
:func:`~app.services.use_the_template.restored_by_use`, which
narrows a definition's scope to the deleted rows the owner picked
(:attr:`UnarchiveScope.among`), so a row its books hold stays deleted and is
named in this module's sentence.  Measured before it, through the edit route
and the chooser's Apply: a deleted ex-Paid transfer due on Savings' opening
day, its definition re-priced to $60.00, came back as a live plan inside the
books, Savings $600.00 where the books give $540.00.

**The root is not fixed here.**  An unarchive still restores a row its owner
deleted by hand ABOVE the books, and so does the conflict chooser, which never
asks whether the rule still names the row's occurrence (ledger row
**REC-535**): both follow from the shared flag, which ledger row
**REC-536** holds.  step#5217 stores the two facts apart, so an unarchive
leaves a hand delete alone; and under ruling#5205's model, which step#5221
builds, an unpaid occurrence is worked out from its schedule and never stored,
so no hidden copy exists for an unarchive to bring back.

Services-boundary discipline (``CLAUDE.md`` Architecture): ORM reads in, SQL
criteria and a sentence out; no Flask symbol, no write, and today is handed in.
"""

from dataclasses import dataclass, replace
from datetime import date
from typing import NamedTuple

from sqlalchemy import Date, false, func, or_, select

from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import (
    BalanceContext,
    definition_books,
    row_books_opened_on,
)
from app.services.cash_ledger import books_start
from app.services.definition_accounts import accounts_of, accounts_on, keeps_its_accounts
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.recurrence import ResolvedRecurrence, occurrence_walk
from app.services.recurring_definition import resolved_rule_of
from app.services.time_archived import TimeArchived
from app.utils.balance_predicates import is_projected_clause
from app.utils.books_boundary import BooksDay, books_hold, row_books_day
from app.utils.leftover import EnvelopePaychecks


@dataclass(frozen=True)
class UnarchiveScope:
    """What unarchiving one recurring definition does with its hidden rows.

    Read off the definition AS IT STANDS on the reader's pass: before any
    save the caller is grading at the unarchive, the edit doors and the
    opening restatement, because that is what an unarchive would act on;
    and AFTER the edit's staged write at the conflict
    chooser (:func:`~app.services.use_the_template.restored_by_use`,
    ruling **R-BAL253**), because the rows
    "use" hands back go to the definition the save leaves.

    Attributes:
        definition: The
            :class:`~app.models.transaction_template.TransactionTemplate` or
            :class:`~app.models.transfer_template.TransferTemplate`.
        inside_the_books: Every occurrence its books drop
            (:func:`dropped_by_the_books`): the hidden rows answering one stay
            deleted, and the notice names those books.
        own_day_inside: Every hidden row whose OWN compared day the books
            of the account it sits on hold (:func:`own_day_held`, rulings
            **R-PC96**, **R-PC98** and **R-PC99**), by row id, mapped to
            that day: these stay deleted too.
        held_by: The same rows' ids mapped to the opening day of the books
            holding each -- the books the notice names for it, which after
            its definition's account move are not the definition's.
        given_up: The ids of the hidden rows that came due while the definition
            was archived, for one that still is: an unarchive removes them, so
            the scope speaks for none of them.
        among: The ids of the hidden rows the scope speaks for, or ``None``
            for every one.  The conflict chooser asks about the rows its
            owner picked alone
            (:func:`~app.services.use_the_template.restored_by_use`, ruling
            **R-BAL253**), and narrowing HERE narrows :meth:`restores`,
            :meth:`stays_deleted` and :func:`stays_deleted_notice` at once,
            so the sentence counts only those rows.
    """

    definition: TransactionTemplate | TransferTemplate
    inside_the_books: "dict[date, DroppedByBooks]"
    own_day_inside: dict
    held_by: dict
    given_up: frozenset[int] = frozenset()
    among: frozenset | None = None

    def _hidden(self) -> tuple:
        """Return the criteria for the hidden rows the scope speaks for."""
        hidden = _hidden_rows(self.definition)
        _table_order, model, _template_fk = rows_of(self.definition)
        if self.given_up:
            hidden = (*hidden, model.id.notin_(sorted(self.given_up)))
        if self.among is None:
            return hidden
        return (*hidden, model.id.in_(sorted(self.among)))

    def restores(self) -> tuple:
        """Return the SQL criteria selecting the rows the unarchive restores.

        Returns:
            The criteria, for ``query.filter(*criteria)``: the definition's
            soft-deleted still-Projected rows, less those answering an
            occurrence its books drop and less those whose own day the books
            of the account they sit on hold (:attr:`own_day_inside`).  A row
            answering NO occurrence (``occurs_on`` ``NULL``) passes the first
            test, since no walk names it with or without the books; the
            second is the one that judges it.
        """
        _table_order, model, _template_fk = rows_of(self.definition)
        criteria = list(self._hidden())
        if self.inside_the_books:
            criteria.append(or_(
                model.occurs_on.is_(None),
                model.occurs_on.notin_(list(self.inside_the_books)),
            ))
        if self.own_day_inside:
            criteria.append(model.id.notin_(list(self.own_day_inside)))
        return tuple(criteria)

    def stays_deleted(self) -> tuple:
        """Return the SQL criteria selecting the rows the unarchive leaves deleted.

        Returns:
            The criteria, for ``query.filter(*criteria)``: the definition's
            soft-deleted still-Projected rows answering an occurrence its
            books drop, or held on their own day by the books of the account
            they sit on -- the complement of :meth:`restores` among its
            hidden rows.
        """
        _table_order, model, _template_fk = rows_of(self.definition)
        held = []
        if self.inside_the_books:
            held.append(model.occurs_on.in_(list(self.inside_the_books)))
        if self.own_day_inside:
            held.append(model.id.in_(list(self.own_day_inside)))
        if not held:
            return (*self._hidden(), false())
        return (*self._hidden(), or_(*held))


def rows_of(definition) -> tuple:
    """Return ``(table_order, model, template_fk)`` for *definition*'s rows.

    Args:
        definition: A transaction or transfer template, or either class --
            the restatement asks by class which definitions own rows sitting
            on an account (``planned_rows_books``, ruling **R-PC99**).

    Returns:
        ``(0, Transaction, Transaction.template_id)`` or ``(1, Transfer,
        Transfer.transfer_template_id)`` -- the order the books refusals break
        ties in, the row model, and the column naming the row's definition.
    """
    kind = definition if isinstance(definition, type) else type(definition)
    if issubclass(kind, TransferTemplate):
        return 1, Transfer, Transfer.transfer_template_id
    return 0, Transaction, Transaction.template_id


def _hidden_rows(definition) -> tuple:
    """Return the criteria for *definition*'s soft-deleted, still-Projected rows.

    Args:
        definition: A transaction or transfer template.

    Returns:
        The criteria, for ``query.filter(*criteria)``: the rows its archive
        hid, and any its owner deleted by hand (ruling **R-PC95**).
    """
    _table_order, model, template_fk = rows_of(definition)
    return (
        template_fk == definition.id,
        is_projected_clause(model),
        model.is_deleted.is_(True),
    )


class DroppedByBooks(NamedTuple):
    """One occurrence a definition's books drop, and the books that do.

    Attributes:
        compared: The day compared with them: the WALK's
            :class:`~app.utils.books_boundary.BooksDay` for its placement, which
            judges the rows answering it.
        opened_on: The day those books open.
        accounts: The accounts that occurrence moves money in, by id (step#5218: an item
            moved from a day on has two answers).
    """

    compared: BooksDay
    opened_on: date
    accounts: tuple[int, ...]


def dropped_by_the_books(
    definition: object, resolved: ResolvedRecurrence | None, calendar: PayCalendar,
) -> dict[date, DroppedByBooks]:
    """Return the occurrences *definition*'s books drop, from ONE walk of *resolved*.

    **The one reading of what a definition's books drop**, taken by the
    unarchive here and by the refusals in ``app.services.planned_rows_books``
    (the opening and edit doors'
    :func:`~app.services.planned_rows_books.first_row_below_the_books` and
    the revert's), so a row the unarchive leaves deleted and a row a refusal
    names come from one walk.  **A definition with no books floor is not
    walked**: its walk drops nothing, so none is needed (the C18-a round-6
    review's L3 -- walking it anyway refused a revert over a rule no walk
    could read, where no answer depended on the walk).

    Args:
        definition: What moves the money, as
            :func:`~app.services.definition_accounts.accounts_of` takes it.
        resolved: Its recurrence with its books floor attached,
            or ``None`` -- a definition with no rule, or an owner with no pay
            periods -- which drops nothing.
        calendar: The owner's pay calendar.

    Returns:
        ``{occurrence: DroppedByBooks}``, compared on
        :meth:`~app.services.recurrence.ResolvedRecurrence.books_day` for its
        placement (the due day for a bill, ruling **R-PC86**; the paycheck's
        last day for an envelope, ruling **R-PC89**).

    Raises:
        RecurrenceGenerationError: See
            :func:`~app.services.recurrence.occurrence_walk`.
    """
    if resolved is None or not resolved.has_a_books_floor:
        return {}
    accounts = accounts_of(definition)
    return {
        placement.occurrence: DroppedByBooks(
            compared=resolved.books_day(placement),
            opened_on=resolved.books_floor(placement),
            accounts=accounts.on(resolved.day_off_a_card(placement)).ids,
        )
        for placement in occurrence_walk(resolved, calendar).below_the_books
    }


def own_books_day(
    row, calendar: PayCalendar, *, envelopes: EnvelopePaychecks, rewrite=None,
) -> BooksDay:
    """Return the day the books are compared with for a row judged by its own day.

    Rulings **R-PC96**, **R-PC98** and **R-PC99**: a row is judged where it
    SITS on its STORED day -- no regeneration re-dates a row no walk names,
    and the balance counts every row on its own day -- and the one picker
    (:func:`~app.utils.books_boundary.row_books_day`) chooses between its
    due day and its paycheck's last day (an envelope, ruling **R-PC89**).
    A row the save being graded REWRITES is judged on the due day and in the
    paycheck the rewrite gives it: a change of the schedule's dates moves a row
    to its place's new date and the paycheck holding it (step#5216).

    Args:
        row: The :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.
        calendar: The owner's pay calendar, which gives the paycheck's end.
        envelopes: In which paychecks its definition's rows are envelopes, read
            for the one it sits in, or the one the save moves it to.
        rewrite: See :func:`own_day_held`.

    Returns:
        The :class:`~app.utils.books_boundary.BooksDay`.
    """
    placed = row if rewrite is None else rewrite
    period = calendar.require_period(
        replace(FiledRow.for_row(row), period_id=placed.pay_period_id),
    )
    return row_books_day(
        placed.due_date, period.end_date,
        is_envelope=envelopes.on(period.start_date),
    )


class OwnDayHeld(NamedTuple):
    """A row whose own day the books of the account it sits on hold (ruling R-PC99).

    Attributes:
        compared: Its own compared day (:func:`own_books_day`).
        opened_on: The opening of the books holding it: the latest among the
            accounts it sits on
            (:func:`~app.services.balance_at.row_books_opened_on`).
    """

    compared: BooksDay
    opened_on: date


def own_day_held(
    row, calendar: PayCalendar, memo: dict, *, envelopes: EnvelopePaychecks,
    rewrite=None,
) -> OwnDayHeld | None:
    """Return *row*'s own day when the books of the account it sits on hold it.

    **Ruling R-PC99's one predicate** (developer 2026-09-23, the C18-a
    round-6 review's H1), asked by every door that bounds a planned row by
    the books: the opening restatement and both edit doors
    (``planned_rows_books.first_row_below_the_books``), the revert
    (``planned_rows_books.reject_revert_below_the_books``) and the unarchive
    (:func:`unarchive_scope`).  A still-Projected row on or before the books
    of the account the balance counts it in sits inside that account's
    opening and is counted a second time, whether or not its definition's
    walk still names it and whichever account its definition names now.

    **Asked of the row as the save being graded LEAVES it** (ruling
    **R-PC91**, the C18-a round-7 review's M1): an edit's own regeneration
    rewrites the due day and accounts of every row it brings into line, and
    the paycheck of one its schedule's new dates move, so such a row is judged
    on those (*rewrite*).
    Judged as stored instead, one save that unticked an envelope and moved
    its due day was refused over a day the save itself moves the row off,
    where the same two edits as two saves passed.

    Args:
        row: The :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.
        calendar: The owner's pay calendar.
        memo: The ``account_id -> opened_on`` memo
            :func:`~app.services.balance_at.row_books_opened_on` reads
            through; a restatement's holds the candidate day for the account
            it restates.
        envelopes: In which paychecks the row's definition's rows are envelopes,
            as the save being graded would leave it (ruling **R-PC89**).
        rewrite: The fields the save's own regeneration writes onto *row*
            (a value of
            :attr:`~app.services.recurrence_engine.RegenerationPreview.rewrites`:
            its due day, its paycheck and the accounts it moves money in), or
            ``None`` for a row the save leaves as stored.

    Returns:
        The :class:`OwnDayHeld`, or ``None`` when no account it sits on has
        an opening or the books open before its day.
    """
    opened_on = row_books_opened_on(row if rewrite is None else rewrite, memo)
    if opened_on is None:
        return None
    compared = own_books_day(row, calendar, envelopes=envelopes, rewrite=rewrite)
    if books_hold(opened_on, compared.day):
        return None
    return OwnDayHeld(compared=compared, opened_on=opened_on)


def rows_held_where_they_sit(
    definition, criteria: tuple, calendar: PayCalendar, memo: dict, *,
    rewrites: dict | None = None,
) -> dict:
    """Return *definition*'s rows matching *criteria* that :func:`own_day_held` holds.

    **The one loader of ruling R-PC99's question**, read by the unarchive
    (over the hidden rows) and by every refusal in
    ``app.services.planned_rows_books`` (over the planned ones), with the
    envelope paychecks its books composition reads
    (:func:`~app.services.balance_at.definition_books`) -- the edited
    object's own at an edit door.  The query loads only rows the books COULD
    hold (:func:`_could_be_held`), so the books-opening card, asking at every
    render, never loads a schedule's future -- and every row an edit rewrites,
    whose stored date is not the one asked about.

    Args:
        definition: The transaction or transfer template.
        criteria: Which of its rows to ask, for ``query.filter(*criteria)``.
        calendar: The owner's pay calendar.
        memo: The ``account_id -> opened_on`` memo :func:`own_day_held`
            reads through; a restatement's holds its candidate day.
        rewrites: At an edit door, ``{row id: the fields the save's own
            regeneration writes onto it}``
            (:attr:`~app.services.recurrence_engine.RegenerationPreview.rewrites`),
            each such row judged as rewritten (:func:`own_day_held`); ``None``
            elsewhere, where nothing rewrites a row.

    Returns:
        ``{row id: (its OwnDayHeld, the row)}``.
    """
    rewrites = {} if rewrites is None else rewrites
    _table_order, model, _template_fk = rows_of(definition)
    envelopes = definition_books(definition, memo).envelopes
    worth_asking = _could_be_held(model, definition.user_id, memo)
    if rewrites:
        worth_asking = or_(worth_asking, model.id.in_(sorted(rewrites)))
    held = {}
    for row in db.session.query(model).filter(*criteria, worth_asking).all():
        own = own_day_held(
            row, calendar, memo, envelopes=envelopes,
            rewrite=rewrites.get(row.id),
        )
        if own is not None:
            held[row.id] = (own, row)
    return held


def _could_be_held(model, user_id: int, memo: dict):
    """Return a SQL criterion no row :func:`own_day_held` holds can fail.

    A row's own day is its due day or its paycheck's LAST day, which falls on
    or after the paycheck's start; and no books a row of the owner's can sit
    on start after the latest day any of the owner's accounts' books start
    and any day *memo* holds (a restatement's candidate).  So a row due after
    that day in a paycheck starting after it is never held -- a bound the
    query filters by, never a books floor.  **It reads the STORED columns, so
    it speaks for no row an edit's regeneration rewrites**: a row left over from
    an ended paycheck is kept on a day its walk may not name
    (**ruling#4960**), and its stored date can fall after books that hold its new
    one.  :func:`rows_held_where_they_sit` loads those beside it.

    **Each account's start is the database's own statement of it**,
    ``budget.account_books_opened_on`` (task#3960): a configured
    loan's origination, every other account's governing opening record --
    what :func:`~app.services.cash_ledger.books_start` answers in Python,
    which :func:`own_day_held` reads, over the same two halves of "a
    configured loan".  A criterion asks the SQL tier's statement as
    ``cash_ledger.earliest_matched_line_day`` asks the constraint's row set,
    rather than spelling the day again.  Until task#4087 this took
    ``MAX(account_openings.opened_on)``, which a loan originating after
    every opening record outran: a still-Projected row on such a loan, due
    on or before its origination, was never loaded, so the unarchive
    restored it inside the loan's books.

    Args:
        model: ``Transaction`` or ``Transfer``.
        user_id: The owner.
        memo: The books memo, whose days count toward the bound.

    Returns:
        The criterion, for ``query.filter``.
    """
    latest = (
        select(func.max(
            func.budget.account_books_opened_on(Account.id, type_=Date),
        ))
        .where(Account.user_id == user_id)
        .scalar_subquery()
    )
    days = [day for day in memo.values() if day is not None]
    bound = func.greatest(latest, max(days)) if days else latest
    return or_(
        model.due_date <= bound,
        model.pay_period_id.in_(
            select(PayPeriod.id).where(
                PayPeriod.user_id == user_id, PayPeriod.start_date <= bound,
            )
        ),
    )


def unarchive_scope(
    definition, resolved: ResolvedRecurrence | None, calendar: PayCalendar, today: date,
) -> UnarchiveScope:
    """Return what unarchiving *definition* would restore and leave deleted.

    A recurring definition's floor is the one its resolution carries -- the
    composition its walk took.  Every hidden row, a rule-less definition's too, is
    judged on its own day as well, against the books of the account it sits on
    (:func:`own_day_held`, rulings **R-PC96** and **R-PC99**), the governing
    ones: an unarchive restores rows where they are by the time it asks.

    Args:
        definition: The transaction or transfer template.
        resolved: Its recurrence as it stands, books attached -- the pass's
            (:func:`~app.services.recurring_definition.resolved_rule_of`) at
            an unarchive or an edit, the opening door's composition over the
            governing books at a restatement -- or ``None`` when it has no
            rule or the owner no pay periods (who then has no rows).
        calendar: The owner's pay calendar.
        today: The owner's day, the one an unarchive would be made on.

    Returns:
        The :class:`UnarchiveScope`.

    Raises:
        RecurrenceGenerationError: See :func:`dropped_by_the_books`.
    """
    own_day_inside, held_by = _own_day_inside(definition, calendar)
    archived = TimeArchived.of(definition, resolved, calendar, today)
    _table_order, model, template_fk = rows_of(definition)
    return UnarchiveScope(
        definition=definition,
        inside_the_books=dropped_by_the_books(definition, resolved, calendar),
        own_day_inside=own_day_inside,
        held_by=held_by,
        given_up=frozenset() if archived is None else archived.given_up(
            db.session.query(model).filter(template_fk == definition.id),
        ).rows,
    )


def scope_holding_nothing_back(definition) -> UnarchiveScope:
    """Return the scope of an unarchive that would restore every hidden row.

    What an edit door counts for an ARCHIVED definition whose stored rule the
    recurrence package cannot walk
    (``planned_rows_books.restorable_before_the_edit``): with no walk there is
    no telling which rows the books hold, so every hidden row is counted --
    the careful answer at the form that repairs such a rule.

    Args:
        definition: The transaction or transfer template.

    Returns:
        An :class:`UnarchiveScope` holding nothing back.
    """
    return UnarchiveScope(
        definition=definition,
        inside_the_books={},
        own_day_inside={},
        held_by={},
    )


def _own_day_inside(definition, calendar: PayCalendar) -> tuple[dict, dict]:
    """Return the hidden rows the books of the account they sit on hold, by their own day.

    Every hidden row of *definition* -- a rule-less definition's (ruling
    **R-PC96**), a recurring one's undated rows (R-PC96) and orphans (ruling
    **R-PC98**), and its rows a walk names as well (ruling **R-PC99**) -- is
    compared on the day :func:`own_books_day` picks off the row itself with
    the governing books of the account it sits on
    (:func:`rows_held_where_they_sit`).

    Args:
        definition: The transaction or transfer template.
        calendar: The owner's pay calendar, which gives a paycheck's last day.

    Returns:
        ``({row id: compared day}, {row id: opening day of the books holding
        it})`` over each such row on or before those books.
    """
    held = rows_held_where_they_sit(
        definition, _hidden_rows(definition), calendar, {},
    )
    return (
        {row_id: own.compared for row_id, (own, _row) in held.items()},
        {row_id: own.opened_on for row_id, (own, _row) in held.items()},
    )


def hidden_rows_that_follow(definition) -> "list[Transaction] | list[Transfer]":
    """Return the hidden rows an unarchive puts on *definition*'s accounts first.

    A save of a definition moves every unpaid row to the account it gives that row's day
    (step#5218, **ruling#5375**), and cannot see a hidden one.  So the unarchive does it,
    before it asks :func:`unarchive_scope_on` whose books hold each.

    Args:
        definition: The owner-checked transaction or transfer template.

    Returns:
        Its soft-deleted, still-Projected rows, less those that stay where they are
        (:func:`~app.services.definition_accounts.keeps_its_accounts`).
    """
    _table_order, model, _template_fk = rows_of(definition)
    return [
        row for row in db.session.query(model).filter(*_hidden_rows(definition))
        if not keeps_its_accounts(row)
    ]


def unarchive_scope_on(definition, ctx: BalanceContext, today: date) -> UnarchiveScope:
    """Return :func:`unarchive_scope` for *definition* as it stands on a read pass.

    The unarchive routes', the edit doors' and the conflict chooser's
    reading: the pass's memoised resolution of the stored rule, books attached
    (:func:`~app.services.recurring_definition.resolved_rule_of`), walked on
    the pass's calendar.

    Args:
        definition: The owner-checked transaction or transfer template.
        ctx: A PRE-WRITE read pass for its owner at the edit doors; at the
            unarchive, one built once its hidden rows are on the accounts they come
            back on; at the conflict chooser, a pass of the edit's own,
            built after its staged write
            (:func:`~app.services.use_the_template.restored_by_use`).
        today: See :func:`unarchive_scope`.

    Returns:
        The :class:`UnarchiveScope`.

    Raises:
        RecurrenceResolutionError: The stored rule cannot be resolved
            (:func:`~app.services.recurring_definition.resolved_rule_of`).
        RecurrenceGenerationError: See :func:`dropped_by_the_books`.
    """
    return unarchive_scope(
        definition, resolved_rule_of(definition, ctx), ctx.calendar(), today,
    )


def stays_deleted_notice(scope: UnarchiveScope) -> str | None:
    """Return the sentence naming the rows an unarchive leaves deleted, or ``None``.

    Ruling **R-PC95**'s words: ``1 item due 2026-03-01 stays deleted: it
    falls inside Checking's books, which open 2026-03-08.``  An envelope's row
    is named by its paycheck's last day, the day its books compare.  A row
    held on its own day takes that day and the books of the account it sits
    on (rulings **R-PC96** and **R-PC99**); a row only its WALK drops takes
    its occurrence's compared day and says its schedule no longer produces
    it, since it does not sit inside the books that drop it -- its definition
    moved to another account after its paycheck ended.  One sentence per
    books and per which day was compared, so every row the scope leaves deleted
    is named, none as inside books it does not sit in, and none by a paycheck's
    last day as though it were a due day: an item can be an envelope in one of
    its paychecks and a bill in the next (step#6530).

    Args:
        scope: The unarchive's :class:`UnarchiveScope`, read before its
            restore.

    Returns:
        The sentences, or ``None`` when every hidden row is restored.
    """
    _table_order, model, _template_fk = rows_of(scope.definition)
    groups: dict = {}
    for row in db.session.query(model).filter(*scope.stays_deleted()).all():
        if row.id in scope.own_day_inside:
            compared = scope.own_day_inside[row.id]
            key = (True, accounts_on(row).ids, scope.held_by[row.id])
        else:
            dropped = scope.inside_the_books[row.occurs_on]
            compared = dropped.compared
            key = (False, dropped.accounts, dropped.opened_on)
        groups.setdefault((*key, compared.ends_a_paycheck), []).append(
            compared.day,
        )
    if not groups:
        return None
    return " ".join(
        _stays_deleted_sentence(
            sorted(days), sits_inside, books_named(accounts, opened_on),
            opened_on, ends_a_paycheck=ends_a_paycheck,
        )
        for (sits_inside, accounts, opened_on, ends_a_paycheck), days in sorted(
            groups.items(), key=lambda group: min(group[1]),
        )
    )


def _stays_deleted_sentence(
    days: list, sits_inside: bool, books: str, opened_on: date,
    *, ends_a_paycheck: bool,
) -> str:
    """Return one sentence of :func:`stays_deleted_notice`, over one books.

    Args:
        days: The compared days of the rows it names, ascending.
        sits_inside: Whether they sit inside *books* (held on their own day)
            rather than only answering occurrences their walk drops.
        books: The accounts, in the possessive (:func:`books_named`).
        opened_on: Those books' opening day.
        ends_a_paycheck: Whether the days are paychecks' last days.

    Returns:
        The sentence.
    """
    first, last = days[0].isoformat(), days[-1].isoformat()
    span = first if first == last else f"{first} to {last}"
    one = len(days) == 1
    if ends_a_paycheck:
        where = f"in the paycheck{'' if one else 's'} ending {span}"
    else:
        where = f"due {span}"
    count = "1 item" if one else f"{len(days)} items"
    stays = "stays" if one else "stay"
    if sits_inside:
        falls = "it falls" if one else "they fall"
        return (
            f"{count} {where} {stays} deleted: {falls} inside {books} books, "
            f"which open {opened_on.isoformat()}."
        )
    produces = "its schedule no longer produces it" if one else (
        "their schedule no longer produces them"
    )
    return (
        f"{count} {where} {stays} deleted: {produces}, since {books} books "
        f"open {opened_on.isoformat()}."
    )


def books_named(accounts: tuple[int, ...], books_opened_on: date) -> str:
    """Return those of *accounts* whose books open on *books_opened_on*, for a sentence.

    ``Checking's``, or ``Src's and Dst's`` for a transfer whose two accounts
    open the same day.  **The one statement of which account a books sentence
    names**, read by the unarchive's notice and by the books refusals
    (``planned_rows_books``, rulings **R-PC97** and **R-PC99**).  *accounts*
    are a definition's -- whose floor is the latest opening among them -- or
    those one of its rows SITS ON (:func:`own_day_held`), which after its
    definition's account move are not the definition's -- or, at an edit door,
    those the save's regeneration leaves the row on.  A
    floor carries the latest opening day, not which account set it, and
    naming that account is what makes the sentence one the owner can check.
    The openings are read here and only when a sentence is being written, so
    a door that refuses nothing reads nothing more.

    Args:
        accounts: The accounts' ids
            (:attr:`~app.services.definition_accounts.MoneyAccounts.ids`).
        books_opened_on: The day the books start (:func:`_opened_on`) of at
            least one of them.

    Returns:
        Each such account's name in the possessive, joined by ``and``.
    """
    return " and ".join(
        f"{db.session.get(Account, account_id).name}'s"
        for account_id in accounts
        if _opened_on(account_id) == books_opened_on
    )


def _opened_on(account_id: int) -> date | None:
    """Return the day *account_id*'s books start, or ``None`` when they start nowhere.

    The day the floor and :func:`own_day_held` compare
    (:func:`~app.services.cash_ledger.books_start`): a configured loan's
    origination, every other account's governing opening record.  A sentence
    names the accounts whose day this is, so it must be the same day those
    readers took, or a loan's books would be named by nobody.
    """
    start = books_start(account_id)
    return None if start is None else start.opened_on


__all__ = [
    "DroppedByBooks",
    "OwnDayHeld",
    "UnarchiveScope",
    "books_named",
    "dropped_by_the_books",
    "own_books_day",
    "hidden_rows_that_follow",
    "own_day_held",
    "rows_held_where_they_sit",
    "rows_of",
    "scope_holding_nothing_back",
    "stays_deleted_notice",
    "unarchive_scope",
    "unarchive_scope_on",
]
