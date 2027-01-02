"""The ledger worked out from the records: every line, for one owner and scenario.

The read X-ew's first leaf built (step#2513, task#2526):
for one owner and one scenario, every line the stored journal held a net for,
worked out from today's records by the very rules the stored ledger's writers
posted from -- built BESIDE the store, proven equal to it to the cent by the
parity test (task#2527) and the production run (task#2528), and the one read
X-ew's second leaf (step#2515) moved every report onto before
task#3133 deleted the writers.  The kinds of line:

* **the movement lines**: each dated movement, whatever its parent's state
  (step#6230), books its cash leg on the account its money moved through and its
  counter leg on its parent's category line or the owner's Transfers in
  transit (:func:`._movements.purchase_target`), on the day its account counts
  it from, in the paycheck it counts in
  (:meth:`app.services.money_moved.Share.counted_in`, step#6537): the one holding
  the day it happened, which can be earlier than the line's own;
* **a card's items on their dates**: each plan item a card counts from its own
  date, marked or not (ruling#2926), books its card leg on that day and its
  counter where its movement will once recorded (:func:`._movements.booked_legs`),
  filed in the paycheck it counts in, past or future (ruling#4578, ruling#4580):
  the card's books, read off its fold (:func:`app.services.balance_at.card_books`)
  so no item is priced twice;
* **a card's redemptions of cash back by itself** (task#6167): each one the card
  makes that no record shows books its card leg on its own day and its counter on
  the category of the card's Cash back item, where a recorded one books
  (ruling#5812), or Uncategorized before the card has the item.  It names no
  paycheck, since it is no row (ruling#5802), so a reader windowing by paycheck
  files it by its day;
* **a card's worked-out interest** (step#1247): the charge of each close books its card
  leg on the closing day and its counter on the category of the card's Interest item,
  or Uncategorized before the card has the item or the owner has picked one.  It names
  no paycheck either, for the same reason;
* **the account corrections**: each non-loan account's opening and true-ups,
  measured as its balance is (:func:`._account_walk.account_corrections`,
  :func:`._account_anchors.account_correction_lines`) -- a card's by its fold,
  with those items in, and every other account's by the replay over its
  records -- naming no paycheck: a reader windowing by paycheck files each by
  its day on the paychecks the owner has when it asks (ruling#2519,
  :meth:`LedgerLine.filed_period_id`);
* **the loan lines**: each loan's opening, true-ups and settled payment
  splits off its one walk (:func:`._loan_corrections.loan_correction_lines`).

**It issues no write of its own and creates no row of any table**: every
line names its chart account by a :class:`~._chart.ChartKey`
(ruling#2518), never by a stored chart row.  **Its queries read the caller's pending rows as
flushed**: its first query autoflushes whatever the session holds pending,
as every query in the session does, so a balance check or a movement a
write has staged is read rather than missed -- which is why the read leaves
autoflush on, and why "it flushes nothing" is true only of a clean session.
A loan's terms are read by the loans' ids for the same reason, never off
``Account.loan_params`` as the session loaded it: terms written by their
``account_id`` after that load were missed until finding#2691 moved the
read (:func:`app.services.loan_ledger.walk_loan_ledgers`).

**The records are read owner-wide, each kind once** (finding#2147's
requirement, ruling#2136; ruling#2623), a card's books apart:
:func:`app.services.cash_ledger.owner_cash_records` loads the owner's
movements under the fold's own clause set, and every non-loan account's
opening and assertions, in four statements whatever the number of accounts
or movements, and hands back each account's walk built from its own slice --
so a movement's lines and its account's walk read it once.  Each walk is
then framed and booked in memory (:func:`._account_walk.account_corrections`).
Every loan is walked from one load too
(:func:`app.services.loan_ledger.walk_loan_ledgers`, task#2649):
its terms, statements, rate history, escrow lines and settled payments
each loaded once for all of the owner's loans.  So the read's statements do not grow with
the number of accounts, loans or movements: they depend only on which kinds of
record the owner holds (an escrow line's versions, a settled payment's
paychecks, a $0.00 close's records are each one statement when any exists).

**It asks the pay calendar for an owner whose money moved or who holds a card, and no
other** (finding#2875, task#4583, step#6533): a line carries the paycheck its money
counts in, a movement's, a card item's or a loan payment's, and an opening,
a true-up, a card's own redemption or its interest names none.  Filing that kind by its day is
the concern of a reader that windows by paycheck (:meth:`LedgerLine.filed_period_id`), so a reader
that asks a line's key, day and amount alone (the balance sheet, the re-type
refusal's :func:`accounts_hold_lines`) answers for an owner whose calendar
could file nothing.  Money is recorded for a plan, and a plan is in a saved paycheck, so the
calendar of an owner whose money moved can file it; and a card's fold places its plan on
that calendar (:meth:`~app.services.pay_calendar.PayCalendar.require_period`), whose owner
holds the paychecks the card was created against.

**It takes the read pass its route builds** (task#4583): a card's items
and true-ups are the fold's that pass memoizes, so the Statements and every
balance of the card on one render read one fold.  A card's fold is read card by
card, so the read's statements grow by one fold per card; every other kind of
record is loaded owner-wide, as above.
"""

from collections.abc import Collection, Iterable
from datetime import date
from decimal import Decimal

from app.enums import CardItemKindEnum, LedgerAccountClassEnum
from app.extensions import db
from app.models.account import Account
from app.services import balance_at
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
    is_revolving,
)
from app.services.card_item import item_category_id
from app.services.cash_ledger import (
    CashLedgerWalk,
    OwnerCashRecords,
    owner_cash_records,
)
from app.services.loan_ledger import walk_loan_ledgers

from ._account_anchors import account_correction_lines
from ._account_walk import account_corrections
from ._chart import category_key, chart_record_type, linked_key
from ._line import LedgerLine, booking_lines
from ._loan_corrections import loan_correction_lines
from ._movements import booked_legs, purchase_target


def worked_out_lines(ctx: "balance_at.BalanceContext") -> list[LedgerLine]:
    """Return every line of the pass's owner's ledger in its scenario, worked out.

    The movement lines first, ascending by movement id, then each account's
    lines, ascending by account id: a card's items on their dates, its own
    redemptions and its interest, then its corrections in its walk's order.  Every account the
    owner holds is walked, archived ones included: an archived account's
    corrections still stand, as the stored ledger's writers' account set kept them
    (``account_posting_service._sync._non_loan_accounts_id_query``, until
    task#3133 deleted it).

    The owner's accounts are loaded once, up front, and held for the read:
    each movement's account (its cash line's key) and each walked account
    is one of them, so neither costs a statement of its own -- a movement's
    account is the owner's by ``fk_financial_event_sides_account``.  The
    owner's cash records are loaded once too
    (:func:`app.services.cash_ledger.owner_cash_records`): the movements the
    lines are booked from, and each non-loan account's walk built from the
    same movements; and so are the loans'
    (:func:`app.services.loan_ledger.walk_loan_ledgers`), the loans' terms
    in one statement by their ids.  A card's books are its fold's, off the pass
    (:func:`_account_lines`).

    **A card's plan items dated after the pass's day are lines too**
    (ruling#4580): the ledger holds a card's item on its date whatever the day, and
    a reader stating what has happened stops at its own day
    (:func:`app.services.ledger_report_service._attribution.read_statement_ledger`).
    So, over records dated by the pass's day, no line dated by it depends on that day.
    One after it may, where the card works it out from what is still to come: a
    redemption that a purchase nobody has seen post brings, which earns no earlier than
    the pass's tomorrow, and the interest of a close such a purchase, or a payment the
    plan lands no earlier than tomorrow, falls before.

    **A line of ``$0.00`` is dropped here, and nowhere else**: an opening or
    true-up the records already explain, an all-principal payment's split, a
    movement under a parent that contributes to no balance and a card's item
    worth nothing each book ``$0.00``, and no rule leaves one out itself.

    Args:
        ctx: The read pass its route built, pinning the owner and the scenario
            read.

    Returns:
        The :class:`LedgerLine` list, no line of ``$0.00`` in it; empty for an
        owner with no records.

    Raises:
        BaselineMissingError: The pass holds no scenario (from
            :attr:`~app.services.balance_at.BalanceContext.scenario_id`).
        ValueError: An account whose projection kind has no true-up counter
            rule (:func:`._chart.anchor_correction_counter_kind`).
    """
    scenario_id = ctx.scenario_id
    accounts = (
        db.session.query(Account)
        .filter(Account.user_id == ctx.user_id)
        .order_by(Account.id)
        .all()
    )
    cash = owner_cash_records(ctx.user_id, scenario_id, [
        account for account in accounts if not _is_loan(account)
    ])
    loan_walks = walk_loan_ledgers(
        [account.id for account in accounts if _is_loan(account)], scenario_id,
    )
    lines = _movement_lines(cash, ctx)
    for account in accounts:
        if _is_loan(account):
            # A loan's opening, true-ups and payment splits come off its loan
            # walk; a loan with no terms walks to nothing, so it books nothing.
            lines.extend(loan_correction_lines(loan_walks[account.id], account, ctx))
        else:
            lines.extend(_account_lines(account, cash.walks[account.id], ctx))
    return [line for line in lines if line.amount != 0]


def accounts_hold_lines(
    accounts: Iterable[Account], ctx: "balance_at.BalanceContext",
) -> bool:
    """Return whether any of *accounts* holds a line of the pass's owner's ledger.

    The one question the re-type refusal asks (ruling#2785, task#2778),
    at both of its doors: a line is an account's when its key names the account
    as its record (:func:`._chart.chart_record_type`), which is the account's own
    line, its correction counters and a loan's components, and never a category
    or an owner bucket.  A line is worked out from the records as they stand,
    so a settle and its revert leave an account holding none, and a card holding
    only an unmarked bill holds that bill's line (task#4583), dated before
    or after the pass's day (ruling#4580).

    The ledger is read once, by the one read the statements fold
    (:func:`worked_out_lines`), in the pass's scenario.  It read every scenario
    of the owner until task#4583, and only a baseline exists: the app
    writes no other (``baseline_service``, ``registration_service``), and
    production held none on 2026-12-20; what another scenario means is R8's.
    A line's key decides, never its paycheck, so an owner with no money moved and no
    card is asked for no pay calendar (finding#2875).

    Args:
        accounts: The accounts to ask about, each the pass's owner's, with
            ``account_type`` loaded.
        ctx: The read pass the route built.

    Returns:
        ``True`` when one of them holds a line; ``False`` for an empty
        *accounts*.

    Raises:
        ValueError: An account another owner holds: its lines are in its own
            owner's ledger, which this pass does not read.
    """
    account_ids = set()
    for account in accounts:
        if account.user_id != ctx.user_id:
            raise ValueError(
                f"account {account.id} is user {account.user_id}'s, and the "
                f"read pass is user {ctx.user_id}'s: an account's lines are "
                f"read in its own owner's ledger"
            )
        account_ids.add(account.id)
    if not account_ids:
        return False
    return any(
        chart_record_type(line.key) is Account
        and line.key.record_id in account_ids
        for line in worked_out_lines(ctx)
    )


def _is_loan(account: Account) -> bool:
    """Return whether *account* walks as a loan rather than on its records.

    :func:`app.services.account_projection.classify_account`'s answer, the
    predicate the read splits the owner's accounts by: an amortizing account
    is a loan.

    Args:
        account: The account, with ``account_type`` loaded.

    Returns:
        ``True`` for an amortizing account.
    """
    return classify_account(account) is AccountProjectionKind.AMORTIZING


def _movement_lines(
    cash: OwnerCashRecords, ctx: "balance_at.BalanceContext",
) -> list[LedgerLine]:
    """Return each movement's two lines, by the movement rule.

    All the money the bank took through the owner's accounts in the scenario
    (:attr:`app.services.cash_ledger.OwnerCashRecords.moved`), booked as
    :func:`._movements.purchase_target`'s two legs in the paycheck it counts in,
    on the day its account counts it from, so the ledger's account line steps with the
    balance (:meth:`~app.services.cash_ledger.CashLedgerWalk.counted_from`,
    step#6768).  Money through a loan has no such rule and is on its bank day: a loan's
    typed balances are its loan walk's.  Which movements the ledger holds and what each
    is worth are the reader's answers (:mod:`app.services.money_moved`).

    Args:
        cash: The owner's records: every share, each with a bank day, ascending by
            side, and the walk of each account that is no loan.
        ctx: The read pass, asked for its calendar only where money moved: an owner
            with no pay schedule has no paycheck, and so no money recorded.

    Returns:
        Two lines per share, in that order.
    """
    lines = []
    for share in cash.moved:
        walk = cash.walks.get(share.side.account_id)
        lines.extend(booking_lines(
            purchase_target(share),
            budgeted_period_id=share.counted_in(ctx.calendar()).period_id,
            entry_date=(
                share.side.bank_day.civil if walk is None
                else walk.counted_from(share.side)
            ),
        ))
    return lines


def _account_lines(
    account: Account, walk: CashLedgerWalk, ctx: "balance_at.BalanceContext",
) -> list[LedgerLine]:
    """Return a non-loan account's own lines: what a card counts, then its corrections.

    **Its corrections are measured as its balance is** (task#4583,
    ruling#4578).  A card counts some of its plan from each item's own date, marked
    or not (ruling#2926), and redeems its cash back by itself and is charged interest
    with nothing recorded (task#6167, step#1247), so its books hold those and its true-ups
    are measured with them in, all but a purchase nobody has seen post, which
    counts on top (ruling#5060): all come off the card's fold on the pass
    (:func:`app.services.balance_at.card_books`), never a second replay.  Every
    other account's books are its records, so its true-ups are the replay over
    its walk, which no plan joins (:func:`app.services.balance_at.assertion_corrections`
    as no card's), the replay its fold runs: none on checking, where a typed balance
    is a check and books nothing (step#1226).  Which accounts count an item from
    its date is :func:`app.services.account_projection.is_revolving`'s answer,
    the predicate the fold's plan load asks (``balance_at._cash_plan``); asked
    here so an account with no such item costs no fold.

    Worked: a Visa opening Jan 2 at $0.00, $800.00 of groceries on it Jan 3 and
    never marked, trued up to $800.00 owed on Jan 20.  The bill books Visa
    -$800.00 against Groceries on Jan 3, and the true-up, measured from -$800.00,
    books $0.00.  Measured over the records alone it was -$800.00 against the
    Visa's opening equity on Jan 20, and nothing on Jan 3.

    Args:
        account: The non-loan account, with ``account_type`` loaded.
        walk: Its walk from the owner's one load
            (:attr:`app.services.cash_ledger.OwnerCashRecords.walks`), whose
            stored opening opens its books.
        ctx: The read pass.

    Returns:
        The account's lines: its items on their dates, its redemptions, its interest,
        then its corrections.

    Raises:
        ValueError: If the counter dispatch has no rule for the account's
            projection kind (:func:`._account_anchors.account_correction_lines`).
    """
    if not is_revolving(account):
        return account_correction_lines(
            account,
            account_corrections(walk, balance_at.assertion_corrections(walk, None)),
        )
    books = balance_at.card_books(account, ctx)
    return [
        *_card_item_lines(account, books.on_their_dates, ctx),
        *_card_redemption_lines(account, books.redemptions),
        *_card_interest_lines(account, books.charges),
        *account_correction_lines(
            account, account_corrections(walk, books.corrections),
        ),
    ]


def _card_item_lines(
    card: Account, items: "Iterable[balance_at.OwnDatedItem]",
    ctx: "balance_at.BalanceContext",
) -> list[LedgerLine]:
    """Return the two lines each item a card counts from its date books.

    Each item's price on the card's line and its negative on the counter its
    movement takes once recorded (:func:`._movements.booked_legs`): a bill's
    category, a payment into the card's Transfers in transit (checking's leg
    stays planned, so the transit line holds the payment until it settles), a
    purchase in flight its envelope's category.  On the item's own day, in the
    paycheck it counts in (:meth:`app.services.balance_at.OwnDatedItem.counted_in`).

    Args:
        card: The card, whose line each item's price is booked on.
        items: Its items on their dates
            (:attr:`app.services.balance_at.CardBooks.on_their_dates`).
        ctx: The read pass.

    Returns:
        Two lines per item.
    """
    return [
        line
        for item in items
        for line in booking_lines(
            booked_legs(card, item.booked_under, item.net),
            budgeted_period_id=item.counted_in(ctx.calendar()).period_id,
            entry_date=item.day,
        )
    ]


def _card_redemption_lines(
    card: Account, redemptions: "Collection[balance_at.AutomaticRedemption]",
) -> list[LedgerLine]:
    """Return the two lines each redemption the card makes by itself books (task#6167).

    ``+amount`` on the card's own line, which owes that much less, and ``-amount``
    on the category of the card's Cash back item in the Expense class: a rebate and
    never income (ruling#5373), the line a recorded redemption, a purchase below zero
    under that item, books it on.  Uncategorized before the card has the item, and
    while the owner has picked no category for it (ruling#5812).  $25.00 redeemed is
    $25.00 less owed and $25.00 less spent.

    Args:
        card: The card, whose line each is booked on.
        redemptions: Its automatic redemptions no record shows
            (:attr:`app.services.balance_at.CardBooks.redemptions`).

    Returns:
        Two lines per redemption, on its own day, naming no paycheck.  The item is
        read once, and only where there is a redemption.
    """
    if not redemptions:
        return []
    category_id = item_category_id(card, CardItemKindEnum.CASH_BACK)
    return _unrecorded_lines(card, category_id, [
        (redemption.on, redemption.amount) for redemption in redemptions
    ])


def _card_interest_lines(
    card: Account, charges: "Iterable[balance_at.InterestCharge]",
) -> list[LedgerLine]:
    """Return the two lines the interest worked out for each close books (step#1247).

    ``-amount`` on the card's own line, which owes that much more, and ``+amount`` on
    the category of the card's Interest item, the line a recorded charge under that item
    books it on.  Uncategorized before the card has the item, and while the owner has
    picked no category for it.  $19.94 charged Feb 5 is $19.94 more owed and $19.94 more
    spent, on Feb 5.

    Args:
        card: The card, whose line each is booked on.
        charges: Its closes' interest (:attr:`app.services.balance_at.CardBooks.charges`).

    Returns:
        Two lines per charge, on its closing day, naming no paycheck.  The item is
        read once, and only where there is a charge.
    """
    charged = [(charge.on, -charge.amount) for charge in charges]
    if not charged:
        return []
    category_id = item_category_id(card, CardItemKindEnum.INTEREST)
    return _unrecorded_lines(card, category_id, charged)


def _unrecorded_lines(
    card: Account, category_id: "int | None", moves: "Iterable[tuple[date, Decimal]]",
) -> list[LedgerLine]:
    """Return the two lines each of *moves*, money no record of the card shows, books.

    Args:
        card: The card, whose line each is booked on.
        category_id: The category its counter books on in the Expense class;
            ``None`` for Uncategorized.
        moves: Each one's day and amount, into the card positive.

    Returns:
        Two lines per move, on its day, naming no paycheck.
    """
    card_key = linked_key(card)
    counter = category_key(category_id, LedgerAccountClassEnum.EXPENSE)
    return [
        line
        for day, amount in moves
        for line in booking_lines(
            {card_key: amount, counter: -amount},
            budgeted_period_id=None,
            entry_date=day,
        )
    ]
