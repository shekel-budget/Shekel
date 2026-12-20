"""Shekel Budget App -- what ONE calendar DAY is worth, and how it is read.

The analytics calendar draws a cell per day: at most three named flow lines, a
"+N more" residual for the rest, and an (income, expense) fold the month and
year headline totals are summed FROM.  This module holds those three rules and
the two value records they produce.

**Its own module because the ceiling said so, and the ceiling was right**
(plan step ``bank_import:X-gj-2b-3``).  ``calendar_service`` sat at 995 of
pylint's 1,000, and ruling **bank_import:R-II** -- a merchant refund files as a
NEGATIVE purchase -- needed the sign rules here rewritten and their reasoning
written down.  A cap is a forcing function rather than a ceiling to raise
(the planning conventions' rule 4), which is the argument
:mod:`.calendar_infrequency` makes in as many words for the split that took the
recurrence question out of the same file.

**The subject is the SIGN, which is what makes these three one module.**  A
day's fold, its hidden residual and its display order read an entry's signed
figures, and read them differently -- two as a FIGURE and one as a RANKING.
Keeping them apart is how two of them came to disagree:
:func:`fold_income_expense` and :func:`day_overflow` each took ``abs()`` on a
figure that can now be negative, so a day cell and the "+N more" line it hides
rows behind reported a refund as spending, in opposite halves of one cell.

**The amount is SIGNED and the convention is the column's**: positive means
money OUT on the expense leg, and money IN on the income leg.  A refund is a
negative EXPENSE, never an income; an expense that came back is not revenue,
which is ruling **bank_import:R-II**'s own ground and the rule
:mod:`~app.services.balance_at._cash_periods` states one surface over.

**The two figures count what MOVED on the BALANCE account** (developer rulings
plan#3526 and plan#4938).  A day draws every item of the owner's cash-flow
set, each at its whole figure (:attr:`DayEntry.amount`), and adds what that
item moves on the balance account (:attr:`DayEntry.on_balance`): nothing for a
purchase on the card seen from checking, where the card's payment out of
checking is what counts for it, and $335.00 for a $500.00 grocery envelope with
$165.00 bought on the card.  From plan task plan#3529 until plan task plan#4808
the folds asked which account the ROW was on and added the whole figure of each
row on checking, so that envelope counted $500.00 and its $165.00 again inside
the card's payment.

No clock, no Flask, no query of its own: every figure arrives as an argument,
and the status row an item is drawn as is read by primary key
(:func:`~app.services.grid_view_service.drawn_status`).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.enums import StatusEnum
from app.models.account import Account
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import EstimatedFlow
from app.services.calendar_infrequency import estimate_is_infrequent, is_infrequent
from app.services.grid_view_service import drawn_status, other_accounts
from app.services.pay_calendar import PayCadence
from app.services.transfer_legs import PlanItem, cell_key, leg_label

# Day cells show at most this many named flow lines; any beyond collapse to
# a single "+N more" line whose residual net is computed in the service
# (templates never do money math).  The locked calendar anatomy fixes this
# at three (income first, then expenses by descending magnitude).
MAX_VISIBLE_DAY_FLOWS = 3


class EstimateKey(NamedTuple):
    """An estimated occurrence's identity on a calendar day, where no row's id exists.

    Attributes:
        table: The definition's table, ``transaction_templates`` or
            ``transfer_templates``: a template id is unique only within one.
        template_id: The definition's id.
        occurrence: The date its rule names.
        account_id: The account whose side of it the day shows.
    """

    table: str
    template_id: int
    occurrence: date
    account_id: int


class ItemFigures(NamedTuple):
    """One saved item's two figures, resolved once per build.

    Attributes:
        whole: What the item comes to in all, whichever accounts its money is
            on (:func:`~app.services.cash_ledger.whole_amounts_by_key`): the
            figure its line shows.
        on_balance: What it moves on the balance account
            (:func:`~app.services.balance_at.cash_moved_by_item`): the figure
            its day adds.
    """

    whole: Decimal
    on_balance: Decimal


@dataclass(frozen=True)
class DayEntry:  # pylint: disable=too-many-instance-attributes
    """A single plan item's representation on a calendar day.

    Pylint: ``too-many-instance-attributes`` (13/7) -- suppressed
    because this is a cohesive value record -- one item's row on a
    calendar day -- consumed verbatim by the calendar surface: the day
    cell renders name/amount and the income/paid/infrequent flags, the
    day-detail table renders name/category/amount and the status as
    individual cells, both draw ``other_accounts``' chips, and the folds
    read on_balance/is_income for the day totals.  The two
    category fields are read as independent columns, never as a unit.
    Every field is an irreducible column of the row; splitting it would
    fragment one domain concept and break every consumer for no design
    gain.  (It named a CSV month export among those consumers until plan
    task plan#3529; plan step P-AN4 removed that export.)

    Attributes:
        item_key: The item's identity, :func:`~app.services.transfer_legs
            .cell_key` -- a row's id, or a transfer leg's ``(transfer id,
            account id)`` since leaf ``balance:X-bi-6-1b``, where the
            calendar draws a transfer as a leg of its parent rather than as
            the shadow row whose id this carried (as ``transaction_id``).
            An estimated occurrence past the last saved paycheck has no row,
            and is an :class:`EstimateKey` (task plan#3945).
        amount: What the item comes to in all, SIGNED: its line's figure.  **It
            can be negative for an expense** since ruling
            **bank_import:R-II**: a settled envelope is worth the sum of its
            entries, and a merchant refund is a negative one.  Every reader
            here states which way it takes that sign.
        on_balance: What the item moves on the balance account, on the same
            sign: what its day's, month's and year's figures add (ruling
            plan#4938).  ``0.00`` for a bill put on the card, seen from
            checking.
        status_name: The name of the status the item is DRAWN as, for display:
            Credit for a row put on the card, which is stored Paid
            (:func:`~app.services.grid_view_service.drawn_status`, the grid's
            answer too).
        is_paid: Whether that drawn status is a settled one, so a row on the
            card carries no Paid tick (finding plan#3063).
        other_accounts: The accounts the item's money is on other than the
            balance account, each drawn as a chip
            (:func:`~app.services.grid_view_service.other_accounts`, the
            grid's rule); empty for an item all on the balance account.
    """

    item_key: int | tuple[int, int] | EstimateKey
    name: str
    amount: Decimal
    on_balance: Decimal
    is_income: bool
    status_name: str
    is_paid: bool
    is_large: bool
    is_infrequent: bool
    category_group: str | None
    category_item: str | None
    due_date: date | None
    other_accounts: tuple[Account, ...]


@dataclass(frozen=True)
class DayOverflow:
    """The collapsed "+N more" residual for a day with more flows than fit.

    A day cell renders at most :data:`MAX_VISIBLE_DAY_FLOWS` named flow lines;
    the remainder collapse to one "+N more" line.  This carries that line's
    two service-computed values so the template does no money math: the
    ``count`` of hidden flows -- every one, a card's too, as each is a line
    the cell does not draw -- and their signed ``net`` (income positive,
    expense negative) of what they move on the balance account
    (:func:`fold_income_expense`).  Only days whose flow count exceeds the
    cap have one.
    """

    count: int
    net: Decimal


def build_day_entry(
    txn: PlanItem,
    figures: ItemFigures,
    threshold: Decimal,
    pay_cadence: PayCadence | None,
    balance: Account,
) -> DayEntry:
    """Create a DayEntry from a plan item -- a row, or a transfer's leg.

    **Every question below is one both shapes answer** (leaf
    ``balance:X-bi-6-1b``): ``is_income`` is the row's type or the leg's
    side, read through the one accessor each carries rather than through a
    type id compared here (the ``income_type_id`` argument this took), and
    ``name``, ``status``, ``recurs``, ``category`` and ``due_date`` are a
    leg's parent's columns read through the leg.

    Args:
        txn: The row or leg to convert, a row with its ``entries`` loaded.
        figures: The item's :class:`ItemFigures`, from the build's one
            valuation of its items (``calendar_items._figures``), a leg
            valued by its parent transfer (ruling **plan#1983**).  It
            replaced ``txn.effective_amount`` at plan step X-au-c2: that
            model property could not answer for a row whose amount is DERIVED,
            because such a row stores no figure and resolving one needs a
            database -- and, for a paycheck, the owner's whole pay-period set.
        threshold: Amount at or above which a transaction is large.
        pay_cadence: The owner's pay cadence for the infrequent badge, or
            ``None`` when no row in this build repeats
            (:func:`~app.services.calendar_infrequency.badge_cadence`).
        balance: The account whose balance the calendar shows, the one account
            the entry's chips leave out.

    Returns:
        A frozen DayEntry dataclass.
    """
    drawn = drawn_status(txn)
    return DayEntry(
        item_key=cell_key(txn),
        name=txn.name,
        amount=figures.whole,
        on_balance=figures.on_balance,
        is_income=txn.is_income,
        status_name=drawn.name,
        is_paid=drawn.is_settled,
        is_large=_is_large(figures.whole, threshold),
        is_infrequent=is_infrequent(txn, pay_cadence),
        category_group=txn.category.group_name if txn.category else None,
        category_item=txn.category.item_name if txn.category else None,
        due_date=txn.due_date,
        other_accounts=other_accounts(txn, balance),
    )


def build_estimated_day_entry(
    flow: EstimatedFlow,
    threshold: Decimal,
    pay_cadence: PayCadence | None,
    other_member: Account | None,
) -> DayEntry:
    """Create a DayEntry from an estimated occurrence past the last saved paycheck.

    The entry the row the occurrence would become would make (plan step
    ``pay_calendar:C9``, task plan#3945; ruling plan#3930: priced as its row
    would be).  A generated row takes its definition's name and category
    (``recurrence_engine._amounts``, ``transfer_recurrence``), and a
    transfer's is drawn as a leg named from its endpoints
    (:func:`~app.services.transfer_legs.leg_label`).  It is never paid: no
    row exists to settle.

    Args:
        flow: The occurrence, the account whose side it is, and its worth
            (:func:`~app.services.balance_at.cash_estimated_flows`).
        threshold: Amount at or above which an item is large.
        pay_cadence: The owner's pay cadence for the infrequent badge, or
            ``None`` when nothing in this build repeats.
        other_member: The member the occurrence is on when that is not the
            balance account, else ``None``
            (:meth:`~app.services.cash_flow_set.CashFlowSet.other_member`).
            An occurrence has no movement, so it is on one account whole: a
            card's estimated purchase is drawn with its chip and adds nothing
            to the day's figures (ruling plan#3526).

    Returns:
        A frozen DayEntry dataclass.
    """
    template = flow.template
    if isinstance(template, TransferTemplate):
        expense, income = leg_label(template.from_account, template.to_account)
        name = income if flow.is_income else expense
    else:
        name = template.name
    amount = flow.priced.cash
    unwritten = flow.priced.unwritten
    return DayEntry(
        item_key=EstimateKey(
            table=type(template).__tablename__,
            template_id=template.id,
            occurrence=unwritten.occurrence,
            account_id=flow.account_id,
        ),
        name=name,
        amount=amount,
        on_balance=amount if other_member is None else Decimal("0.00"),
        is_income=flow.is_income,
        status_name=StatusEnum.PROJECTED.value,
        is_paid=False,
        is_large=_is_large(amount, threshold),
        is_infrequent=estimate_is_infrequent(flow, pay_cadence),
        category_group=template.category.group_name if template.category else None,
        category_item=template.category.item_name if template.category else None,
        due_date=unwritten.due_date,
        other_accounts=() if other_member is None else (other_member,),
    )


def _is_large(amount: Decimal, threshold: Decimal) -> bool:
    """Return whether an item's whole figure is at or above the large threshold.

    **A MAGNITUDE, deliberately**: "large" asks how big the movement is, so a
    refund of $500 is as large as a charge of $500.  The same reading
    :func:`order_for_display` takes, and the opposite of the two FIGURES
    below.

    Args:
        amount: What the item comes to in all, signed.
        threshold: The large threshold.

    Returns:
        Whether the item is large.
    """
    return abs(amount) >= threshold


def order_for_display(entries: list[DayEntry]) -> None:
    """Sort one day's entries IN PLACE: income first, then by the magnitude shown.

    **The one place the day's display order is stated.**  It was spelled as a
    lambda inside the assembly loop, beside two folds that read the same amount
    the other way; naming it is what makes the difference visible.

    **The magnitude is right HERE and wrong in the two folds**, which is the
    whole reason this module exists.  This is a RANKING -- how big a movement
    is -- so a large refund belongs near the top of its day, exactly as
    ``spending_report_service._surprises`` ranks by ``-abs(delta)``.  A FIGURE
    that took the same ``abs()`` would report money arriving as money spent.

    Args:
        entries: One day's :class:`DayEntry` list, sorted in place.
    """
    entries.sort(key=lambda e: (not e.is_income, -abs(e.amount)))


def fold_income_expense(
    entries: list[DayEntry],
) -> tuple[Decimal, Decimal]:
    """Fold a collection of day entries into an (income, expense) pair.

    The single income/expense sign-fold for the calendar surface: income is the
    signed sum of the ``is_income`` entries; expense is the signed sum over the
    non-income ones, on the column's own convention that positive means money
    OUT.  Both legs seed at ``Decimal("0")`` so an empty or all-one-sign
    collection yields a ``Decimal``, never an int ``0`` -- money is always
    Decimal.  Applied per day to build ``MonthSummary.day_totals``, from which
    the month headline totals are then summed, so the per-day cells the
    calendar renders and the month total derive from one rule and cannot drift.

    **Each entry adds what it moves on the balance account**
    (:attr:`DayEntry.on_balance`, developer rulings plan#3526 and plan#4938).
    ``$800`` of groceries on the card Jan 3, paid off by the card's payment out
    of checking Jan 16, is ``$0`` on Jan 3 and ``$800`` on Jan 16, as checking's
    own balance falls.  From plan step CC-4-3 until plan task plan#3529 it
    folded every entry's whole figure, ``$1,600`` for that January, and until
    plan task plan#4808 the whole figure of each entry whose ROW was on the
    balance account: a ``$75`` bill put on the card with Credit and paid off
    the next payday read ``$150``, where checking fell ``$75``.

    **The expense leg took ``abs()`` until plan step
    ``bank_import:X-gj-2b-3``, and that was a MONEY DEFECT.**
    An entry's figure for a
    settled envelope is the sum of its entries -- NEGATIVE for one whose
    refunds exceeded its purchases, since ruling **bank_import:R-II** relaxed
    ``ck_transaction_entries_positive_amount`` to ``amount <> 0``.  ``abs()``
    could not change that answer while every purchase was positive and became a
    SIGN FLIP the moment one could be negative: ``-86.67`` reported as
    ``+86.67``, moving ``net`` by ``$173.34`` on a day the account RECEIVED the
    money, on the MONTH and YEAR headline figures.  **The third instance of one
    defect on one producer chain** -- ``_breakdown._totals_by_category`` and
    ``_window._spent_total`` are the other two, both fixed by the same step.

    **A negative expense is the honest figure and this project ruled so one
    surface over**: :mod:`~app.services.balance_at._cash_periods` states that a
    settled expense whose cash leg inverts stays on the EXPENSE row as a
    negative expense, graded by
    ``test_a_row_counts_on_its_TYPE_row_even_when_its_cash_leg_inverts``.
    Booking a refund into the INCOME leg instead grosses up both sides of the
    month, which is the misfiling **R-II** exists to prevent.

    Args:
        entries: The :class:`DayEntry` records for one day (or any collection
            to fold); each carries ``on_balance`` and ``is_income``.

    Returns:
        ``(income, expense)`` moved on the balance account, as a pair of
        ``Decimal`` values.
    """
    income = sum((e.on_balance for e in entries if e.is_income), Decimal("0"))
    expense = sum(
        (e.on_balance for e in entries if not e.is_income), Decimal("0"),
    )
    return income, expense


def day_overflow(entries: list[DayEntry]) -> DayOverflow:
    """Summarize the flows past the visible cap into a "+N more" residual.

    The entries are pre-sorted (:func:`order_for_display`), so the hidden tail
    is everything after the first :data:`MAX_VISIBLE_DAY_FLOWS`.  The residual
    ``net`` is signed (income positive, expense negative) and seeded at
    ``Decimal("0")`` so it stays a ``Decimal``.  Called only for days whose
    flow count exceeds the cap.

    **The net is :func:`fold_income_expense`'s own answer, not a second
    reduction of the same rule** (plan step ``bank_import:X-gj-2b-3``, found by
    adversarial design review).  This restated it as
    ``sum(amount if is_income else -amount)`` -- which is exactly
    ``income - expense`` over the hidden tail -- and the two spellings then
    had to be corrected TOGETHER when the ``abs()`` came out, which this
    docstring recorded as a fact rather than reading as the argument for
    collapsing them.  The module exists because those two readings drifted: a
    day cell and the "+N more" chip it hides rows behind reported a refund in
    opposite directions, and the chip is what the cell shows INSTEAD of those
    rows, so a disagreement is one cell contradicting itself.  One expression
    now, and the next sign question is asked in one place.

    Args:
        entries: One day's ordered :class:`DayEntry` list (length greater than
            :data:`MAX_VISIBLE_DAY_FLOWS`).

    Returns:
        The :class:`DayOverflow` for the hidden tail.
    """
    hidden = entries[MAX_VISIBLE_DAY_FLOWS:]
    income, expense = fold_income_expense(hidden)
    return DayOverflow(count=len(hidden), net=income - expense)
