"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_cash_amounts.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum, TxnTypeEnum
from app.models.amount_ownership import AmountOwnership
from app.models.salary_profile import SalaryProfile
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.money_moved import on_its_way
from app.services.cash_ledger._amounts import _entry_aware_amount
from tests._cards import add_card
from tests._events import bought
from tests._test_helpers import create_envelope_txn, planted_basis


# The four days these tests turn on, named for the fact each one is.  They are
# DISTINCT on purpose: a purchase made, taken by the bank a day later, and read
# on a statement two days after that is the ordinary debit-card shape, and
# collapsing them onto one date would hide which comparison the rule makes.
_PURCHASED_ON = date(2026, 1, 20)


_POSTED_ON = date(2026, 1, 21)


# The day a statement was read.  It is SCENERY since plan step X-f3b (ruling
# **R-FM**) and kept for exactly that reason: the reservation no longer asks
# which statement showed a purchase, so a day that once decided which bucket a
# debit fell in now decides nothing here, and
# `test_the_accounts_assertion_history_is_not_an_input` is the control that
# says so.  Which statement CLEARED a movement is the walk's question, and a
# PURCHASE's own link is graded there rather than here:
# `test_cash_walk/test_the_clearing_and_order.py`'s
# `TestARecordedClearingFactMayNotMoveALineAcrossAStatement
# ::test_a_purchase_carries_its_own_link_not_its_parents` on the read side, and
# `test_ledger_lines/test_an_accounts_corrections/test_the_walk.py`'s
# `TestTheAccountWalk::test_a_purchases_clearing_link_is_read_off_the_purchase`
# on the account walk.  Both were ADDED at this step: the class existed for
# transactions only, and citing it for purchases before that was an invented
# citation an adversarial review caught.
_STATEMENT_DAY = date(2026, 1, 22)


def _basis(*rows, overrides=None):
    """The :class:`AmountBasis` a producer would hand these rows.

    ``overrides`` is planted on the live DERIVATIONS
    (:class:`~tests._test_helpers.PlantedPricing`) rather than into a
    ``{transaction_id: Decimal}`` map the basis carries: plan step X-au-c2b
    made a basis hold the derivations themselves, keyed on an owner and a
    scenario rather than on a row set.  Since plan step **X-au-d** the salary
    derivation is what amount RULE 2 asks directly, rather than what a
    read-time repair indexed, so a planted answer is graded through the
    resolver and not through an override seam laid over it.

    **It was a ``ProjectedBasis`` carrying the account's clearing rule beside
    this until plan step X-f3b** (ruling **R-FM**), because the reservation
    asked which statement had cleared a purchase.  It asks the purchase now, so
    the wrapper and its second field went with the question.
    """
    return planted_basis(*rows, overrides=overrides)


_POSTED_AFTER_THE_STATEMENT = date(2026, 1, 23)


def _envelope(db_session, seed_user, period, estimated, entries=()):
    """Build a Projected envelope expense carrying *entries*, and return it.

    The shared setup for the reservation tests.  Each moved test built ~50
    lines of template + transaction + entry construction inline and then
    re-queried with ``selectinload``; the re-query is not reproduced because
    the rule under test reads ``txn.entries`` through the relationship
    descriptor, which resolves either way -- a property
    ``test_the_reservation.py``'s :class:`TestTheEntriesRelationshipIsNotASeam`
    pins explicitly rather
    than leaving it implied in 18 setups.

    Args:
        db_session: The test ``db.session``.
        seed_user: The ``seed_user`` fixture dict.
        period: The :class:`~app.models.pay_period.PayPeriod` to place it in.
        estimated: The envelope's budgeted amount, as a string.
        entries: An iterable of ``(amount, on_card, settled_on)`` triples --
            a string amount, whether it was bought ON a card (one card, added
            for the envelope, holds every such purchase; the old CC flag stood
            for it until step#1034's task#5586), and the day the bank was seen
            to take the money (or ``None`` for a purchase not yet seen on a
            statement).
            The third element was a BOOL until plan step S1-c, which is the
            whole finding: a flag claimed a purchase was inside the anchor
            without saying which day made it so, while a date can be compared
            against the day the balance was actually read.  Passing the day at
            the call site is what makes each test's bucket readable there
            instead of in this helper.

    Returns:
        The flushed :class:`~app.models.transaction.Transaction`.
    """
    txn = create_envelope_txn(
        seed_user, db_session, period, "Groceries", Decimal(estimated),
    )
    card = add_card(seed_user) if any(on_card for _, on_card, _ in entries) else None
    for amount, on_card, settled_on in entries:
        bought(
            txn, Decimal(amount), _PURCHASED_ON,
            account=card if on_card else None, bank_day=settled_on,
        )
    db_session.commit()
    return txn


def _in_flight(txn):
    """Return what the IN-FLIGHT tier holds for *txn*'s un-dated purchases.

    Ruling **R-BAL77** (plan step ``balance:X-bi-4a``) split the three-bucket
    reservation in two: :func:`_entry_aware_amount` holds the envelope's
    UNSPENT budget and the plan's in-flight tier holds each un-dated purchase
    on *txn*'s account (one on a card is the card's) at its own figure,
    ``-amount`` under an expense.  The cases that
    read it through :func:`_held_back`, in ``test_the_reservation.py`` and
    ``test_the_posting_day.py``, assert both halves and their sum, which is
    the figure each asserted of
    the one function through ``X-bi-3e``.
    """
    return sum(
        (
            -share.amount
            for share in on_its_way(txn.account_id, txn.scenario_id)
            if share.plan is txn
        ),
        Decimal("0"),
    )


def _held_back(txn):
    """Return ``(unspent budget, in flight, their sum)`` for *txn*."""
    unspent = _entry_aware_amount(txn, _basis(txn))
    in_flight = _in_flight(txn)
    return unspent, in_flight, unspent + in_flight


def _unsaved_row(
    txn_id=None, effective_amount="77.00", *,
    salary_shaped=False, pay_period_id=None,
):
    """A real :class:`~app.models.transaction.Transaction`, never added to a session.

    **It was ``_FakeRow``, a non-ORM stand-in, until step#4093**, and the
    reason it is a mapped row now is the amount model's own loader: a set
    door asks SQLAlchemy's record of what is loaded before it prices
    (``cash_ledger._input_graph._inputs_missing``), and a plain object has
    no such record.  An UNSAVED row is the honest shape of what the stand-in
    modelled -- a row whose every input is in memory -- because a row with no
    identity is one the loader never re-selects, what it holds here is
    unsaved too, and its relationships read back what was set on them with
    no session behind them.

    **A salary-shaped row is DECLARED derived since plan step X-au-d**, which
    is not a convenience: that step is what made "the salary profile prices
    this row" and "this row stores no figure" the same fact, so a row that
    was salary-shaped AND owned a figure would be a state the amount model
    cannot be in.  It is an income row on an unsaved definition an ACTIVE
    unsaved profile names (``template_amount_service
    .is_salary_linked_template`` reads the profile through the
    relationship), in the PROJECTED status the salary half's own gate asks
    for, keyed ``(txn_id, pay_period_id)`` the way the salary derivation is, and
    due on a day given it, since its *pay_period_id* names no stored paycheck to
    take one from and every row a definition prices has a day.
    Every other row OWNS what it holds, is an expense, and carries no status; its
    unsaved definition is asked only whether one-time expenses come out of it, which
    every row's is.

    The scenario is ``0`` on both sides, matching ``planted_basis``'s default:
    a mismatch is what ``_resolve_transaction_amount`` refuses (plan step
    X-au-c2b).  ``status`` is ``None`` on every row: since plan step X-au-c3
    every valuation asks the status COLUMN whether a row is worth what it
    RECORDED or what it PLANS, and an absent status relationship is the
    contributing default (``balance_predicates.status_contributes_to_balance``).

    Args:
        txn_id: The row's id.
        effective_amount: The figure an OWN row states, as a string.
        salary_shaped: Build the declared paycheck instead.
        pay_period_id: The paycheck the row sits in.

    Returns:
        The unsaved row.
    """
    template = TransactionTemplate(id=txn_id, takes_one_time_expenses=False)
    if not salary_shaped:
        return Transaction(
            id=txn_id,
            scenario_id=0,
            pay_period_id=pay_period_id,
            template=template,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            is_deleted=False,
            amount_ownership=AmountOwnership.own(Decimal(effective_amount)),
        )
    SalaryProfile(template=template, is_active=True)
    return Transaction(
        id=txn_id,
        scenario_id=0,
        pay_period_id=pay_period_id,
        stated_due_date=_PURCHASED_ON,
        template_id=txn_id,
        template=template,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        is_deleted=False,
        amount_ownership=AmountOwnership.derived(
            ref_cache.amount_source_id(AmountSourceEnum.TEMPLATE),
        ),
    )
