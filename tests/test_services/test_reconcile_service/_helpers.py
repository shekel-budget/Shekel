"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_reconcile_service.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.models.transaction_template import TransactionTemplate
from app.services import reconcile_service
from tests._events import bought, event
from tests._reconcile_ticks import OBSERVED_ON, panel_typed_for
from tests._test_helpers import leftover_answer_for, outstanding_set_of
from tests._test_helpers import (
    figure_source_columns,
    generate_row_of,
    make_cadence_rule,
    make_expense_template,
    make_income_template,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY


def _make_entry(transaction, amount="50.00", description="Kroger",
                purchased_on=date(2026, 1, 5), account=None):
    """Record a purchase and return it.

    *account* is the account the purchase's money moved through (plan step
    ``credit_card:CC-5-2``); the row's own when omitted, which is every case but
    the card swipe.
    """
    return bought(
        transaction, Decimal(amount), purchased_on, account=account, description=description,
    )


def _numbered_purchase(transaction, entry_id, amount, purchased_on):
    """Write a purchase under the id a case chooses, which no door of the app does.

    For the cases that store two purchases of one day in the opposite order to their
    ids, so that a list in id order is one the code sorted.
    """
    entry = TransactionEntry(
        **figure_source_columns(),
        id=entry_id,
        transaction_id=transaction.id,
        account_id=transaction.account_id,
        owner_id=transaction.user_id,
        user_id=transaction.user_id,
        amount=Decimal(amount),
        description="Kroger",
        purchased_on=purchased_on,
    )
    db.session.add(entry)
    db.session.flush()
    return event(entry.id)


_BEFORE_THE_STATEMENT = date(2026, 1, 5)


_AFTER_THE_STATEMENT = date(2026, 1, 12)


def _offered_purchase_ids(statement):
    """Return the ids of the purchases *statement*'s list offers a tick for."""
    return [
        purchase.entry_id
        for group in outstanding_set_of(statement).groups
        for purchase in group.purchases
    ]


def _outstanding_debit(txn, amount="50.00", purchased_on=_BEFORE_THE_STATEMENT):
    """Record one debit purchase with NO recorded posting day."""
    return _make_entry(txn, amount=amount, purchased_on=purchased_on)


def _transaction_arm_bill(seed_user, period, *, name="Electricity", amount="180.00",
                          fires_on_day=None, income=False):
    """Create a projected NON-envelope row -- a bill, or a deposit.

    The engine's own row of a priced definition (:func:`generate_row_of`,
    plan step balance:X-cf).  A bill that names no day of the month
    repeats every paycheck and is dated on the paycheck's own start;
    one that names *fires_on_day* is a MONTHLY bill on that day, which
    is how a row comes to be due on the 8th or the 14th -- the engine
    dates it there (``compute_due_date``), and it lands in *period*
    because that paycheck covers the day.

    Args:
        seed_user: The seeded owner bundle.
        period: The paycheck the row is funded in.  For a monthly bill
            it must be the one covering the day it fires on.
        name: The definition's name.
        amount: Its stated price.
        fires_on_day: The day of the month a monthly bill falls due, or
            ``None`` for an every-paycheck one.
        income: Build a deposit rather than a bill.
    """
    builder = make_income_template if income else make_expense_template
    if fires_on_day is None:
        template = builder(
            db.session, seed_user, amount=amount,
            name=name, category_key="Groceries",
        )
    else:
        type_id = ref_cache.txn_type_id(
            TxnTypeEnum.INCOME if income else TxnTypeEnum.EXPENSE,
        )
        template = TransactionTemplate(
            user_id=seed_user["user"].id,
            newest_account_id=seed_user["account"].id,
            category_id=seed_user["categories"]["Groceries"].id,
            transaction_type_id=type_id,
            name=name,
            leftover_answer_id=leftover_answer_for(),
        )
        db.session.add(template)
        db.session.flush()
        state_template_price(template, Decimal(amount))
        make_cadence_rule(template, MONTHLY, fires_on_day=fires_on_day)
    return generate_row_of(template, period)


def _transaction_arm_offered(seed_user, observed_on=OBSERVED_ON):
    """Return ``{offer key: offer}`` for the seed user's account (a row's id, a leg's pair)."""
    return {
        group.settle.key: group.settle
        for group in outstanding_set_of(
            panel_typed_for(seed_user, observed_on=observed_on),
        ).groups
        if group.settle is not None
    }


def _transaction_arm_settle(seed_user, ids, corrections=None,
                            observed_on=OBSERVED_ON, transfer_ids=(),
                            transfer_corrections=None):
    """Run the WRITE UNION against the seed user's own account.

    It was ``record_settled_transactions`` until plan step X-f2-c3, which
    made the two source-row arms one writer parameterised by an ``Arm``
    (finding **N-225**) -- so there is no per-arm entry point left to call
    and the union is the door.  *ids* are the rows' ticks and
    *transfer_ids* the transfers' -- each arm's own form field since leaf
    ``balance:X-bi-6-4c-2`` (ruling **R-BAL145**), re-scoped by that arm.

    Commits, as the panel's route does after the writer returns: the writer
    leaves the session boundary to its caller, so a case that re-read the
    rows without a commit would read what a flush happened to have sent.
    """
    landed = reconcile_service.record_reconciliation(
        panel_typed_for(seed_user, observed_on=observed_on),
        reconcile_service.Ticks(
            entry_ids=set(),
            transaction_ids=set(ids),
            corrections=corrections or {},
            transfer_ids=set(transfer_ids),
            transfer_corrections=transfer_corrections or {},
        ),
    )
    db.session.commit()
    return landed
