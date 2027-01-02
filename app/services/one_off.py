"""
Shekel Budget App -- A purchase added by itself: the item it goes in, and its row

**One name has one item** (ruling#6571, step#6532): a door that adds money under a name takes
the item its owner has by that name, archived or not, and makes one only where there is none
(:func:`item_for`).  What the item says already stands: its category, what happens to money left
over, and whether a companion sees it.  **One Shekel runs itself is refused**
(:func:`refusal_of_one_it_runs`).

**The ONE producer of a one-off** (plan step ``balance:X-bi-7b``, ruling
**R-BAL20**: every plan item has exactly one definition).  A one-off budget
line used to be a bare ``budget.transactions`` row carrying its own name,
category, flags and figure, with ``template_id IS NULL`` as how the code told
it from a generated row.  It is a DEFINITION now -- a
``budget.transaction_templates`` row with no recurrence rule -- holding the
name, category and flags, plus the row(s) it PLACES: one for a grid
one-off, one per paycheck for a bank-born envelope once ``X-f6c`` names the
definition from a merchant rule (**R-BAL24**).  The row holds what is the
row's: its paycheck, its status, its due date and its amount.

**Who places one.**  The row a bank line's money requires
(``statement_match._uncategorized.mint_uncategorized``) is :func:`place_one_off`'s, item and
row together.  Three find their item first and then ask :func:`place_row_of`: the grid's Add
(``routes/transactions/create.py``), which adds to a row there as it takes an amount
(:mod:`app.services.adding_to_a_row`); the envelope a merchant's answer makes the first time it
fires, and its row in each later paycheck (``statement_match._container``); and carry-forward,
placing the row a rule-less envelope's leftover rolls into (**R-BAL44**).

**What the producer states, and the ruling each clause is.**

* **The row keeps its own amount** (step#6532, task#8007): what this purchase was
  planned to cost, said by nothing else, so an amount typed on one never changes
  another of its item.  It names no price list (``series_number`` empty), and its
  definition states no price until it is given a schedule to write rows at it
  (:func:`~app.services.line_start.begin_the_line`).  The price lived on the definition
  while a one-time item was one purchase (**R-BAL21**).
* **A one-off given no day is saved with none, and is due on the first day of the
  paycheck it is in** (step#6536; it stored that day until then, as if somebody had
  given it).  The row shows it through one function
  (:func:`~app.utils.due_days.day_a_row_shows`), balance-neutral by construction because
  ``DerivedPeriod.attribution_day`` budgets a row to its paycheck either way.  **On a
  card it is due the day it was added, once that paycheck has started**
  (**ruling#2965**), because a card's row counts from its date: the door states that day
  as the one the row came onto its card (``on_card_from``), never as one somebody gave.
  A one-time transfer follows the same rule (``one_time_transfer``).
* **The day somebody gave is stored once, as the day the row is due**
  (``stated_due_date``, task#8006).  It answers no day of a schedule, so ``occurs_on``
  is empty: only a schedule's row holds one
  (``ck_transactions_occurrence_is_a_schedules``).  Every later writer of a placed
  row's dates goes through :func:`state_dates`.
* **A period move keeps the day somebody gave** (:func:`dates_after_move`); a row with
  none follows its paycheck.  Until step#6536 a move read by position which of the two
  a row carried, and so moved a payday its owner had typed.  **On a card the date says
  whether the row was bought** (**ruling#2976**): the same function states that too.
  Every door that moves a row takes it: carry-forward's move-whole arm and the popover's
  period move, and ``transfer_service._placed`` for a transfer.
* **A bill's row holds as many purchases as were made** (ruling#7985, step#6532): any
  number in one paycheck, and any number due on one day, each with its own amount, state
  and bank match.  **Money set aside is one open amount a paycheck**, which every door that
  adds to it adds to; the one that moves a row by hand asks
  :func:`meets_an_open_pot_in` first.
* **The row carries no flag.**  ``tracks_purchases`` and
  ``visible_to_companion`` read the definition for every template-linked
  row, so the sealed cells on the row are never written here; the cutover
  leaf deletes them.

:func:`place_row_of` is the placing half alone -- a row of an EXISTING
rule-less definition in a paycheck -- split out because a bank-born envelope
definition places a row in each paycheck it is filed into (**R-BAL24**), and
because it states the definition-derived columns through the same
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

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.dialects.postgresql import distinct_on

from app import ref_cache
from app.enums import CardItemKindEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.amount_ownership import AmountOwnership
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.services.card_item import CARD_ITEM_WORDS, item_kinds_of
from app.services.card_row_dates import RowDates
from app.services.definition_accounts import accounts_of
from app.services.item_of_a_name import ItemName, item_named
from app.services.one_time_answer import OneTimeTerms, columns_of
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence_engine import unruled_row_fields
from app.services.template_amount_service import (
    is_salary_linked_template,
    is_tax_return_template,
)
from app.utils.balance_predicates import is_projected_clause
from app.utils.due_days import day_a_row_shows


@dataclass(frozen=True)
class OneOffToPlace:
    """What a one-off's DEFINITION says, before it is found or made.

    One field for each column of ``budget.transaction_templates`` an
    owner STATES about a plan item (``archived_on`` and ``sort_order`` take
    their defaults; a one-off is born live and unordered): what the owner (or
    the bank) said this plan item IS.  What is NOT here is what its row says -- the paycheck,
    the scenario, the amount, the due date -- which :func:`place_one_off` takes as the
    same placing arguments :func:`place_row_of` does, because a one-off is a
    definition PLUS a placed row (**R-BAL20**) and the object mirrors that
    split rather than hiding it.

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
        category_id: What the money IS, or ``None`` where nothing can say so
            -- the bank door's row for money it could not categorise
            (**R-FN**), which is why ``transaction_templates.category_id``
            is nullable since migration ``9c1e4b7a2d3f``.  Every grid door
            requires one at its schema.
        leftover_answer_id: What happens to money left over in it
            (``ref.leftover_answers``, step#6530).  Stated by every door, with
            no default: an expense made at a form carries what the owner
            picked, and income its one answer.  For one that is MADE alone, as the
            next is: an item there already says its own (step#6532).
        companion_visible: Whether a companion of the owner may see its rows
            -- likewise the definition's.
    """

    user_id: int
    account_id: int
    transaction_type_id: int
    name: str
    category_id: "int | None"
    leftover_answer_id: int
    companion_visible: bool = False

    @property
    def called(self) -> ItemName:
        """Return what makes an item the one this asks for."""
        return ItemName(
            user_id=self.user_id, account_id=self.account_id,
            transaction_type_id=self.transaction_type_id,
            category_id=self.category_id, name=self.name,
        )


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

    def day_off_a_card(self, period: DerivedPeriod) -> date:
        """Return the day such a row is due in *period* with no card dating it later."""
        return period.start_date if self.stated is None else self.stated


@dataclass(frozen=True)
class RowToPlace:
    """What the door that adds a one-time row says of the row itself.

    Beside :class:`OneOffToPlace`, which is what it says of the item.

    Attributes:
        amount: What it is planned to cost, the row's own (step#6532).  ``0.00`` is
            legal: an envelope the bank's line makes budgets nothing, because nothing
            budgeted it, and one money is carried into is worth that money alone.
        terms: What the row says of its paycheck's Unplanned money (step#6129), with no
            default, so a door cannot leave it unsaid:
            :mod:`app.services.one_time_answer` says which each door's is.
        dates: The day the owner or the bank gave it, and the day it came onto its card:
            today, for a row its owner adds to a card with no date
            (:func:`~app.services.card_today.today_on_a_card`, **ruling#2965**).  Neither
            for any other: a bank line's row on a card states the day the line posted,
            since a line can be weeks old, and no card counts from an envelope's date.
    """

    amount: Decimal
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
    honestly.  The balance is identical under either date: the row's amount is its own
    and ``attribution_day`` budgets it to its paycheck.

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
    paycheck's first day.  **One given the very day it follows to keeps it as given**: the
    move changes nothing about when it is due.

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


def meets_an_open_pot_in(
    item: TransactionTemplate, pay_period_id: int, *,
    scenario_id: int, besides: "Transaction | None" = None,
) -> bool:
    """Whether a paycheck holds money set aside for *item*, still open, other than *besides*.

    **Asked where a row that would be money set aside there is added, moved or renamed by
    hand** (Decisions on step#6532).  Each amount keeps what it overspends to itself, so two of
    one item hold back too much: $600.00 and $25.00 set aside for Groceries, with $610.00 spent
    from the first, hold back $25.00 where $15.00 is left.  A closed one holds back nothing, and
    a bill is no money set aside, so neither stops it.

    Two can still be open at once, and each is right by itself: a schedule that names a
    paycheck twice, and a bill's row of several purchases turned into spending money.

    Args:
        item: The item the row ends in.
        pay_period_id: The saved paycheck it ends in.
        scenario_id: The scenario it is in.
        besides: The row itself, where it is there already.

    Returns:
        ``True`` where a live, unpaid row of the item there takes purchases.
    """
    rows = db.session.query(Transaction).filter(
        Transaction.template_id == item.id,
        Transaction.scenario_id == scenario_id,
        Transaction.pay_period_id == pay_period_id,
        Transaction.is_deleted.is_(False),
        is_projected_clause(Transaction),
    )
    return any(
        row.tracks_purchases for row in rows if besides is None or row.id != besides.id
    )


def amounts_planned_last(item_ids: Collection[int]) -> dict[int, Decimal]:
    """Return what the newest purchase of each of *item_ids* was planned to cost.

    For the two places that show one amount for a one-time item, which states no price: the
    Amount box of its edit page, which making it repeat saves as the schedule's first
    price, and the Archived list.  **One planned at $0.00 is passed over**, since a bank's
    line or money left over is all that makes one: saved from the box it would be a bill of
    nothing.  **One deleted is read only where no other is left**, as where an archive put
    the item's purchases away.

    Worked: purchases of $16.00, then $6.35, then the bank's at $0.00 answer $6.35.

    Args:
        item_ids: The ids of one owner's items.

    Returns:
        ``{item id: amount}``, without an item that has no such purchase.
    """
    rows = db.session.execute(
        db.select(Transaction.template_id, Transaction.estimated_amount)
        .ext(distinct_on(Transaction.template_id))
        .where(
            Transaction.template_id.in_(item_ids),
            Transaction.first_due_on.is_(None),
            Transaction.estimated_amount > 0,
        )
        .order_by(
            Transaction.template_id, Transaction.is_deleted, Transaction.id.desc(),
        )
    )
    return {item_id: Decimal(str(amount)) for item_id, amount in rows}


def state_dates(row: Transaction, dates: PlacedDates) -> None:
    """Write *dates* onto *row*: the day it is due, and the day it came onto its card.

    **The one ORM writer of both outside a schedule's pass**, a row's birth
    (:func:`place_row_of`) apart: a save that dates or moves one, and one that turns an
    item's rows from an envelope into bills or back.
    (Carry-forward's bulk UPDATE writes the same columns in SQL, the one spelling that
    cannot reach an ORM writer.)

    Args:
        row: The :class:`~app.models.transaction.Transaction`.
        dates: What it holds from here on.
    """
    row.stated_due_date = dates.stated
    row.on_card_from = dates.on_card_from


def state_the_days_shown(transfers: Iterable[Transfer]) -> None:
    """Give each of an item's *transfers* the day it shows, once the item starts to repeat.

    **An item with no date follows its paycheck; one that repeats is known by its dates**
    (a Decision on step#6536), so the line that begins finds a transfer by the date it
    answers.  A bill's is found by the day it is due instead, which is stored once
    (:func:`~app.services.line_start.begin_the_line`, task#8006).

    **Every transfer, whatever its state**: a paid, cancelled, hidden or hand-edited one
    answers a date of the schedule as a planned one does.  What one already states or
    answers stands.  **A live one never takes a day another live one of the item
    answers**, which the transfers' occurrence index holds one of: it states its day and
    answers none.

    Args:
        transfers: Every transfer of one definition, in the order they take their days.
    """
    transfers = list(transfers)
    answered = {
        (one.scenario_id, one.occurs_on) for one in transfers if not one.is_deleted
    }
    for one in transfers:
        one.stated_due_date = one.due_date
        if one.occurs_on is not None:
            continue
        claim = (one.scenario_id, one.stated_due_date)
        if one.is_deleted:
            one.occurs_on = one.stated_due_date
        elif claim not in answered:
            answered.add(claim)
            one.occurs_on = one.stated_due_date


def place_row_of(
    definition: TransactionTemplate,
    period: DerivedPeriod,
    says: RowToPlace,
    *,
    scenario_id: int,
) -> Transaction:
    """Place a row of *definition* in *period* that no schedule writes.

    The placing half of :func:`place_one_off`, and the whole act for a
    definition that already exists -- a bank-born envelope's row in a later
    paycheck (**R-BAL24**).  The definition-derived columns come from
    :func:`~app.services.recurrence_engine.unruled_row_fields`, the ONE
    statement the maintain twin re-declares them with; what is stated here
    is only what the row IS: whose, which definition's, which paycheck's,
    which scenario, what it is planned to cost, born
    Projected and the owner's to move without a flag
    (``is_override = False``: no pass reads the row, so none is to be kept off
    it, **R-BAL28**).

    Does NOT commit.  FLUSHES, so the caller reads a row with an id -- the
    settle verb the bank door applies next needs one.

    Args:
        definition: The
            :class:`~app.models.transaction_template.TransactionTemplate`.
            Flushed, so ``definition.id`` is set.
        period: The paycheck to place the row in, as the owner's calendar
            derived it.
        says: What the door says of the row (:class:`RowToPlace`).
        scenario_id: The scenario the row is placed in.

    Returns:
        The placed, flushed :class:`~app.models.transaction.Transaction`.
    """
    row = Transaction(
        **unruled_row_fields(
            definition,
            RowDates(
                says.dates.stated, says.dates.on_card_from, None,
                off_a_card=says.dates.day_off_a_card(period),
            ),
            AmountOwnership.own(says.amount),
        ).columns(),
        **columns_of(says.terms),
        user_id=definition.user_id,
        template_id=definition.id,
        pay_period_id=period.period_id,
        scenario_id=scenario_id,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        is_override=False,
        is_deleted=False,
    )
    db.session.add(row)
    db.session.flush()
    return row


def _what_it_runs(
    item: TransactionTemplate, card_kind: "CardItemKindEnum | None",
) -> "str | None":
    """Return what *item* holds, where Shekel makes its rows itself and says what each is worth.

    Args:
        item: The item.
        card_kind: Which of a card's own items it is, or ``None`` for no card's.

    Returns:
        What its name is the start of a sentence about, or ``None`` for one its owner adds to.
    """
    if card_kind is not None:
        words = CARD_ITEM_WORDS[card_kind]
        return f"holds the {words.money} your card has {words.done}"
    if is_tax_return_template(item):
        return "is worked out from your taxes"
    if is_salary_linked_template(item):
        return "is your paycheck"
    if item.takes_one_time_expenses:
        return "is the money set aside for one-time expenses"
    return None


def those_it_runs(items: Collection[TransactionTemplate]) -> frozenset[int]:
    """Return the ids of those of *items* Shekel runs itself, to which nothing is added by hand.

    A card's own Cash back, Interest and Fees, a tax return's, a paycheck's, and the money set
    aside for one-time expenses.  One read for all of them.

    Args:
        items: Any items of one owner's.
    """
    card_kinds = item_kinds_of({item.id for item in items})
    return frozenset(
        item.id for item in items
        if _what_it_runs(item, card_kinds.get(item.id)) is not None
    )


def refusal_of_one_it_runs(item: TransactionTemplate) -> "str | None":
    """Return why nothing can be added to *item* by its owner, or ``None`` where it can.

    Args:
        item: The item a name typed, or a bank's line, has found.

    Returns:
        The sentence, where it is one of :func:`those_it_runs`.
    """
    what = _what_it_runs(item, item_kinds_of({item.id}).get(item.id))
    if what is None:
        return None
    return (
        f"{item.name} {what}, so nothing else can go in that row. Use another name, or "
        "rename that row first."
    )


def refusal_to_add_to(
    item: TransactionTemplate, *, account_id: int, day: date,
) -> "str | None":
    """Return why no purchase can go in *item*, which a name has found, or ``None``.

    Args:
        item: The item of that name.
        account_id: The account the purchase is on.
        day: The day it is due with no card dating it later: a purchase is on the account its
            item was on then, which can be another than the one it is on now.

    Returns:
        The sentence, where the item is one Shekel runs itself, or was on another account that
        day: the money would leave an account nobody named.
    """
    runs_itself = refusal_of_one_it_runs(item)
    if runs_itself is not None:
        return runs_itself
    its_account_id = accounts_of(item).on(day).account_id
    if its_account_id == account_id:
        return None
    return (
        f"In that paycheck {item.name} is on "
        f"{db.session.get(Account, its_account_id).name}, so nothing can be added to it on "
        f"{db.session.get(Account, account_id).name}. Use another name."
    )


def item_for(spec: OneOffToPlace, day: date) -> TransactionTemplate:
    """Return the item *spec* asks for, making it where its owner has none of that name.

    The one way a door that adds money under a name gets its item (step#6532), so no name has
    two.  Does NOT commit.  FLUSHES one it makes, since the row's key needs its id.

    Args:
        spec: What the item is, and what one that is made says (:class:`OneOffToPlace`).
        day: The day the row is due with no card dating it later.

    Returns:
        The item.  One there already keeps what it says, archived or not.

    Raises:
        ValidationError: Where the item takes no purchase then (:func:`refusal_to_add_to`).
    """
    item = item_named(spec.called)
    if item is not None:
        refusal = refusal_to_add_to(item, account_id=spec.account_id, day=day)
        if refusal is not None:
            raise ValidationError(refusal)
        return item
    return make_item(spec)


def make_item(spec: OneOffToPlace) -> TransactionTemplate:
    """Return a new item, as *spec* says, where its owner has none of that name.

    Does NOT commit.  FLUSHES, since its first row's key needs its id.

    Args:
        spec: What it is.  The caller has looked for one of that name
            (:func:`~app.services.item_of_a_name.item_named`) and found none.
    """
    item = TransactionTemplate(
        user_id=spec.user_id,
        newest_account_id=spec.account_id,
        category_id=spec.category_id,
        transaction_type_id=spec.transaction_type_id,
        name=spec.name,
        leftover_answer_id=spec.leftover_answer_id,
        companion_visible=spec.companion_visible,
    )
    db.session.add(item)
    db.session.flush()
    return item


def place_one_off(
    spec: OneOffToPlace,
    period: DerivedPeriod,
    says: RowToPlace,
    *,
    scenario_id: int,
) -> Transaction:
    """Place a purchase added by itself in *period*, in the item *spec* asks for.

    Two acts, in this order: its item is found or made (:func:`item_for`), and the row is
    placed by :func:`place_row_of`, with the same placing arguments this function takes.  The
    definition states no price: the amount is the row's (step#6532).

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
        scenario_id: The scenario the ROW is placed in.  The definition carries none
            (**R-BAL26**).

    Returns:
        The placed, flushed :class:`~app.models.transaction.Transaction`;
        its ``template`` is the item.

    Raises:
        ValidationError: Where that item takes nothing of its owner's there.
    """
    return place_row_of(
        item_for(spec, says.dates.day_off_a_card(period)), period, says,
        scenario_id=scenario_id,
    )


__all__ = [
    "OneOffToPlace",
    "PlacedDates",
    "RowToMove",
    "RowToPlace",
    "amounts_planned_last",
    "dates_after_move",
    "day_kept_by_a_move",
    "item_for",
    "make_item",
    "meets_an_open_pot_in",
    "place_one_off",
    "place_row_of",
    "refusal_of_one_it_runs",
    "refusal_to_add_to",
    "state_dates",
    "state_the_days_shown",
    "those_it_runs",
]
