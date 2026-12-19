"""The ledger worked out from the records: every line, for one owner and scenario.

The read X-ew's first leaf built (plan step plan#2513, plan task plan#2526):
for one owner and one scenario, every line the stored journal held a net for,
worked out from today's records by the very rules the stored ledger's writers
posted from -- built BESIDE the store, proven equal to it to the cent by the
parity test (plan#2527) and the production run (plan#2528), and the one read
X-ew's second leaf (plan#2515) moved every report onto before plan task
plan#3133 deleted the writers.  Three kinds of line:

* **the movement lines**: each dated, non-card movement under a contributing
  parent books its cash leg on the account its money moved through and its
  counter leg on its parent's category line or the owner's Transfers in
  transit (:func:`._movements.purchase_target`), budgeted in its PARENT's
  paycheck on its own bank day -- the owner's budgeting choice, which ruling
  pay_calendar:R-PC53 measured off its date 105 times;
* **the account corrections**: each non-loan account's opening and true-ups
  from the one records walk (:func:`._account_walk.account_corrections`,
  :func:`._account_anchors.account_correction_lines`), naming no paycheck:
  a reader windowing by paycheck files each by its day on the paychecks the
  owner has when it asks (ruling plan#2519, :meth:`LedgerLine.filed_period_id`);
* **the loan lines**: each loan's opening, true-ups and settled payment
  splits off its one walk (:func:`._loan_corrections.loan_correction_lines`).

**It issues no write of its own and creates no row of any table**: every
line names its chart account by a :class:`~._chart.ChartKey` (ruling
plan#2518), never by a stored chart row.  **Its queries read the caller's pending rows as
flushed**: its first query autoflushes whatever the session holds pending,
as every query in the session does, so a balance check or a movement a
write has staged is read rather than missed -- which is why the read leaves
autoflush on, and why "it flushes nothing" is true only of a clean session.
A loan's terms are read by the loans' ids for the same reason, never off
``Account.loan_params`` as the session loaded it: terms written by their
``account_id`` after that load were missed until finding plan#2691 moved the
read (:func:`app.services.loan_ledger.walk_loan_ledgers`).

**The records are read owner-wide, each kind once** (finding plan#2147's
requirement, ruling plan#2136; ruling plan#2623):
:func:`app.services.cash_ledger.owner_cash_records` loads the owner's
movements under the fold's own clause set, and every non-loan account's
opening and assertions, in four statements whatever the number of accounts
or movements, and hands back each account's walk built from its own slice --
so a movement's lines and its account's walk read it once.  Each walk is
then framed and booked in memory (:func:`._account_walk.account_corrections`).
Every loan is walked from one load too
(:func:`app.services.loan_ledger.walk_loan_ledgers`, plan task plan#2649):
its terms, statements, rate history, escrow lines and settled payments
each loaded once for all of the owner's loans.  So the read's statements do not grow with
the number of accounts, loans or movements: they depend only on which kinds of
record the owner holds (an escrow line's versions, a settled payment's
paychecks, a $0.00 close's records are each one statement when any exists).

**It asks no pay calendar** (finding plan#2875): a line carries the paycheck
its record names, a movement's parent's or a loan payment's, and an opening
or true-up names none.  Filing that kind by its day is the concern of a reader
that windows by paycheck (:meth:`LedgerLine.filed_period_id`), so a reader
that asks a line's key, day and amount alone (the balance sheet, the re-type
refusal's :func:`accounts_hold_lines`) answers for an owner whose calendar
could file nothing.
"""

from collections.abc import Iterable

from app.extensions import db
from app.models.account import Account
from app.models.scenario import Scenario
from app.models.transaction_entry import TransactionEntry
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)
from app.services.cash_ledger import owner_cash_records
from app.services.loan_ledger import LoanLedgerWalk, walk_loan_ledgers
from app.services.transfer_legs import PlanItem

from ._account_anchors import account_correction_lines
from ._account_walk import AccountAnchorCorrection, account_corrections
from ._chart import chart_record_type
from ._line import LedgerLine, booking_lines
from ._loan_corrections import loan_correction_lines
from ._movements import purchase_target


def worked_out_lines(owner_id: int, scenario_id: int) -> list[LedgerLine]:
    """Return every line of *owner_id*'s ledger in *scenario_id*, worked out.

    The movement lines first, ascending by movement id, then each account's
    correction lines, ascending by account id and in its walk's order.
    Every account the owner holds is walked, archived ones included: an
    archived account's corrections still stand, as the stored ledger's
    writers' account set kept them
    (``account_posting_service._sync._non_loan_accounts_id_query``, until
    plan task plan#3133 deleted it).

    The owner's accounts are loaded once, up front, and held for the read:
    each movement's account (its cash line's key) and each walked account
    is one of them, so neither costs a statement of its own -- a movement's
    account is the owner's by ``fk_transaction_entries_owner_account``.  The
    owner's cash records are loaded once too
    (:func:`app.services.cash_ledger.owner_cash_records`): the movements the
    lines are booked from, and each non-loan account's walk built from the
    same movements; and so are the loans'
    (:func:`app.services.loan_ledger.walk_loan_ledgers`), the loans' terms
    in one statement by their ids.

    **A line of ``$0.00`` is dropped here, and nowhere else**: an opening or
    true-up the records already explain, an all-principal payment's split and
    a movement under a parent that contributes to no balance each book
    ``$0.00``, and no rule leaves one out itself.

    **It asks no pay calendar** (finding plan#2875): an opening or true-up
    names no paycheck (:attr:`LedgerLine.budgeted_period_id`), so an owner
    holding a correction and no pay schedule, which
    :func:`~app.services.pay_calendar.calendar_for` refuses, reads its
    ledger.  It took a calendar SOURCE from plan task plan#2771 until then,
    asked only when a correction was to be filed.

    Args:
        owner_id: The owner whose ledger to read.
        scenario_id: The budget scenario to read it in.

    Returns:
        The :class:`LedgerLine` list, no line of ``$0.00`` in it; empty for an
        owner with no records.

    Raises:
        ValueError: An account whose projection kind has no true-up counter
            rule (:func:`._chart.anchor_correction_counter_kind`).
    """
    accounts = (
        db.session.query(Account)
        .filter(Account.user_id == owner_id)
        .order_by(Account.id)
        .all()
    )
    cash = owner_cash_records(owner_id, scenario_id, [
        account for account in accounts if not _is_loan(account)
    ])
    loan_walks = walk_loan_ledgers(
        [account.id for account in accounts if _is_loan(account)], scenario_id,
    )
    corrections = {
        account_id: account_corrections(walk)
        for account_id, walk in cash.walks.items()
    }
    lines = _movement_lines(cash.movements)
    for account in accounts:
        lines.extend(_correction_lines(account, corrections, loan_walks))
    return [line for line in lines if line.amount != 0]


def accounts_hold_lines(accounts: Iterable[Account]) -> bool:
    """Return whether any of *accounts* holds a line, in any scenario of its owner.

    The one question the re-type refusal asks (ruling plan#2785, task plan#2778),
    at both of its doors: a line is an account's when its key names the account
    as its record (:func:`._chart.chart_record_type`), which is the account's own
    line, its correction counters and a loan's components, and never a category
    or an owner bucket.  A line is worked out from the records as they stand,
    so a settle and its revert leave an account holding none.

    Each owner's ledger is read once per scenario, by the one read the statements
    fold (:func:`worked_out_lines`).  A line's key decides, never its paycheck,
    so it asks no pay calendar (finding plan#2875): it refused an owner holding
    a correction and no pay schedule until then.

    Args:
        accounts: The accounts to ask about, with ``account_type`` loaded.

    Returns:
        ``True`` when one of them holds a line in any scenario of its owner;
        ``False`` for an empty *accounts*.
    """
    account_ids_by_owner: dict[int, set[int]] = {}
    for account in accounts:
        account_ids_by_owner.setdefault(account.user_id, set()).add(account.id)
    return any(
        _holds_a_line_on(owner_id, account_ids)
        for owner_id, account_ids in account_ids_by_owner.items()
    )


def _holds_a_line_on(owner_id: int, account_ids: set[int]) -> bool:
    """Return whether *owner_id*'s ledger holds a line on one of *account_ids*.

    Args:
        owner_id: The owner, whose every scenario is read.
        account_ids: The owner's accounts to ask about.

    Returns:
        ``True`` at the first line found on one of them.
    """
    scenario_ids = db.session.query(Scenario.id).filter_by(user_id=owner_id).all()
    return any(
        chart_record_type(line.key) is Account
        and line.key.record_id in account_ids
        for (scenario_id,) in scenario_ids
        for line in worked_out_lines(owner_id, scenario_id)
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
    movements: list[tuple[TransactionEntry, PlanItem]],
) -> list[LedgerLine]:
    """Return each movement's two lines, by the movement rule.

    Every dated movement the owner holds in the scenario
    (:attr:`app.services.cash_ledger.OwnerCashRecords.movements`), booked as
    :func:`._movements.purchase_target`'s two legs in its parent's paycheck
    on its own bank day.  Which movements the ledger holds is the loader's
    answer, and what each is worth the leg's: a second statement of both here,
    ``purchase_posts``, was deleted at plan task plan#4780 (finding
    plan#3294).

    Args:
        movements: The owner's dated movements, each with its parent, in
            movement-id order.

    Returns:
        Two lines per movement, in movement-id order.
    """
    return [
        line
        for entry, parent in movements
        for line in booking_lines(
            purchase_target(entry, parent),
            budgeted_period_id=parent.pay_period_id,
            entry_date=entry.settled_on,
        )
    ]


def _correction_lines(
    account: Account,
    corrections: dict[int, list[AccountAnchorCorrection]],
    loan_walks: dict[int, LoanLedgerWalk],
) -> list[LedgerLine]:
    """Return one account's correction lines, by the walk its kind takes.

    An amortizing account is a loan, whose opening, true-ups and payment
    splits come off its loan walk (*loan_walks*); every other account's
    opening and true-ups are framed off its records walk (*corrections*),
    each walk built by the owner's one load of its kind.  The dispatch is
    :func:`_is_loan`'s, the one the read chose each map's accounts by (the
    stored ledger's two writers split their account sets by it until plan
    task plan#3133 deleted them).  A loan with no terms walks to nothing, so
    it books nothing.

    Args:
        account: The account, with ``account_type`` loaded.
        corrections: Each non-loan account's corrections, by account id,
            framed off its walk
            (:attr:`app.services.cash_ledger.OwnerCashRecords.walks`,
            :func:`._account_walk.account_corrections`).
        loan_walks: Each loan's walk, by account id
            (:func:`app.services.loan_ledger.walk_loan_ledgers`).

    Returns:
        The account's correction lines, in its walk's order.
    """
    if _is_loan(account):
        return loan_correction_lines(loan_walks[account.id], account)
    return account_correction_lines(account, corrections[account.id])
