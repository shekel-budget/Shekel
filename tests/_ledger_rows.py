"""The ledger's side of a match: a transaction, a purchase under one, and an asserted balance.

``seed_user`` creates an account, a scenario and categories and **no transaction at all** -- a
fact this suite has paid for once, when a test compared ``[] == []`` and reported it as proof
that nothing moved.  So a case about a match builds its own rows, with these.

**A row a case needs PAID is paid through the app** (:func:`tests._events.paid`, step#6466), by
the settle the accept door calls too.  Until that step it was written bare, so that a broken
settle could not also break the fixture that would have caught it.  What stands in for that is
the check ``paid`` makes with its own SQL: a payment that is not the day, the amount or the
account asked for fails there, in the fixture.

A row of a DEFINITION is the recurrence engine's (plan step balance:X-cf,
:func:`tests._test_helpers.generate_row_of`), because a hand-built
``Transaction(template_id=...)`` was a row the application cannot produce -- undated, owning a
figure with ``is_override=False``.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transaction_template import TransactionTemplate
from app.utils.kinds_of_day import MovedOn
from tests._events import bought, paid
from tests._test_helpers import (
    an_entered_day,
    generate_row_of,
    make_every_period_rule,
    one_off_row_of,
    state_template_price,
    leftover_answer_for,
)


def the_bank_day(day: date | None, basis=None) -> MovedOn | None:
    """Return the bank's day a hand-built candidate row carries, ``None`` for no day.

    Args:
        day: The civil day the bank took the money, or ``None`` for money it has not
            taken.
        basis: How the day is known; ``None`` for one the owner typed.
    """
    if day is None:
        return None
    return MovedOn(day, an_entered_day(day).basis if basis is None else basis)


def a_transaction(
    seed_user,
    *,
    name="Electricity",
    amount="180.00",
    income=False,
    settled_on=None,
    status=StatusEnum.PROJECTED,
    is_envelope=False,
    period=None,
    category=None,
    template=True,
    account=None,
):
    """Stage and return one transaction on the seeded checking account.

    Args:
        seed_user: The seeded user bundle.
        name: The row's name; also its template's, so each call is distinct.
        amount: Its estimated amount, as a string.
        income: Whether it is an income row (positive into the account).
        settled_on: The day the owner said a paid row's money moved: Paid or Received is
            pressed for it through the app's door (:func:`tests._events.paid`, step#6466), at
            the planned amount.  A row the bank showed is :func:`tests._events.shown`'s, and
            one ticked against a balance :func:`tests._events.in_balance`'s.
        status: Its status.  A paid row states its *settled_on* too.
        is_envelope: Whether it tracks purchases.
        period: The pay period to file it under; the bootstrap one by default.
        category: The category it files under; Groceries by default.
        template: Whether a recurring definition owns it.  ``True`` states
            the definition's price and cadence and lets the ENGINE write its
            row in *period* (plan step balance:X-cf), so the row is derived
            and *amount* is what its series answers.  ``False`` builds
            an AD-HOC row (``template_id`` NULL), which is what
            ``_create._create_envelope`` produces and therefore the only shape
            a NEW-ENVELOPE merchant answer converges onto -- naming a template
            is a different answer with its own resolution.
        account: The account to file it on; the seeded checking one by default.
            **A case needs this where the ACCOUNT is the variable** rather than
            the row -- an account whose books open INSIDE the pay calendar is
            a shape the seeded one cannot be restated into, so a destination on
            it has to be built here.  ``_filing_and_the_pass.py``'s ``a_scope``
            and ``tests/_statement_rows.py``'s ``an_import`` already take the same
            parameter for the same reason.

    Returns:
        The staged :class:`~app.models.transaction.Transaction`.
    """
    type_id = ref_cache.txn_type_id(
        TxnTypeEnum.INCOME if income else TxnTypeEnum.EXPENSE,
    )
    account_id = (account or seed_user["account"]).id
    category_id = (category or seed_user["categories"]["Groceries"]).id
    if template:
        definition = TransactionTemplate(
            user_id=seed_user["user"].id,
            newest_account_id=account_id,
            category_id=category_id,
            transaction_type_id=type_id,
            name=name,
            leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
        )
        db.session.add(definition)
        db.session.flush()
        state_template_price(definition, Decimal(amount))
        # The definition first, then the cadence onto it (plan step R-F6).
        make_every_period_rule(definition)
        txn = generate_row_of(
            definition, period or seed_user["bootstrap_period"],
        )
    else:
        # A ONE-OFF through the producer (plan step balance:X-bi-7c): a
        # rule-less definition plus its placed row, priced at *amount* and
        # dated on the paycheck's start.  This built a link-less row owning its
        # figure until that step -- the shape the cutover (X-bi-7d) deletes.
        txn = one_off_row_of(
            period or seed_user["bootstrap_period"], name=name, amount=amount,
            user_id=seed_user["user"].id, account_id=account_id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=type_id, category_id=category_id,
            is_envelope=is_envelope,
        )
    if settled_on is None:
        txn.status_id = ref_cache.status_id(status)
        db.session.flush()
        assert not txn.status.is_settled, f"say the day {name!r} was paid"
        return txn
    paid(txn, on=settled_on)
    assert txn.status_id == ref_cache.status_id(status), (
        f"the app settles {name!r} to {txn.status.name}, not {status}"
    )
    return txn


def an_unpriced_bill(seed_user, account, *, period=None, name="Never Stated"):
    """Stage a bill nothing can price: its definition states no amount.

    Amount rule 3 prices a recurring row off its definition, so this one is
    refused by the amount model and counted rather than offered.

    Args:
        seed_user: The seeded user bundle.
        account: The account it is planned on.
        period: The pay period it is budgeted in; the bootstrap one by default.
        name: The bill's name, and its definition's.

    Returns:
        The generated :class:`~app.models.transaction.Transaction`.
    """
    template = TransactionTemplate(
        user_id=seed_user["user"].id, newest_account_id=account.id,
        category_id=seed_user["categories"]["Rent"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        leftover_answer_id=leftover_answer_for(),
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    make_every_period_rule(template)
    return generate_row_of(template, period or seed_user["bootstrap_period"])


def a_purchase(
    seed_user, parent, *, amount="25.00", description="Kroger",
    purchased_on=None, settled_on=None, account=None,
):
    """Stage and return one purchase under *parent*.

    Args:
        seed_user: The seeded user bundle.
        parent: The envelope transaction it belongs to.
        amount: Its amount, as a string.
        description: What it is called.
        purchased_on: The day it was made.
        settled_on: The day the owner said the bank took it, or ``None``.  One the bank
            showed is :func:`tests._events.shown`'s, and one ticked against a balance
            :func:`tests._events.in_balance`'s.
        account: The account it was paid from; its envelope's by default.

    Returns:
        The purchase, as the :class:`~tests._events.Event` it is when this
        returns: a case reads it again after an act, with
        ``event(purchase.ref)``.
    """
    return bought(
        parent, Decimal(amount), purchased_on or seed_user["bootstrap_period"].start_date,
        bank_day=settled_on, description=description, account=account,
    )


def an_assertion(
    seed_user, *, observed_on=None, balance="1000.00", account=None,
):
    """Stage and return one asserted balance, for a row to be RECONCILED to.

    **What the reconcile panel's tick points a row at**, and the thing that
    makes a settle day a BOUND rather than an observation
    (:attr:`~app.services.statement_match.CandidateRow.expected_window`).  A
    fixture cannot fake the link with a bare integer: the database holds it to
    ``account_anchor_history (account_id, id)``, so the assertion has to exist.

    Args:
        seed_user: The seeded user bundle.
        observed_on: The civil day this balance is asserted FOR -- the day the
            panel stamps onto every row ticked against it.  The bootstrap
            period's start by default.
        balance: The asserted figure, as a string.  Nothing here reads it; it
            is stated because the column is NOT NULL.
        account: The account it is asserted for; the seeded checking one by
            default.

    Returns:
        The staged :class:`~app.models.account.AccountAnchorHistory`.
    """
    row = AccountAnchorHistory(
        account_id=(account or seed_user["account"]).id,
        anchor_balance=Decimal(balance),
        observed_on=observed_on or seed_user["bootstrap_period"].start_date,
    )
    db.session.add(row)
    db.session.flush()
    return row
