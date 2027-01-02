"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_integration/test_posting_ledger_cash_reconciliation.py``, moved verbatim by
``tools/split``.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal

from app.enums import LedgerAccountClassEnum, LedgerAccountKindEnum
from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.models.ref import AccountType
from app.models.scenario import Scenario
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.ledger_lines import category_key, transit_key
# The two families' kind tables are the chart's own, package-private since
# task#3155 deleted their public sets (the stored chart's writer filed the
# two under different columns); a family filter reads them by name so the fact
# keeps one spelling.
from app.services.ledger_lines._chart import _ACCOUNT_COUNTER_KINDS
from app.services import cash_ledger
from tests._events import events_of
from tests._ledger_reads import account_net, scenario_lines, trial_balance
from tests._records_oracle import counted_moves, paid_transfers_effect


# ---------------------------------------------------------------------------
# Independent source queries (test-authored, NOT the service helpers)
# ---------------------------------------------------------------------------
#
# The ledger side of this oracle is the worked-out read (``tests/_ledger_reads.py``,
# step#2913).  The source side below re-derives each account's effect
# from the plans and what each one moved, by the tests' own reader
# (``tests/_events/``), and both are also pinned to hand-computed
# literals.  (The source side necessarily restates the one correct definition of a
# family's cash effect -- its dated movements, plan step
# ``balance:X-bi-4a`` -- so the hand-computed literals, not these queries, are what
# make the oracle non-tautological; this layer adds the whole-owner sweep the
# literals cannot.)


def _opening_anchor(account_id: int) -> Decimal:
    """Return an account's anchor balance -- its posted opening's target.

    The Step-5 opening correction drives the linked ledger to exactly the
    account's asserted anchor (every account in this suite carries only its
    origination assertion, and every settle is stamped at server-now, after
    it), so the absolute reconciliation is ``linked ledger == anchor +
    settled source effect``.
    """
    # The account's asserted balance, read from the assertion itself: ruling
    # R-EH deleted the ``accounts.current_anchor_balance`` column this queried,
    # which was a copy of the same row.
    return cash_ledger.resolve_anchor(
        db.session.get(Account, account_id),
    ).balance


def _independent_movement_effect(account_id: int, scenario_id: int) -> Decimal:
    """Sum an account's payments and posted purchases (independent query).

    The non-transfer half of the balance-side truth since plan step
    ``balance:X-bi-4a`` (ruling **R-BAL80**): a plan row posts nothing of its
    own, so every cash leg the ledger holds for an ordinary transaction's
    family is its payment's or a purchase's.  Over every transaction in
    *scenario_id*, sum what its money moved ON THIS ACCOUNT (the account the
    money moved through, ruling **R-BAL75**), signed by the plan's type,
    whatever the plan's STATE, cancelled and deleted included (step#6230): a
    posted purchase under an open envelope and a paid bill's payment are one
    kind of fact.  Asserting it equal to the worked-out read reconciles what
    the read books against the source of truth.

    **It replaced two helpers** that between them spelled the pre-4a rule --
    ``effective - Sigma(credit)`` over SETTLED rows, plus the purchases posted
    under UNSETTLED parents -- an oracle that would have stayed green had the
    ledger regressed to booking the row's own leg beside its movement.

    Restated by the tests' own reader (:func:`tests._records_oracle.counted_moves`)
    rather than shared with ``cash_ledger``'s one movement scope or
    ``cash_ledger.movement_cash_leg``: an oracle that imported the rule it
    grades could not grade it.
    """
    return sum(
        (
            cash
            for txn in db.session.query(Transaction).filter_by(scenario_id=scenario_id)
            for moved_through, _day, cash in counted_moves(txn)
            if moved_through == account_id
        ),
        Decimal("0"),
    )


def _independent_combined_source_effect(
    account_id: int, scenario_id: int
) -> Decimal:
    """Sum an account's combined settled transfer + transaction source effect.

    The full balance-side truth a linked account's ledger must equal in Step 3:
    each Paid transfer's side AND every payment and posted purchase of an ordinary
    transaction, both
    signed debit-positive (plan step ``balance:X-bi-4a``, ruling **R-BAL80**).
    The independent restatement of ``settled_transfer_effect +
    posted_purchase_effect``.
    """
    return (
        paid_transfers_effect(account_id, scenario_id)
        + _independent_movement_effect(account_id, scenario_id)
    )


def _signed_cash_effect(txn: Transaction) -> Decimal:
    """Return a transaction family's signed, debit-positive cash effect.

    The per-row independent computation used by the per-counter sweep: the
    sum of the row's payment and posted purchases, signed ``+`` for income / ``-``
    for an expense, whatever the row's state --
    a plan row posts nothing of its own since plan step ``balance:X-bi-4a``
    (ruling **R-BAL80**), so its family's whole effect is theirs, and
    what became of the plan changes none of it (step#6230).
    (It was ``settled_contribution - Sigma(credit)``
    for a settled row through ``X-bi-3e``.)  Independent of ``ledger_lines``
    and ``cash_ledger`` (it calls neither producer); the counter leg the
    ledger should hold for
    *txn* is the negation of this.
    """
    return sum((cash for _account, _day, cash in counted_moves(txn)), Decimal("0"))


# ---------------------------------------------------------------------------
# Sweep assertions (production-wide, run after each scenario's mutations)
# ---------------------------------------------------------------------------


def _assert_linked_accounts_reconcile(scenario_id: int) -> None:
    """Assert every non-loan account's own line reconciles ABSOLUTELY in *scenario_id*.

    For each of the scenario owner's non-loan real accounts, its worked-out net
    equals the account's opening anchor plus the independent combined (transfer +
    transaction) source effect (every settle in this suite is stamped at
    server-now, after the origination assertion).  Amortizing loans are excluded
    -- their absolute invariant couples on the amortization split and is the loan
    oracle's job.  Holds over every such account, not only the ones a given test
    hand-computes.
    """
    owner_id = db.session.get(Scenario, scenario_id).user_id
    account_ids = [
        account_id for (account_id,) in (
            db.session.query(Account.id)
            .join(AccountType, Account.account_type_id == AccountType.id)
            .filter(
                AccountType.has_amortization.is_(False),
                Account.user_id == owner_id,
            )
        )
    ]
    # Every owner here holds at least the seeded Checking, so an empty result
    # means the query silently found nothing and the loop below would pass
    # vacuously -- assert non-empty so the sweep cannot be a no-op.
    assert account_ids, (
        "no non-loan accounts to reconcile -- the linked sweep would be vacuous "
        "(expected at least the Checking account)"
    )
    for account_id in account_ids:
        ledger = account_net(db.session, account_id, scenario_id)
        effect = _independent_combined_source_effect(account_id, scenario_id)
        opening = _opening_anchor(account_id)
        assert ledger == opening + effect, (
            f"account {account_id}: ledger {ledger} != "
            f"opening {opening} + combined source effect {effect} in "
            f"scenario {scenario_id}"
        )


def _paid_in(owner_id: int, day: date) -> int:
    """Return the paycheck money paid or bought on *day* counts in (ruling#7992, ruling#8016).

    The last of the owner's that had begun by then, else their first, read off the stored
    paydays and not by the app's calendar.  No case here holds a salary's pay, which counts in
    the paycheck it is for.
    """
    paydays = db.session.query(PayPeriod.start_date, PayPeriod.id).filter_by(
        user_id=owner_id,
    ).order_by(PayPeriod.start_date).all()
    begun = [period_id for payday, period_id in paydays if payday <= day]
    return begun[-1] if begun else paydays[0].id


def _expected_counter_lines(scenario_id: int) -> Counter:
    """Return the counter line each piece of money moved in *scenario_id* must book.

    Test-authored from what moved, one for each payment, posted purchase and side
    of a transfer, as ``(chart key, paycheck, day, amount)``.  Money under a plan
    row counters on the key the
    row's CURRENT category and type give, the Uncategorized bucket for a row with
    none; a transfer's side counters on Transfers in
    transit and nowhere else -- a transfer between the
    owner's own accounts is neither income nor expense, so a category counter
    would be the very mis-post ruling R-BAL45 rejected.  Each is in the paycheck it was
    paid in (:func:`_paid_in`), and is the negation of
    the signed cash, dated the day it counts from.
    """
    expected = Counter()
    for txn in db.session.query(Transaction).filter_by(scenario_id=scenario_id):
        ledger_class = (
            LedgerAccountClassEnum.INCOME if txn.is_income
            else LedgerAccountClassEnum.EXPENSE
        )
        for moved in events_of(txn):
            if moved.counted_on is not None:
                expected[(
                    category_key(txn.category_id, ledger_class),
                    _paid_in(txn.user_id, moved.happened_on), moved.counted_on,
                    -moved.amount if txn.is_income else moved.amount,
                )] += 1
    for transfer in db.session.query(Transfer).filter_by(scenario_id=scenario_id):
        for moved in events_of(transfer):
            left, reached = moved.sides
            paid_in = _paid_in(transfer.user_id, moved.happened_on)
            for side, counter in ((left, moved.amount), (reached, -moved.amount)):
                expected[(transit_key(), paid_in, side.bank_day.day, counter)] += 1
    return expected


def _assert_counter_accounts_reconcile(scenario_id: int) -> None:
    """Assert the COUNTER lines are exactly the ones the scenario's movements owe.

    A counter line is one on a key with no real account's own money behind it: a
    category, the Uncategorized bucket, Transfers in transit.  Every one the read
    books is matched to the movement that owes it
    (:func:`_expected_counter_lines`) by key, paycheck, day and amount, as a
    multiset, so a same-class miscategorization (a $50 Groceries expense whose
    counter line landed on Rent: same class, same magnitude) is caught and not
    just a wrong amount, and so is a line no movement owes or one a movement is
    missing.  Across a settled pair the two sides' transit lines cancel, which the
    trial balance reads as transit at zero.

    A correction books on an account's own counters, which this skips, or on a
    loan's components, and no case here holds a loan with terms.
    """
    booked = Counter(
        (line.key, line.budgeted_period_id, line.entry_date, line.amount)
        for line in scenario_lines(db.session, scenario_id)
        if line.key.kind is not LedgerAccountKindEnum.LINKED
        and line.key.kind not in _ACCOUNT_COUNTER_KINDS
    )
    expected = _expected_counter_lines(scenario_id)
    assert booked == expected, (
        f"scenario {scenario_id}: counter lines no movement owes "
        f"{dict(booked - expected)}; owed and not booked {dict(expected - booked)}"
    )


def _assert_full_reconciliation(scenario_id: int) -> None:
    """Assert the whole ledger reconciles: linked, counter and trial balance.

    The production-wide sweep a case runs after its mutations; not every
    case runs it (measured 2026-11-02: 13 of the 16 cash cases do).  Linked and
    counter reconciliation are scenario-scoped over the worked-out read; the trial
    balance is its whole-ledger self-check.
    """
    _assert_linked_accounts_reconcile(scenario_id)
    _assert_counter_accounts_reconcile(scenario_id)
    assert trial_balance(db.session) == Decimal("0")
