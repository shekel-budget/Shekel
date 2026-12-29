"""
Shekel Budget App -- the owner's CASH-FLOW SET: checking and its cards.

The value that answers "whose plan items are this paycheck's rows" (developer
ruling ``credit_card:R-CC16``, 2026-09-18; design
``docs/design/credit_card_from_scratch.md`` 3.3, plan step CC-4-1).  A plan
item's ``account_id`` is the ONE account its money is expected to move through
-- the phone bill that is always paid by card is a row ON the card -- so every
reader of a paycheck's plan items (the budget grid, the dashboard's upcoming
bills, the spending report, the calendar) reads the owner's cash-flow accounts
as ONE SET rather than one account.  The set is the owner's primary grid
account plus their active revolving accounts; loans, investments and savings
stay out.  ``account_resolver.is_cash_flow_account`` is only "not amortizing"
and admits the IRAs and the savings accounts, which is why the set is a
predicate of its own rather than that one.

**A balance line is still ONE account's.**  The grid's Projected End Balance,
the calendar's end-of-day line, the dashboard's hero: each is the balance of
:attr:`CashFlowSet.balance`, a member of the set (the primary by default; an
override within the set as the grid has always allowed).  The rows are the
set's.  An override naming an account OUTSIDE the set -- a savings account --
keeps that account's single-account view, exactly as before this step: the set
is then that one account.

**A transfer between two members shows ONCE, from the balance line's side**
(developer ruling ``credit_card:R-CC23``, 2026-09-18).  Every transfer is one
row with a leg on each endpoint (two shadow rows, one per endpoint, until plan
step ``balance:X-bi-6-4d-2``), and a single-account reader sees one of them by
construction.  Widening to the set would draw BOTH legs of a checking -> card
payment, and the card's INCOME leg would render as a paycheck income row with
its figure in Total Income -- the owner's own transfer counted as income.  So
the far leg -- a leg on a non-balance member whose transfer's OTHER endpoint
is also a member -- is not a paycheck row.  A transfer with only
one endpoint in the set (savings -> card) still shows from that endpoint, as a
checking -> savings transfer always has.  Ruled against: showing both sides
(Total Income carries the transfer); hiding EVERY transfer row on a non-balance
member (hides a real planned act rather than a second view of one).

**A transfer between two members, with the balance line on NEITHER, shows
once from its FROM side** (developer ruling ``credit_card:R-CC38``,
2026-09-20, which amends ``R-CC23``; finding#1525, task#5546).  A
checking -> card B payment seen from card A's line is drawn as checking's
expense leg, money leaving the paycheck, as card B's own bills are drawn on
A's grid: the ruling picked that side over card B's income leg.  Its "the
subtotal counts it once" has had no object since ruling#2926 (below): A's
totals are what moves on A, and neither leg does, so they count the payment
``0.00`` whichever side is drawn.  It drew nowhere until task#5546, and
R-CC23's refusal above ("hides a real planned act") is why that was a gap
rather than the rule.

**The set decides which ROWS a screen draws, not what its totals count**
(developer ruling#2926, 2026-11-05, which amends ``R-CC16`` and
``R-CC23`` for the grid's totals; task#2932).  The grid's Total
Income, Total Expenses and Net Cash Flow are the balance account's own -- what
leaves it and what comes in -- so a bill on the card is drawn, and counted
once, by the card's payment out of checking.
From plan step CC-4-1 until that task the balance seam summed every member's
rows into the grid's totals and reconciled them with the one account's balance
through an "On other accounts" row, reading this module's far legs to keep the
card's half of a checking -> card payment out; on the ruling's example above
that read Total Expenses ``$710`` with ``+$45`` on other accounts.  Read off
checking alone it is ``$665``, the ``$500`` grocery and the ``$165`` payment,
and checking's balance moves by exactly that.  The far-leg query, the
``others`` view of the set and the seam's composed subtotal went together,
having no reader left.  The dashboard's still-due totals follow the same rule
(ruling#3524, task#3528), through
:meth:`CashFlowSet.is_on_balance_account`.  The analytics calendar's day, month
and year totals (ruling#3526) count what each item MOVED on the balance account,
whichever account its row is on
(:func:`~app.services.balance_at.cash_moved_by_item`, ruling#4938), as the
grid's do; they asked which account the ROW is on too, and added a
checking row's whole worth though part of it was bought on the card, until
task#4808.

**A screen that counts money draws one kind of row the set does not hold**: a
bill filed outside it that has money on an account the screen counts
(:attr:`PlanScope.money_on`).  The grid and the calendar count the balance
account's, so a Savings bill checking paid is on both (ruling#4938, ruling#7096);
the Spending report counts the whole set's, so what was bought on a card into a
Savings envelope is spending (step#5116).

The rule's subject -- the transfers with both endpoints in the set -- is
spelled ONCE, by :func:`leg_accounts_shown`'s test of a transfer its caller
already holds, which decides the LEGS every display reader draws (a reader
draws a transfer's legs from the parent rather than loading its shadow rows,
and asks this module which of its two sides the set shows).  It was spelled a
second time, as a query the balance seam's composed subtotal read, until
task#2932 deleted that subtotal.  Every display reader's rows are the
set's OWN (:func:`own_rows_clause`) --
every member's plan rows, less every shadow until plan step
``balance:X-bi-6-4d-2`` deleted them -- beside the LEGS of every
transfer the set touches (:func:`touched_transfers_clause`, then
:func:`set_transfer_legs`), one list since **step#2130** and two
halves of one value (``PlanItems``) until it: the grid since leaf
``X-bi-6-1``, the dashboard's bills, the calendar and the Spending report
since leaf ``X-bi-6-1b``.  **The ROW spelling of the rule --
``paycheck_rows_clause``, every member's rows less the far-leg shadow through
``far_leg_clause`` -- was DELETED at ``X-bi-6-1b`` with its last reader**: a
fence with no reader is deleted, not kept.

**A screen states its scope ONCE** (**step#2130**): it fills in a
:class:`PlanScope` -- the set, the read pass, a :class:`Paychecks`,
:class:`AttributionSpan` or :class:`DrawnSpan` window, a :class:`PlanBand`,
expenses only, and the accounts whose money brings in a row filed outside the
set -- and :func:`load_plan_items` applies every part to both parent tables
in one place and answers one list, the rows by id then the sides.

**What is still unpaid is the read pass's one answer**
(:func:`~app.services.balance_at.unpaid`, step#5219), of which the loader takes
what the scope holds; a query answers what is paid or cancelled, and what holds
money.  Until that step one query answered them all, by status.

Services boundary (``CLAUDE.md``): no Flask symbol.  The clauses are built,
never executed, here; the queries this module DOES run are
:func:`load_plan_items`'s (with the record pre-load a screen that reads
records asks for).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import TypeVar

from sqlalchemy import and_, or_
from sqlalchemy.orm import Query
from sqlalchemy.orm.interfaces import LoaderOption
from sqlalchemy.sql.expression import ColumnElement

from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, EstimatedFlow, unpaid
from app.services.definition_accounts import MoneyAccounts, accounts_on
from app.services.money_moved import holds_money, rows_moving_money_on
from app.services.transfer_legs import (
    PlanItem,
    PlanParent,
    TransferLeg,
    expense_legs,
    grid_transfer_legs,
    preload_side_records,
)
from app.services.unpaid_item import UnpaidItem
from app.services.unpaid_rows import saved_rows
from app.utils.balance_predicates import (
    balance_contributing_clause,
    is_projected_clause,
    settled_status_ids,
)


@dataclass(frozen=True)
class CashFlowSet:
    """The owner's cash-flow accounts, and which one's balance line renders.

    Built by :func:`app.services.account_resolver.resolve_cash_flow_set`; read
    by every plan-item reader; the balance seam reads only its
    :attr:`balance`, through the route (task#2932).  Frozen and
    total: :attr:`balance` is always a member of :attr:`members`, which is
    never empty.

    Attributes:
        balance: The account whose BALANCE the surface renders -- the primary
            grid account by default, or the override the request named.
        members: Every account whose plan items are the paycheck's rows:
            the PRIMARY first, then the owner's active cards by
            ``sort_order`` then ``id``, then for the Spending report alone the
            archived ones (step#5116).  The balance account is a member and
            not necessarily the first -- an override naming a card puts the
            card on the line and leaves the order alone.  ONE account when
            the owner has no active card, or when the balance line is an
            account outside the set.
    """

    balance: Account
    members: tuple[Account, ...]

    def __post_init__(self):
        """Refuse a balance line that is not a member: the type's one invariant."""
        if not any(m.id == self.balance.id for m in self.members):
            raise ValueError(
                "the balance account must be a member of the set: "
                f"balance={self.balance.id} members="
                f"{[m.id for m in self.members]}"
            )

    @property
    def member_ids(self) -> tuple[int, ...]:
        """The members' ``budget.accounts.id`` values, in member order."""
        return tuple(m.id for m in self.members)

    def seen_from(self, balance: Account) -> "CashFlowSet":
        """The VIEW of this set behind *balance*'s line: the ``?account_id=`` rule.

        The one rule of the grid's override, stated on the set it applies to
        (plan step ``credit_card:CC-5-2``; the walk lived inline in the
        resolver's private builder, then named ``_cash_flow_set``, since
        CC-4-1): a member keeps the
        set's rows behind its own balance line, and an account OUTSIDE the
        set is that account's single-account view, exactly as before the set
        existed.  A pure derivation, so the OWNER's set is resolved once per
        request and the view it renders is read off it -- the alternative,
        a second resolve for the accounts a purchase may name beside the
        one for the rows the page shows, would run the primary chain and
        the cards query twice per grid render for one answer.

        Args:
            balance: An account the caller has ADMITTED as the balance line
                (:func:`~app.services.account_resolver.resolve_cash_flow_set`
                runs the admission test); never an unadmitted row.

        Returns:
            This set behind *balance*, or :meth:`single` of *balance*.
        """
        if balance.id in self.member_ids:
            return CashFlowSet(balance=balance, members=self.members)
        return CashFlowSet.single(balance)

    def is_on_balance_account(self, item: "PlanItem | EstimatedFlow") -> bool:
        """Return whether *item* is on the account whose balance the screen shows.

        Whether an item still to be paid is EXPECTED to move through that
        account (developer ruling#2926, ruling#3524 and ruling#3526;
        task#2932, task#3528 and task#3529).  Its readers are the
        dashboard's still due, over Projected rows alone, and the analytics
        calendar's ESTIMATED occurrences past the last saved paycheck, which
        have no row and no movement and so are on one account whole
        (``calendar_items._estimated_flows`` draws each from the member whose
        side it shows).  A screen draws every member's items behind one
        account's balance line, and its totals are that account's own, so such
        an item on another member is drawn and not added in.  A purchase on the
        card is then counted once, by the card's payment out of checking.  A
        leg is on the account of the side the set drew
        (:func:`leg_accounts_shown`), so a checking -> card payment seen from
        checking's line is checking's.

        **It never answers where an item's money MOVED.**  A checking row
        bought in part on the card is on checking here and on both accounts in
        its movements, which are the balance seam's to read: the grid's
        totals and the calendar's saved items take them from one producer
        there (:func:`~app.services.balance_at.cash_moved_by_item`,
        ruling#4938).  The calendar's folds asked this for every item until
        task#4808.

        Args:
            item: A row or a leg this set's loader selected
                (:func:`load_plan_items`), or an estimated occurrence a member
                shows, and so on a member.

        Returns:
            ``True`` for an item on :attr:`balance`; ``False`` for one on
            another member.

        Raises:
            ValueError: *item* is on no member -- an item some other loader
                selected, whose totals this set cannot answer for.  Answering
                ``False`` would drop it out of a total with nothing said.
        """
        if item.account_id not in self.member_ids:
            raise ValueError(
                f"the item is on account {item.account_id}, which is not a member "
                f"of the set: members={list(self.member_ids)}"
            )
        return item.account_id == self.balance.id

    @classmethod
    def single(cls, account: Account) -> "CashFlowSet":
        """The set of ONE account: its own rows behind its own balance line.

        The shape the resolver answers for an owner with no card or for a
        balance line outside the set, and what :meth:`seen_from` answers for
        the latter.  A legitimate set, not a compatibility shim: its rows are
        that account's own.
        """
        return cls(balance=account, members=(account,))


def own_rows_clause(cash_flow: CashFlowSet):
    """Return the clause selecting the set's OWN plan rows: every member's.

    ``Transaction.account_id IN members``: every member's rows, for a reader
    that draws a transfer's legs from the parent (leaf ``X-bi-6-1``, ruling
    **R-BAL87**) -- every display reader since leaf ``X-bi-6-1b``.  Until plan
    step ``balance:X-bi-6-4d-2`` deleted the shadow rows, a ``transfer_id IS
    NULL`` term kept every shadow from loading beside the legs: the clause it
    replaced (``paycheck_rows_clause``) dropped only the FAR leg and kept the
    near one as a row, and this dropped both, because the near leg is drawn as
    a :class:`~app.services.transfer_legs.TransferLeg` by
    :func:`leg_accounts_shown`'s rule.  No transaction row names a transfer
    since, so every member row is an own row.

    Args:
        cash_flow: The set.

    Returns:
        A SQLAlchemy boolean clause over :class:`Transaction`.
    """
    return Transaction.account_id.in_(cash_flow.member_ids)


def _rows_with_money_too(
    cash_flow: CashFlowSet, money_on: tuple[int, ...],
) -> ColumnElement[bool]:
    """Return the clause selecting the set's own rows, and any row with money on *money_on*.

    What :attr:`PlanScope.money_on` asks for: a Savings bill marked Paid from
    checking is on no account of checking's set, and its money is in checking's
    totals (ruling#4938, ruling#7096).

    Args:
        cash_flow: The set.
        money_on: The accounts whose money brings in a row filed outside it.

    Returns:
        A SQLAlchemy boolean clause over :class:`Transaction`; the set's own rows'
        alone where *money_on* names no account.
    """
    own_rows = own_rows_clause(cash_flow)
    if not money_on:
        return own_rows
    return or_(own_rows, rows_moving_money_on(*money_on))


def draws_with_its_money(cash_flow: CashFlowSet, row: Transaction) -> bool:
    """Return whether a screen whose totals are the balance account's still draws *row*.

    Asked after a change to *row* by a door whose answer redraws its cell alone
    (ruling#7096): a Savings bill is on checking's grid while checking's money
    is in it, and a "Paid from" put back on Savings takes it off, so the page has
    to be read again.  The clause is the loader's own
    (:func:`_rows_with_money_too`).  Which paycheck the row is in, and whether it
    is deleted, are not asked: a door that changes either reads the page again
    already.

    Args:
        cash_flow: The set the screen draws.
        row: The row, its change flushed.

    Returns:
        ``True`` while the screen draws it.
    """
    return db.session.query(
        db.session.query(Transaction)
        .filter(
            Transaction.id == row.id,
            _rows_with_money_too(cash_flow, (cash_flow.balance.id,)),
        )
        .exists()
    ).scalar()


def leg_accounts_shown(
    cash_flow: CashFlowSet, accounts: MoneyAccounts,
) -> tuple[int, ...]:
    """Return which of a transfer's *accounts* the set draws its leg of.

    Rulings **R-CC23** and **R-CC38**.

    The ONE reader-facing spelling of the rule (the row spelling,
    ``far_leg_clause``, went at leaf ``X-bi-6-1b``): a
    transfer with BOTH endpoints in the set shows once, from the balance
    line's side, or from its FROM side when the balance line is on neither;
    one with a single endpoint in the set shows from that endpoint; one
    touching no member shows nowhere.  Stated over the two endpoint columns
    of a transfer the caller already holds; it is the rule's only spelling
    since task#2932 deleted the query the balance seam's composed subtotal
    read.

    **The fourth arm** -- both endpoints in the set and the balance line on
    NEITHER, a checking -> card B payment seen from card A's balance line,
    members ``(checking, A, B)`` -- answers the FROM side (ruling
    **R-CC38**, task#5546): the payment is drawn on A's grid as checking's
    expense leg, a side the transfer has, so
    :func:`~app.services.transfer_legs.leg_of` takes it.  (Answering the
    balance account was the first cut at leaf ``balance:X-bi-6-1``, and
    ``leg_of`` refused it as a leg the transfer has no side on -- a 500 on
    the grid; it answered ``()``, drawing the payment nowhere, from then
    until task#5546.)  It moves nothing on A, so A's totals, which are what
    moves on the balance account (ruling#2926), count it ``0.00``: it is
    drawn and not added in, as card B's own bills on A's grid are.

    **A recurring transfer's DEFINITION is asked the same question** (plan
    step ``pay_calendar:C9``, task#3945): past the last saved paycheck
    the analytics calendar draws an estimated occurrence of a transfer
    template where its written transfer's leg would be drawn, and the two
    endpoint columns are the template's.

    Args:
        cash_flow: The set.
        accounts: The two a transfer the caller loaded is between, or an estimated
            occurrence of a recurring one.

    Returns:
        The account ids to draw a leg for: one when the transfer touches a
        member, none when it touches none.  Never two -- both sides in the
        set is the far-leg case, and a set cannot hold an endpoint twice
        (``ck_transfers_different_accounts``).
    """
    members = set(cash_flow.member_ids)
    on_from = accounts.from_account_id in members
    on_to = accounts.to_account_id in members
    if on_from and on_to:
        balance_id = cash_flow.balance.id
        if balance_id in (accounts.from_account_id, accounts.to_account_id):
            return (balance_id,)
        return (accounts.from_account_id,)
    if on_from:
        return (accounts.from_account_id,)
    if on_to:
        return (accounts.to_account_id,)
    return ()


def touched_transfers_clause(cash_flow: CashFlowSet):
    """Return the clause selecting every transfer the set TOUCHES.

    ``Transfer.from_account_id IN members OR Transfer.to_account_id IN
    members``: the transfer twin of :func:`own_rows_clause` (leaf
    ``X-bi-6-1b``), and the ONE spelling of which parents a reader of the
    set's plan items loads before :func:`leg_accounts_shown` decides which
    side -- if any -- it draws.  :func:`load_plan_items` puts THIS on its
    transfer query beside :func:`own_rows_clause` on its row query, with the
    screen's window and band on both (**step#2130**; every
    display reader appended the two clauses and its own filters itself until
    then); the grid's loader spelled it inline until leaf ``X-bi-6-1b`` gave
    it three more readers.

    Args:
        cash_flow: The set.

    Returns:
        A SQLAlchemy boolean clause over :class:`Transfer`.
    """
    member_ids = cash_flow.member_ids
    return or_(
        Transfer.from_account_id.in_(member_ids),
        Transfer.to_account_id.in_(member_ids),
    )


def set_transfer_legs(
    cash_flow: CashFlowSet, transfers: Iterable[Transfer],
) -> list[TransferLeg]:
    """Return the legs the set draws for *transfers*, their records not loaded.

    :func:`~app.services.transfer_legs.grid_transfer_legs` under the set's
    own rule: one leg per account :func:`leg_accounts_shown` names for each
    transfer.  The leaf's loader takes the rule as a function so that it
    states no set of its own; this is where the set supplies it, ONCE, for
    every reader (leaf ``X-bi-6-1b``), through :func:`load_plan_items` since
    **step#2130**.  A reader that reads the legs' records asks that
    loader to pre-load them (``side_records``: the Spending report,
    **ruling#2136**); the grid, the dashboard and the calendar read none.

    Args:
        cash_flow: The set.
        transfers: The parents the loader selected for a screen's scope, with
            the relationships its render will read.

    Returns:
        The legs, in transfer order then side order; ``[]`` for none.
    """
    return grid_transfer_legs(
        transfers, lambda transfer: leg_accounts_shown(cash_flow, accounts_on(transfer)),
    )


#: The parent table a scope's query is rooted at, ``Transaction`` or
#: ``Transfer``: a query narrowed here comes back rooted at the same one.
_Parent = TypeVar("_Parent", bound=PlanParent)


class PlanBand(Enum):
    """Which plans a screen draws, by their state or by the money they hold.

    One part of a :class:`PlanScope`, and each band is ONE predicate over
    either parent table, ``Transaction`` or ``Transfer``: a state through the
    clause :mod:`app.utils.balance_predicates` already states for it, and money
    through :func:`~app.services.money_moved.holds_money` -- so a screen's
    bill rows and its transfer sides are drawn from the same band because
    there is one statement of it, not two that agree.

    * :attr:`EVERY` -- no status filter: the grid draws every row and side,
      cancelled included, and its cells decide what they show.
    * :attr:`PROJECTED` -- still unpaid: the dashboard's unpaid bills.
    * :attr:`SETTLED` -- paid or received: the Spending report's Estimate Surprises.
    * :attr:`HOLDS_MONEY` -- money is recorded for it, whatever its state: what the
      Spending report adds up, an open envelope's purchases included (ruling#6876).
    * :attr:`BALANCE_CONTRIBUTING` -- projected or settled, never cancelled:
      the calendar's day cells (the F-3 Choice-2 predicate, wider than the
      grid subtotal's on purpose).
    """

    EVERY = "every"
    PROJECTED = "projected"
    SETTLED = "settled"
    HOLDS_MONEY = "holds_money"
    BALANCE_CONTRIBUTING = "balance_contributing"

    @property
    def takes_unpaid(self) -> bool:
        """Whether it holds what is still unpaid, which the read pass answers and no query."""
        return self in (
            PlanBand.EVERY, PlanBand.PROJECTED, PlanBand.BALANCE_CONTRIBUTING,
        )

    def clauses(self, model: type[PlanParent]) -> tuple[ColumnElement[bool], ...]:
        """Return the band's filters over *model*.

        Args:
            model: ``Transaction`` or ``Transfer``; both carry ``status_id``
                and ``is_deleted`` under the same names, and a transfer's money is
                its own figure where a row's is what was recorded under it.

        Returns:
            A tuple of SQLAlchemy clauses over *model*; empty for
            :attr:`EVERY`.
        """
        if self is PlanBand.PROJECTED:
            return (is_projected_clause(model),)
        if self is PlanBand.SETTLED:
            return (model.status_id.in_(settled_status_ids()),)
        if self is PlanBand.HOLDS_MONEY:
            return (holds_money(model),)
        if self is PlanBand.BALANCE_CONTRIBUTING:
            return (balance_contributing_clause(model),)
        return ()


@dataclass(frozen=True)
class Paychecks:
    """A window of pay periods: the items FILED under any of them.

    The grid's, the dashboard's, the calendar's and the Spending report's
    pay-period window: selected by period membership, ``pay_period_id IN
    (...)``, on either parent table.

    Attributes:
        period_ids: The ``budget.pay_periods.id`` values the window holds.
    """

    period_ids: tuple[int, ...]

    @property
    def selects_nothing(self) -> bool:
        """``True`` for no periods: the loader answers ``[]`` with no statement."""
        return not self.period_ids

    def narrow(self, query: Query[_Parent], model: type[_Parent]) -> Query[_Parent]:
        """Return *query* over *model* narrowed to the window.

        Args:
            query: A query rooted at *model*.
            model: ``Transaction`` or ``Transfer``.

        Returns:
            The narrowed query.
        """
        return query.filter(model.pay_period_id.in_(self.period_ids))

    def holds(self, item: UnpaidItem) -> bool:
        """Return whether unpaid *item* is in one of the paychecks."""
        return item.period.period_id in self.period_ids


@dataclass(frozen=True)
class AttributionSpan:
    """A calendar span: the items ATTRIBUTED to a day inside it.

    The Spending report's calendar window: an item belongs to the span when
    ``COALESCE(due_date, its pay period's start)`` falls in ``[first_day,
    last_day]``, across all the owner's periods, so a bill due in month M is
    M's even when its funding period does not overlap M.  The period is
    JOINED for its start and not loaded.

    Attributes:
        first_day: The span's first calendar day (inclusive).
        last_day: The span's last calendar day (inclusive).
    """

    first_day: date
    last_day: date

    @property
    def selects_nothing(self) -> bool:
        """``False``: which days an item is attributed to only the database answers."""
        return False

    def narrow(self, query: Query[_Parent], model: type[_Parent]) -> Query[_Parent]:
        """Return *query* over *model* narrowed to the items attributed to the span.

        **The joined period must be the item's OWN owner's**, which is a fact
        the database holds for a row (``fk_transactions_owner_period``) and
        not for a transfer, whose period key is a plain one.  Stated against
        the item's ``user_id`` -- a member's own owner, held equal to every
        endpoint's by the transfer's composite account keys -- it selects
        what the report's ``PayPeriod.user_id == <the owner>`` did, without a
        second statement of who the owner is.

        Args:
            query: A query rooted at *model*.
            model: ``Transaction`` or ``Transfer``; both carry ``due_date``,
                ``pay_period_id`` and ``user_id``.

        Returns:
            The narrowed query, ``budget.pay_periods`` joined.
        """
        attribution_day = db.func.coalesce(model.due_date, PayPeriod.start_date)
        return (
            query.join(PayPeriod, model.pay_period_id == PayPeriod.id)
            .filter(
                PayPeriod.user_id == model.user_id,
                attribution_day >= self.first_day,
                attribution_day <= self.last_day,
            )
        )

    def holds(self, item: UnpaidItem) -> bool:
        """Return whether unpaid *item*'s day, by the same rule, is in the span."""
        due_date = item.days.due_date
        attribution_day = item.period.start_date if due_date is None else due_date
        return self.first_day <= attribution_day <= self.last_day


@dataclass(frozen=True)
class DrawnSpan:
    """A calendar span: the items that can be DRAWN on a day inside it.

    The analytics calendar's window (task#2959).  An item is drawn on
    the day its account counts it from
    (:func:`~app.services.balance_at.plan_item_day`): its paycheck's attribution
    day, inside that paycheck, or, for an item a card counts from its own date
    (ruling#2926), that date, which can fall outside it.  So the items that
    can land in the span are those filed in a paycheck it touches and those dated
    inside it; the calendar's placement drops the rest.  Selected by paycheck
    alone (:class:`Paychecks`), $50.00 on the card dated Jan 31 with its row in
    the Feb 13 paycheck was missing from January, the month the card counts it in.

    Attributes:
        period_ids: The ``budget.pay_periods.id`` values of the paychecks the
            span touches.
        first_day: The span's first calendar day (inclusive).
        last_day: The span's last calendar day (inclusive).
    """

    period_ids: tuple[int, ...]
    first_day: date
    last_day: date

    @property
    def selects_nothing(self) -> bool:
        """``False``: an item can be dated in a span no saved paycheck touches."""
        return False

    def narrow(self, query: Query[_Parent], model: type[_Parent]) -> Query[_Parent]:
        """Return *query* over *model* narrowed to the items filed in or dated in the span.

        Args:
            query: A query rooted at *model*.
            model: ``Transaction`` or ``Transfer``; both carry ``pay_period_id``
                and ``due_date``.

        Returns:
            The narrowed query.
        """
        return query.filter(or_(
            model.pay_period_id.in_(self.period_ids),
            model.due_date.between(self.first_day, self.last_day),
        ))

    def holds(self, item: UnpaidItem) -> bool:
        """Return whether unpaid *item* is filed in, or dated in, the span."""
        due_date = item.days.due_date
        return item.period.period_id in self.period_ids or (
            due_date is not None and self.first_day <= due_date <= self.last_day
        )


@dataclass(frozen=True)
class PlanScope:
    """WHICH plan items a screen draws: its scope, stated once for both tables.

    The one value a reader of the set's plan items fills in
    (**step#2130**, **ruling#2131**): the grid, the dashboard's bills, the
    calendar and the Spending report each state their scope here and call
    :func:`load_plan_items`, which applies every part to each
    parent table in one place.  Until that step each wrote two queries, one
    over ``budget.transactions`` and one over ``budget.transfers``, and
    spelled every part twice -- five times over.

    Attributes:
        cash_flow: Whose items: the set's own rows
            (:func:`own_rows_clause`) and the legs of every transfer it
            touches (:func:`touched_transfers_clause`), drawn from the side
            :func:`leg_accounts_shown` names.
        ctx: The screen's read pass: the set's owner, the scenario the items live
            in, and what is still unpaid.
        window: :class:`Paychecks`, :class:`AttributionSpan` or
            :class:`DrawnSpan`.
        band: The :class:`PlanBand` the items are drawn from.
        expenses_only: ``True`` keeps the expense rows and the sides money
            LEAVES by (:func:`~app.services.transfer_legs.expense_legs`): a
            bill, or money spent.
        money_on: The accounts, each a member of the set, whose money also brings
            in a row filed OUTSIDE it
            (:func:`~app.services.money_moved.rows_moving_money_on`): those the
            screen counts the money of, so it draws the row that money belongs
            to.  The balance account for the grid and the calendar, whose totals
            are its own, so a Savings bill marked Paid from checking is on both
            (ruling#4938, ruling#7096); every member for where the money went on
            the Spending report, which counts a card's purchases beside
            checking's (step#5116); none for its missed plans, nor for the
            dashboard's unpaid bills.  A transfer needs no such arm: a
            side of it on a member is a side the set touches.
    """

    cash_flow: CashFlowSet
    ctx: BalanceContext
    window: Paychecks | AttributionSpan | DrawnSpan
    band: PlanBand
    expenses_only: bool
    money_on: tuple[int, ...]


def load_plan_items(
    scope: PlanScope,
    row_loads: tuple[LoaderOption, ...],
    transfer_loads: tuple[LoaderOption, ...],
    *,
    side_records: bool = False,
) -> list[PlanItem]:
    """Load the plan items *scope* selects: bill rows, then transfer sides.

    **The ONE loader of a screen's plan items** (**step#2130**), in two halves
    (step#5219).  **What is still unpaid** is the read pass's one answer
    (:func:`_unpaid_in`), taken where the band holds it.  **Everything else** is
    asked of the saved rows (:func:`_saved_in`), each part of the scope a clause
    on both parent tables: the scenario, the window, live (not deleted) and the
    band through :func:`_scoped`; the set through :func:`own_rows_clause` and
    :func:`touched_transfers_clause`, and the rows outside it with money on the
    accounts the scope names.  Expenses only is then asked of
    every row and side alike, so a screen's rows and its transfers cannot disagree
    on scope.

    **Each table's loads are the screen's, and only for a read of its own**
    (task#4569, ruling#4121 and ruling#4123).  What pricing reads is
    the amount model's to load: each of its set doors re-selects what the
    parents it is handed miss, so a load a screen applied for pricing's
    sake would be a second home of the door's.  Until that task this loader
    applied ``transfer_pricing_load_options`` to every screen's transfers, the
    grid's, the dashboard's, the calendar's and the Spending report's alike;
    the dashboard's bills were the one screen reading a transfer's period of
    their own, so it is the one whose *transfer_loads* names it.

    **The list is in one order, a function of the data**: rows by id, then
    the sides in transfer id then side order -- exactly
    :func:`~app.services.transfer_legs.key_order` (**finding#2186**).
    The row query carried no ``ORDER BY`` before, so a grid cell holding two
    rows drew them in whatever order the planner returned, which two copies of
    one state showed reversed (the X-bi-6-5 kit, 2026-10-29).

    One statement a table for each half, each with what its loader options select
    in: none for the saved half of a screen that draws only what is unpaid, none
    for an unpaid half with nothing in it or, already loaded by the pass, with no
    loads asked of it; none at all for a window that
    :attr:`~Paychecks.selects_nothing`; one more for *side_records*.

    Args:
        scope: The screen's :class:`PlanScope`.
        row_loads: The loader options for what the screen's readers read off
            a ROW (each screen keeps its own).
        transfer_loads: The loader options for what the screen's readers read
            off a TRANSFER, ``()`` for a screen reading none: a transfer's
            endpoints, status and category are ``lazy="joined"`` on the
            model, and what its price reads the amount model loads.
        side_records: ``True`` for a screen whose readers read a side's
            RECORD (the Spending report's timeliness): every side's record is
            pre-loaded in one statement
            (:func:`~app.services.transfer_legs.preload_side_records`,
            **ruling#2136**: called by a reader that reads records, and by no
            other).

    Returns:
        The rows, then the sides: one list of
        :data:`~app.services.transfer_legs.PlanItem`.
    """
    if scope.window.selects_nothing:
        return []
    own_rows = own_rows_clause(scope.cash_flow)
    touched = touched_transfers_clause(scope.cash_flow)
    rows = _by_id(
        _unpaid_in(scope, Transaction, row_loads),
        _saved_in(
            scope, Transaction, row_loads, on_the_set=own_rows,
            drawn=_rows_with_money_too(scope.cash_flow, scope.money_on),
        ),
    )
    sides = set_transfer_legs(scope.cash_flow, _by_id(
        _unpaid_in(scope, Transfer, transfer_loads),
        _saved_in(scope, Transfer, transfer_loads, on_the_set=touched, drawn=touched),
    ))
    if scope.expenses_only:
        rows = [row for row in rows if not row.is_income]
        sides = expense_legs(sides)
    if side_records:
        preload_side_records(side.transfer for side in sides)
    return [*rows, *sides]


def _by_id(*halves: list[_Parent]) -> list[_Parent]:
    """Return the halves of one table's rows as one list, by id."""
    return sorted((record for half in halves for record in half), key=lambda one: one.id)


def _unpaid_in(
    scope: PlanScope, model: type[_Parent], loads: tuple[LoaderOption, ...],
) -> list[_Parent]:
    """Return *model*'s rows of what is still unpaid on the set, in the scope's window.

    The read pass's one answer (:func:`~app.services.balance_at.unpaid`), each item once
    however many members it is on.

    Args:
        scope: The screen's :class:`PlanScope`.
        model: ``Transaction`` or ``Transfer``.
        loads: What the screen reads off each.

    Returns:
        The saved rows, *loads* on them; empty where the band holds nothing unpaid.
    """
    if not scope.band.takes_unpaid:
        return []
    return saved_rows(
        (
            side for member_id in scope.cash_flow.member_ids
            for side in unpaid(scope.ctx).on(member_id) if scope.window.holds(side.item)
        ),
        model, loads,
    )


def _saved_in(
    scope: PlanScope,
    model: type[_Parent],
    loads: tuple[LoaderOption, ...],
    *,
    on_the_set: ColumnElement[bool],
    drawn: ColumnElement[bool],
) -> list[_Parent]:
    """Return *model*'s rows the scope holds that :func:`_unpaid_in` does not answer.

    Those paid or cancelled, and any off the set drawn for the money it holds on an
    account the scope names, paid or not: that money is always saved.

    Args:
        scope: The screen's :class:`PlanScope`.
        model: ``Transaction`` or ``Transfer``.
        loads: What the screen reads off each.
        on_the_set: The clause selecting those the set holds.
        drawn: The clause selecting those the screen draws.

    Returns:
        The rows, in no order; none, with no statement, for a screen of the set's unpaid
        items alone.
    """
    if scope.band is PlanBand.PROJECTED and not scope.money_on:
        return []
    query = _scoped(scope, model).options(*loads).filter(drawn)
    if scope.band.takes_unpaid:
        query = query.filter(~and_(on_the_set, is_projected_clause(model)))
    return query.all()


def _scoped(scope: PlanScope, model: type[_Parent]) -> Query[_Parent]:
    """Return the query of *model*'s live rows in *scope*'s scenario, window and band.

    The parts of a scope both tables state alike, stated once; the set only
    differs by table and :func:`load_plan_items` adds it.

    Args:
        scope: The screen's :class:`PlanScope`.
        model: ``Transaction`` or ``Transfer``.

    Returns:
        A query rooted at *model* -- built, not executed.
    """
    return scope.window.narrow(db.session.query(model), model).filter(
        model.scenario_id == scope.ctx.scenario_id,
        model.is_deleted.is_(False),
        *scope.band.clauses(model),
    )
