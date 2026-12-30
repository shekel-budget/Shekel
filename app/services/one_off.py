"""
Shekel Budget App -- A ONE-OFF is a rule-less definition plus its placed rows

**The ONE producer of a one-off** (plan step ``balance:X-bi-7b``, ruling
**R-BAL20**: every plan item has exactly one definition).  A one-off budget
line used to be a bare ``budget.transactions`` row carrying its own name,
category, flags and figure, with ``template_id IS NULL`` as how the code told
it from a generated row.  It is a DEFINITION now -- a
``budget.transaction_templates`` row with no recurrence rule -- holding the
name, category, flags and price, plus the row(s) it PLACES: one for a grid
one-off, one per paycheck for a bank-born envelope once ``X-f6c`` names the
definition from a merchant rule (**R-BAL24**).  The row holds what is the
row's: its paycheck, its status, its due date.

Four writers made a link-less plan item, and all four call
:func:`place_one_off` since the family's third leaf: the grid's two create
doors (``routes/transactions/create.py``), the row a bank line's money
requires (``statement_match._uncategorized.mint_uncategorized``) and the
envelope a NEW-ENVELOPE merchant answer mints the first time it fires
(``statement_match._container._create_envelope``, ``X-f6c``'s shape).  They
differ only in what they put in :class:`OneOffToPlace`.  :func:`place_row_of`
has three callers of its own: that producer, the bank door placing a row of
an existing definition where a paycheck holds none, and carry-forward
placing the row a rule-less envelope's leftover rolls into (**R-BAL44**).

**What the producer states, and the ruling each clause is.**

* **The price lives on the definition, and a one-off's series holds ONE
  version, its first price, which has no date** (**R-BAL21**, whose clause
  dating it on the row's due date step#5313's Decision replaced).  The row
  states no figure: it is priced through amount rule 3
  (``cash_ledger._amount_source``) by its definition's series as of its own
  due date, exactly as ``X-au-f`` ruled for the one-time transfer.  With one
  version the series is flat on every date, so the row's date can move
  freely and prices nothing differently.  **Dated on the due date, it beat a
  price stated later**: a $162.25 row due 01-18, made to repeat at $200.00 on
  12-22, stayed at $162.25, because the first price stood on 01-18 as if the
  owner had stated a change from that day.
* **A one-off given no day is saved with none, and is due on the first day of the
  paycheck it is in** (step#6536; it stored that day until then, as if somebody had
  given it).  The row shows it through one function
  (:func:`~app.utils.due_days.day_a_row_shows`), balance-neutral by construction because
  ``DerivedPeriod.attribution_day`` budgets a row to its paycheck either way.  **On a
  card it is due the day it was added, once that paycheck has started**
  (**ruling#2965**), because a card's row counts from its date: the door states that day
  as the one the row came onto its card (``on_card_from``), never as one somebody gave.
  A one-time transfer follows the same rule (``one_time_transfer``).
* **The day somebody gave is also the occurrence the row answers** (``occurs_on``,
  **R-BAL25**), and a row with none answers none: it is known by its item and its
  paycheck.  Every later writer of a placed row's dates goes through
  :func:`state_dates`, so the two columns cannot part.
* **A period move keeps the day somebody gave** (:func:`dates_after_move`); a row with
  none follows its paycheck.  Until step#6536 a move read by position which of the two
  a row carried, and so moved a payday its owner had typed.  **On a card the date says
  whether the row was bought** (**ruling#2976**): the same function states that too.
  Every door that moves a row takes it: carry-forward's move-whole arm and the popover's
  period move, and ``transfer_service._placed`` for a transfer.
* **A typed figure on a one-off's ONLY row is RESTATED on the definition,
  in place** (**R-BAL29**, leaf 7b-2): the version the row's due date reads
  takes the figure, the series stays one version, and the row stays priced
  by it (:func:`restate_price`).  A row the interim between the family's
  first two leaves detached (OWN with ``is_override``) is re-attached by the
  same act (**R-BAL37**).  **A typed figure on a row whose definition holds
  ANOTHER row is that row's OWN** (**R-BAL43**, leaf 7b-3): one occurrence
  among many, exactly as a recurring definition's row re-priced at the
  card, and the definition's standing price is edited on its own form.  The
  fork is the PATCH door's (``routes/transactions/_field_updates``), because
  its two arms sit on either side of the definition's propagation.
* **Two rows of one definition never answer one day, and never share a
  paycheck** (**R-BAL24**, **R-BAL25**; :func:`another_row_answers`,
  :func:`holds_a_row_in`): every writer that dates or places a row asks
  before writing, so the occurrence index is a backstop and not a door.
* **The row carries no flag.**  ``tracks_purchases`` and
  ``visible_to_companion`` read the definition for every template-linked
  row, so the sealed cells on the row are never written here; the cutover
  leaf deletes them.

:func:`place_row_of` is the placing half alone -- a row of an EXISTING
rule-less definition in a paycheck -- split out because a bank-born envelope
definition places one row per paycheck it is filed into (**R-BAL24**), and
because it states the five definition-derived columns through the same
:func:`~app.services.recurrence_engine.unruled_row_fields` the maintain twin
re-declares them with, so a row as born and a row as re-declared cannot
differ.

**The definition carries no scenario.**  Definitions never have; a one-off
created in a non-baseline scenario mints one that carries none and places its
row in the submitted scenario, noted rather than forked while one scenario
exists and the selector is a stub (**R-BAL26**).

Boundary discipline (``CLAUDE.md`` Architecture): plain data in, ORM rows
out, no Flask import, no clock read.  It MUTATES and FLUSHES -- the row's
foreign keys need the definition's id -- and does NOT commit; the caller
owns the unit of work.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, or_

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.services import template_amount_service
from app.services.amount_ownership import declare_derived
from app.services.card_row_dates import RowDates
from app.services.one_time_answer import OneTimeTerms, columns_of
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence_engine import unruled_row_fields
from app.utils.due_days import day_a_row_shows


@dataclass(frozen=True)
class OneOffToPlace:  # pylint: disable=too-many-instance-attributes
    """What a one-off's DEFINITION says, before it exists.

    Pylint: ``too-many-instance-attributes`` (8/7) -- the eight ARE one
    fact, and there is one per column of ``budget.transaction_templates`` an
    owner STATES about a plan item (``archived_on`` and ``sort_order`` take
    their defaults; a one-off is born live and unordered): what the owner (or
    the bank) said this plan item IS.  What is NOT here is where its row goes -- the paycheck,
    the scenario, the due date -- which :func:`place_one_off` takes as the
    same placing arguments :func:`place_row_of` does, because a one-off is a
    definition PLUS a placed row (**R-BAL20**) and the object mirrors that
    split rather than hiding it.  Decomposing the eight further would split
    one table's row across two values.

    **A parameter object because the producer is PUBLIC and reached from
    three modules** (this project's remedy for a public function over the
    argument bound): a signature that cannot be read at a call site is read
    wrong at each of them.

    Attributes:
        user_id: The OWNER, which is a column on both rows (plan step
            ``pay_calendar:C13-a``).  The caller has proved the account, the
            category, the scenario and the paycheck are all this user's; the
            two composite keys refuse the row otherwise.
        account_id: The account the money moves through.
        transaction_type_id: Expense or income.
        name: What the plan item is called.  ``budget.transaction_templates
            .name`` is ``String(200)`` and NOT NULL, as the row's is; the
            bank door cuts its merchant string to fit before building this.
        amount: What it is planned to cost, which becomes the definition's
            first price, its ONE version (**R-BAL21**).  ``0.00``
            is legal -- a bank-born envelope budgets nothing, because
            nothing budgeted it.
        category_id: What the money IS, or ``None`` where nothing can say so
            -- the bank door's row for money it could not categorise
            (**R-FN**), which is why ``transaction_templates.category_id``
            is nullable since migration ``9c1e4b7a2d3f``.  Every grid door
            requires one at its schema.
        leftover_answer_id: What happens to money left over in it
            (``ref.leftover_answers``, step#6530).  Stated by every door, with
            no default: an expense made at a form carries what the owner
            picked, and income its one answer.
        companion_visible: Whether a companion of the owner may see its rows
            -- likewise the definition's.
    """

    user_id: int
    account_id: int
    transaction_type_id: int
    name: str
    amount: Decimal
    category_id: "int | None"
    leftover_answer_id: int
    companion_visible: bool = False


@dataclass(frozen=True)
class PlacedDates:
    """The dates a one-time row holds: what a save states about when it is due.

    Attributes:
        stated: The day somebody gave it, or ``None``.
        on_card_from: The day it came onto its card, or ``None`` for one no card has
            counted from its date.
    """

    stated: "date | None"
    on_card_from: "date | None"

    def shown_in(self, payday: date) -> date:
        """Return the day a row holding these is due, in the paycheck beginning *payday*."""
        return day_a_row_shows(self.stated, payday, self.on_card_from)


@dataclass(frozen=True)
class RowToPlace:
    """What the door that adds a one-time row says of the row itself.

    Beside :class:`OneOffToPlace`, which is what it says of the item.

    Attributes:
        terms: What the row says of its paycheck's Unplanned money (step#6129), with no
            default, so a door cannot leave it unsaid:
            :mod:`app.services.one_time_answer` says which each door's is.
        dates: The day the owner or the bank gave it, and the day it came onto its card:
            today, for a row its owner adds to a card with no date
            (:func:`~app.services.card_today.today_on_a_card`, **ruling#2965**).  Neither
            for any other: a bank line's row on a card states the day the line posted,
            since a line can be weeks old, and no card counts from an envelope's date.
    """

    terms: OneTimeTerms
    dates: PlacedDates = PlacedDates(None, None)


@dataclass(frozen=True)
class RowToMove:
    """A row to be dated again, as :func:`day_kept_by_a_move` reads it.

    One leaving its paycheck, or one that stays in it and whose day is taken back
    (:func:`takes_the_day_back`).

    **A parameter object because the producer is PUBLIC and reached from four
    modules**, as :class:`OneOffToPlace` is: a signature that cannot be read at a call
    site is read wrong at each of them.

    Attributes:
        typed: The day typed in the same save, or ``None``.  A form posts back
            the date it was drawn with on every save, which is not one typed: the door
            drops it.
        given: The day somebody gave the row, or ``None``: what it held before this
            save, unless the save takes it back (:func:`takes_the_day_back`).
        shown: The day it is due before this save, given or not.
        on_card_from: The day it came onto its card, or ``None``.
        card_today: The owner's day for a row a card counts from its date
            (:func:`~app.services.card_today.today_on_a_card`), resolved by the door
            because this module reads no clock; ``None`` for any other row.  An envelope
            on a card is one of those: no card counts from an envelope's date
            (``balance_at._cash_plan.own_day_on_a_card``).
        is_extra_payment: Whether the row is a transfer rather than a bill, one-time or
            standing (ruling#2991).  Read only beside *card_today*.
        was_envelope: Whether the row is an envelope before this save (step#6530).  No
            card counted it from *shown*, so that day having passed does not say it was
            bought.  Read only beside *card_today*.
    """

    typed: "date | None"
    given: "date | None"
    shown: date
    on_card_from: "date | None" = None
    card_today: "date | None" = None
    is_extra_payment: bool = False
    was_envelope: bool = False


def takes_the_day_back(
    row: Transaction | Transfer, posted: Mapping[str, object],
) -> bool:
    """Whether a save takes back the day somebody gave *row*: the Due Date box emptied.

    **The row then follows its paycheck again**, by the rule a move takes
    (:func:`dates_after_move`), whether or not the save moves it (a Decision on
    step#6885).  Put back as it was before the day was given, a card's bill would lose
    money: $100 that came onto the card Jan 5, given Jan 30, $500 trued up Jan 20, taken
    back Jan 22.  Due Jan 16 again, the true-up would hold it and nobody would pay it;
    it comes onto the card Jan 22, and the card owes $600.

    Args:
        row: The row, before any write.
        posted: What the save states, by field.  One that does not name ``due_date``
            takes nothing back.

    Returns:
        ``True`` where the row holds a day given and the save states none.
    """
    return (
        row.stated_due_date is not None
        and posted.get("due_date", row.stated_due_date) is None
    )


def day_kept_by_a_move(row: RowToMove) -> "date | None":
    """Return the day *row* is still due once moved, or ``None`` where it follows its paycheck.

    **A date typed in the same save stands**, on a card and off one.

    **Off a card the day somebody gave stands**, even its old paycheck's first day, and a
    row with none follows its paycheck.  Worked: Kayla's Kindle, added with no date to the
    paycheck starting 2026-09-04, carried forward to the 09-18 paycheck and paid 09-20, is
    due 09-18 and two days late.  A typed 09-10, or a typed 09-04, stays and reads overdue
    honestly.  The balance is identical under either date: a one-off's series is flat
    (**R-BAL21**) and ``attribution_day`` budgets the row to its paycheck.

    **On a card the date decides money** (**ruling#2976**).  A bill counts from its date
    and a true-up includes the bills dated on or before it (ruling#2926), so the date says
    whether the bill was bought, whoever gave it:

    * **A bill whose date has passed keeps it**, because it was bought.  Checking
      starts at $1,000.  $100 dated Jan 16, $100 trued up Jan 20, Carry Forward Feb 1:
      it stays Jan 16, the true-up holds it, and checking is $900 on Feb 13.  Re-dated
      into its new paycheck it would count twice, $800.  **Today reads as passed**, so
      a bill added on payday moves as it would a day later.  The ruling's stated cost:
      moving a bill already bought does not delay its payment (ruling#2910).  **A row
      that was an envelope until this move was not bought by its day**, since no card
      counts from one, so it is the next clause's (step#6530).
    * **Anything else follows its paycheck**: the new paycheck's first day, or today if
      that paycheck has started.  A bill dated ahead is still a plan: $100 dated Jan 30,
      $0 trued up Jan 20, moved on Jan 22 to Jan 16's paycheck, it reads Jan 22, Jan 30
      pays $100, and checking is $900.  An extra payment is not sent until marked,
      whatever date it reads: $800 trued up Jan 20, $200 added Jan 22 to Jan 16's
      paycheck, moved to Jan 30's, $800 trued up Jan 25, it reads Jan 30, Jan 30 pays
      $600, and checking is $200.  The ruling's stated cost: this replaces a date typed
      on an extra payment earlier.

    **A repeating row on a card takes the same clauses** (**ruling#2991**), through
    ``repeating_row_move``, which says what day it takes where it follows its paycheck.

    Args:
        row: The row, its dates and what it is.

    Returns:
        The day it keeps, or ``None``.
    """
    if row.typed is not None:
        return row.typed
    if row.card_today is None:
        return row.given
    was_a_bill = not (row.is_extra_payment or row.was_envelope)
    if was_a_bill and row.shown <= row.card_today:
        return row.shown
    return None


def dates_after_move(row: RowToMove, payday: date) -> PlacedDates:
    """Return the dates of one-time *row* once moved to the paycheck beginning *payday*.

    Also those of one left where it is whose day is taken back
    (:func:`takes_the_day_back`), *payday* then its own.  A bill bought by its day keeps
    it even so, and its door refuses the save rather than keep it without a word.

    **A passed bill's day is written as one given**, though nobody gave it: it says when
    the bill was bought, and left empty it would become its new paycheck's first day and
    count twice.  **A row that follows its paycheck comes onto the card again today**, so
    that a paycheck already begun dates it today and not before the last true-up; and
    where no card counts it, the day it came onto one goes, and it is due on its new
    paycheck's first day.  **One given the very day it follows to keeps it as given**, and
    the occurrence it answers with it: the move changes nothing about when it is due.

    Args:
        row: The row, its dates and what it is.
        payday: The first day of the paycheck it moves to.

    Returns:
        Its :class:`PlacedDates`: :func:`day_kept_by_a_move`'s day, or none given.
    """
    kept = day_kept_by_a_move(row)
    if kept is None:
        followed = PlacedDates(None, row.card_today)
        if followed.shown_in(payday) != row.given:
            return followed
        kept = row.given
    return PlacedDates(kept, row.on_card_from)


def day_answered(row: Transaction) -> "date | None":
    """Return the day *row* takes from its item's other rows, or ``None``.

    The occurrence it answers; for a one-time row nobody gave a day, the day it is due
    all the same, since a repeat added to the item makes that its occurrence.  ``None``
    for a repeating item's row that answers no occurrence, whose stated day is no claim.
    :func:`another_row_answers` asks this of a table.

    Args:
        row: A row of a definition.

    Returns:
        The day.
    """
    if row.occurs_on is not None or row.stated_due_date is not None:
        return row.occurs_on
    return row.due_date


def another_row_answers(
    definition_id: int, scenario_id: int, day: date, *,
    except_row_id: "int | None" = None,
) -> bool:
    """Whether a live row of *definition_id* other than *except_row_id* already takes *day*.

    :func:`day_answered`, asked of the table: a row whose occurrence is *day*, which is
    the occurrence index's own predicate
    (``idx_transactions_template_scenario_occurrence``: unique on ``(template_id,
    scenario_id, occurs_on)`` over live rows, no status term, ``is_override`` NOT excluded
    since ``X-au-h``), and a row nobody gave a day that is due on *day*, which no index
    can see.  Since step#5216 that index holds only the rows with no place in a schedule's
    line and no ``first_due_on``, which every row of a rule-less definition is: a one-off's
    row is written with neither, only a repeat writes them, and a transaction definition
    never loses its schedule (its update schema refuses "Does not repeat", ruling
    **R-BAL23**), so none leaves one behind.  Every writer that dates or places a one-time
    row asks it before writing, so a collision is a designed refusal and never an
    ``IntegrityError`` a route renders as *Invalid reference* or a batch dies on: the
    popover's date and period moves, the bank door placing a row, carry-forward's moves
    and its leftover placement.  Found by 7b-3's adversarial reviews at four of those
    writers.

    Args:
        definition_id: The rule-less definition.
        scenario_id: The scenario the rows are in.
        day: The day a row would be due.
        except_row_id: The row being moved, which may take *day* already.

    Returns:
        ``True`` when an item would be due twice on one day.
    """
    query = db.session.query(Transaction.id).filter(
        Transaction.template_id == definition_id,
        Transaction.scenario_id == scenario_id,
        or_(
            Transaction.occurs_on == day,
            and_(
                Transaction.occurs_on.is_(None),
                Transaction.stated_due_date.is_(None),
                Transaction.due_date == day,
            ),
        ),
        Transaction.is_deleted.is_(False),
    )
    if except_row_id is not None:
        query = query.filter(Transaction.id != except_row_id)
    return query.first() is not None


def holds_a_row_in(
    definition_id: int, scenario_id: int, period_id: int, *,
    except_row_id: "int | None" = None, undated: bool = False,
) -> bool:
    """Whether a live row of *definition_id* other than *except_row_id* sits in *period_id*.

    **R-BAL24's rule, stated once**: a rule-less definition holds ONE placed
    row per paycheck, whatever that row's status -- a cancelled, credited,
    match-claimed or fixed-figure-closed row is still the paycheck's row of
    it, though none of those is OFFERABLE as a place to file.  The bank
    door's PLACE arm and the popover's period move ask this; the occurrence
    index (:func:`another_row_answers`) is the narrower fact those writers
    also have to respect, and the two are asked together where a row is
    placed.  Found by 7b-3's adversarial reviews: the PLACE arm was offered
    on "no offerable row" and met the index on a cancelled one.

    **A row left where it is asks only for an *undated* one** (step#6885).  A stopped
    repeat leaves an item several rows in one paycheck, each with its day, and that
    stands.  Two answering no day do not
    (``idx_transactions_template_scenario_undated``): on a card each is due the day it
    came onto it, so :func:`another_row_answers` does not see the pair.

    Args:
        definition_id: The rule-less definition.
        scenario_id: The scenario the rows are in.
        period_id: The paycheck.
        except_row_id: The row being moved or dated.
        undated: Whether to count only a row that index counts.

    Returns:
        ``True`` when the paycheck already holds such a row of the definition.
    """
    query = db.session.query(Transaction.id).filter(
        Transaction.template_id == definition_id,
        Transaction.scenario_id == scenario_id,
        Transaction.pay_period_id == period_id,
        Transaction.is_deleted.is_(False),
    )
    if undated:
        query = query.filter(
            Transaction.occurs_on.is_(None),
            or_(
                Transaction.is_override.is_(False),
                Transaction.stated_due_date.is_(None),
            ),
        )
    if except_row_id is not None:
        query = query.filter(Transaction.id != except_row_id)
    return query.first() is not None


def state_dates(row: Transaction, dates: PlacedDates) -> None:
    """Write *dates* onto one-time *row*, and the occurrence it answers with them.

    **The one ORM writer of a placed row's dates** (**R-BAL25**: a one-off's row answers
    the day somebody gave it, and none where nobody did, so the two columns are one
    fact).  :func:`place_row_of` states them at birth from one local; every edit that
    dates or moves the row afterwards goes through here so the pair cannot part.
    (Carry-forward's bulk UPDATE writes the same columns in SQL, the one spelling that
    cannot reach an ORM writer.)

    **A day the row already states re-keys nothing**: a cleared cadence's survivor
    answers the occurrence its cadence named, which need not be the day it is due.

    Args:
        row: A placed :class:`~app.models.transaction.Transaction`.
        dates: What it holds from here on.
    """
    if dates.stated != row.stated_due_date:
        row.stated_due_date = dates.stated
        row.occurs_on = dates.stated
    row.on_card_from = dates.on_card_from


def state_the_days_shown(rows: Iterable[Transaction | Transfer]) -> None:
    """Give each of an item's *rows* the day it shows, once the item starts to repeat.

    **An item with no date follows its paycheck; one that repeats is known by its dates**
    (a Decision on step#6536).  A row answering no occurrence claims its whole paycheck
    from the schedule and no pass brings it up to date
    (:class:`~app.services._occurrence_claims.OccurrenceClaims`), so left alone it would
    cost the item a row.  $50 paid in the paycheck starting Dec 18, no date, made to
    repeat from Dec 31: the paid row takes Dec 18, and Dec 31's $50 is planned.

    **Every row, whatever its state**: a paid, cancelled, hidden or hand-edited row
    answers a date of the schedule as a planned one does.  What a row already states or
    answers stands.  **A live row never takes a day another live row of the item
    answers**, which the transactions' occurrence index holds one of: it states its day,
    answers none, and so goes on claiming its paycheck.

    Args:
        rows: Every row of one definition, in the order they take their days.
    """
    rows = list(rows)
    answered = {
        (row.scenario_id, row.occurs_on) for row in rows if not row.is_deleted
    }
    for row in rows:
        row.stated_due_date = row.due_date
        if row.occurs_on is not None:
            continue
        claim = (row.scenario_id, row.stated_due_date)
        if row.is_deleted:
            row.occurs_on = row.stated_due_date
        elif claim not in answered:
            answered.add(claim)
            row.occurs_on = row.stated_due_date


def restate_price(row: Transaction, amount: Decimal) -> None:
    """State *amount* as the price of *row*'s definition, and make *row* read it.

    **A typed figure on a one-off's only row corrects its definition's price
    in place** (**R-BAL21**, **R-BAL29**): a grid one-off's only occurrence
    IS the definition, so the figure is a statement about the definition and
    not about one occurrence among many -- which is why a RECURRING row's
    typed figure detaches that row (OWN, ``is_override``) and this one never
    does.  ``template_amount_service.restate_in_effect`` corrects the version
    the row is priced by (``row.priced_on``, asked AFTER whatever the same edit did to the
    date), so the series stays one version.  **For a placed row that is its
    definition's ONLY row** (**R-BAL43**): the PATCH door asks
    :func:`~app.services.definition_delete.is_last_row_of_its_definition`
    and sends a row of a MANY-row definition the other way, OWN with the
    flag, one occurrence among many; called on such a row this would
    re-price every row of the definition (finding **BAL-499**).

    **Then the row is declared TEMPLATE-priced and unflagged, whatever it
    was** (**R-BAL37**, developer 2026-09-15).  Between the family's first
    leaf and this one a typed figure landed OWN on the row with
    ``is_override`` beside it (R-BAL28's stated interim), leaving the
    definition at the old price -- rule 14's two homes.  Restating the
    definition alone would leave such a row on its own stale figure and the
    typed one invisible; keeping it detached would leave the Recurring page
    stating a price the grid does not use.  Declaring the ruled shape here
    -- priced by the definition, carrying no flag, which is what
    :func:`place_row_of` writes at birth -- is idempotent on a row never
    detached and heals a detached one on its next TYPED FIGURE (a rename, a
    flag or a date edit alone leaves it detached).  A residue row nobody
    re-priced by the cutover was re-attached by its migration
    (``X-bi-7d-2``, ruling **R-BAL37**; 0 on the 2026-09-18 restore).

    Args:
        row: A placed :class:`~app.models.transaction.Transaction`, its
            ``template`` loaded or loadable.
        amount: The figure the owner typed.
    """
    template_amount_service.restate_in_effect(
        row.template, amount, on=row.priced_on, series_number=row.series_number,
    )
    declare_derived(row, AmountSourceEnum.TEMPLATE)
    row.is_override = False


def place_row_of(
    definition: TransactionTemplate,
    period: DerivedPeriod,
    says: RowToPlace,
    *,
    scenario_id: int,
) -> Transaction:
    """Place a row of the rule-less *definition* in *period*.

    The placing half of :func:`place_one_off`, and the whole act for a
    definition that already exists -- a bank-born envelope's row in a later
    paycheck (**R-BAL24**).  The five definition-derived columns come from
    :func:`~app.services.recurrence_engine.unruled_row_fields`, the ONE
    statement the maintain twin re-declares them with; what is stated here
    is only what the row IS: whose, which definition's, which paycheck's,
    which occurrence (the day given, or none, **R-BAL25**), which scenario, born
    Projected and the owner's to move without a flag
    (``is_override = False``: a rule-less definition runs no pass to keep off
    the row, **R-BAL28**).

    Does NOT commit.  FLUSHES, so the caller reads a row with an id -- the
    settle verb the bank door applies next needs one.

    Args:
        definition: The rule-less
            :class:`~app.models.transaction_template.TransactionTemplate`.
            Flushed, so ``definition.id`` is set.
        period: The paycheck to place the row in, as the owner's calendar
            derived it.
        says: What the door says of the row (:class:`RowToPlace`).
        scenario_id: The scenario the row is placed in.

    Returns:
        The placed, flushed :class:`~app.models.transaction.Transaction`.
    """
    given = says.dates.stated
    row = Transaction(
        **unruled_row_fields(
            definition,
            RowDates(
                given, says.dates.on_card_from, None,
                off_a_card=period.start_date if given is None else given,
            ),
        ).columns(),
        **columns_of(says.terms),
        user_id=definition.user_id,
        template_id=definition.id,
        pay_period_id=period.period_id,
        occurs_on=given,
        series_number=template_amount_service.current_series(definition),
        scenario_id=scenario_id,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        is_override=False,
        is_deleted=False,
    )
    db.session.add(row)
    db.session.flush()
    return row


def place_one_off(
    spec: OneOffToPlace,
    period: DerivedPeriod,
    says: RowToPlace,
    *,
    scenario_id: int,
) -> Transaction:
    """Mint a one-off's definition and place its row in *period*.

    Three acts, in this order: the definition is written and flushed (the
    row's key and the series' key both need its id); its first price is
    stated, undated (``template_amount_service.open_series``, **R-BAL21**) --
    the definition's only price, since plan step X-bp dropped the
    ``default_amount`` copy the constructor had to carry while the column
    was NOT NULL; and the row is placed by :func:`place_row_of`,
    with the same placing arguments this function takes.

    Does NOT commit -- the route or the bank door owns the unit of work, so
    a refusal downstream (an ``IntegrityError`` on a foreign key, a settle
    day that has not happened) takes the definition back with the row.

    Args:
        spec: What the one-off's definition says (:class:`OneOffToPlace`).
        period: The paycheck to place its row in, as the owner's calendar
            derived it -- the :class:`~app.services.pay_calendar.DerivedPeriod`
            the caller already resolved, so the paycheck's start is read off
            one derivation rather than re-resolved from an id.
        says: What the door says of the row, as :func:`place_row_of` takes it.
        scenario_id: The scenario the ROW is placed in -- the submitted one
            at the grid, the baseline for a bank-born row.  The definition
            carries none (**R-BAL26**).

    Returns:
        The placed, flushed :class:`~app.models.transaction.Transaction`;
        its ``template`` is the minted definition.
    """
    definition = TransactionTemplate(
        user_id=spec.user_id,
        newest_account_id=spec.account_id,
        category_id=spec.category_id,
        transaction_type_id=spec.transaction_type_id,
        name=spec.name,
        leftover_answer_id=spec.leftover_answer_id,
        companion_visible=spec.companion_visible,
    )
    db.session.add(definition)
    db.session.flush()
    template_amount_service.open_series(definition, spec.amount)
    return place_row_of(definition, period, says, scenario_id=scenario_id)


__all__ = [
    "OneOffToPlace",
    "PlacedDates",
    "RowToMove",
    "RowToPlace",
    "another_row_answers",
    "dates_after_move",
    "day_answered",
    "day_kept_by_a_move",
    "holds_a_row_in",
    "place_one_off",
    "place_row_of",
    "restate_price",
    "state_dates",
    "state_the_days_shown",
]
