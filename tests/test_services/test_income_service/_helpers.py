"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_income_service.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.ref import TransactionType
from app.services.pay_calendar import calendar_for
from app.services import income_service, salary_row_pricing
from tests._events import paid
from tests._test_helpers import generate_row_of, one_off_row_of, repriced_by_the_owner


# Hand-computed expected values (derived in the package's docstring, ``__init__.py``).
_RAISE_APPLIED_GROSS = Decimal("4120.00")  # the 4,000.00 entry x 1.03


_NO_RAISE_GROSS = Decimal("4000.00")  # the entry: $104,000 a year / 26


#: Inside seed_periods period 6, 03-27, the first paycheck whose pay period
#: (03-08..03-21) opens after the March 1 raise: period 5, 03-13, pays
#: 02-22..03-07 and so half of it (ruling#3089, task#3100).
_AS_OF_AFTER_RAISE = date(2026, 3, 29)


_AS_OF_BEFORE_RAISE = date(2026, 1, 5)  # inside seed_periods period 0


def _make_txn(
    seed_user, period, *, template=None, type_name="Income",
    received=False, owned_amount=None,
):
    """Create a single Transaction in ``period`` for the producer tests.

    Two arms, decided by whether a definition is named (plan step
    balance:X-cf):

    * **A row of a DEFINITION** (*template* given) is the ENGINE's row of it
      in *period* (:func:`generate_row_of`): derived, dated, answering an
      occurrence, Projected.  *type_name* is not read -- the row's type is
      its definition's.  *status_name* other than Projected is then laid on
      bare, and *owned_amount* makes it the OWNER's re-priced row through the
      re-price door's two acts (``state_own_amount`` and ``is_override``).
    * **A ONE-OFF** (no *template*) is placed through the producer
      (:func:`one_off_row_of`, plan step balance:X-bi-7c): a rule-less
      definition of its own priced at *owned_amount*, which it must state,
      and the row derived from it -- the shape the grid writes for a one-off.

    ``derived`` was a switch here until X-cf-3: with the engine writing the
    row there is no other shape a non-overridden salary row can have, so the
    flag named the only state and went.

    Args:
        seed_user: The seeded owner bundle.
        period: The pay period the row is funded in.
        template: The definition whose row is wanted, or ``None``.
        type_name: The one-off's transaction type.
        received: Whether Received is pressed on the definition's row.
        owned_amount: The figure, as a string.  On a definition's row it is
            what a human re-priced it to (the row then OWNS it); on a one-off
            it is what its own definition is priced at, and is required.

    Returns:
        The flushed :class:`~app.models.transaction.Transaction`.

    Raises:
        ValueError: A one-off with no *owned_amount*: its definition is
            priced at something, and this helper will not guess what.
    """
    if template is not None:
        txn = generate_row_of(template, period)
        if owned_amount is not None:
            repriced_by_the_owner(txn, owned_amount)
        if received:
            paid(txn)
        db.session.flush()
        return txn
    if owned_amount is None:
        raise ValueError("a one-off's definition is priced; pass owned_amount")
    txn_type = (
        db.session.query(TransactionType).filter_by(name=type_name).one()
    )
    category = next(iter(seed_user["categories"].values()))
    txn = one_off_row_of(
        period,
        name="producer-test txn",
        amount=Decimal(owned_amount),
        user_id=period.user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=txn_type.id,
        category_id=category.id,
    )
    db.session.flush()
    return txn


def _net_of(txn, pricing):
    """What *pricing* answers for the row *txn*: rule 2's two steps, its paycheck then its net."""
    return salary_row_pricing.salary_net_on(
        txn.template_id, pricing.saved_paycheck(txn.pay_period_id), pricing,
        is_income=txn.is_income,
    )


def _net_map(user_id, scenario_id, rows):
    """What the salary derivation answers for each of *rows*, where it answers.

    Plan step X-au-c2b split the producer into an owner-scoped DERIVATION
    (:func:`salary_row_pricing.salary_pricing`) and a per-row lookup
    (:func:`salary_row_pricing.salary_net_on`), so the map these tests grade is
    something a caller builds rather than something the producer returns.

    **It was ``_live_net_map`` and asked the READ-TIME REPAIR until plan step
    X-au-d**, which deleted that repair: a salary row is DECLARED derived and
    stores no figure, so there is nothing for a repair to supersede and
    ``salary_net_on`` is the one producer.  The difference is not cosmetic --
    the repair filtered to Projected non-overridden rows and the PRICING rule
    filters on neither (finding **N-262**), which is what
    ``test_the_salary_net.TestSalaryNetOn`` now grades.
    """
    pricing = salary_row_pricing.salary_pricing(
        scenario_id, income_service.derived_paycheck_pricing(user_id),
    )
    answers = {}
    for txn in rows:
        net = _net_of(txn, pricing)
        if net is not None:
            answers[txn.id] = net
    return answers


def _derived(user_id):
    """The owner's saved schedule AS THE PAYCHECK ENGINE takes it.

    That engine moved onto :class:`~app.services.pay_calendar.DerivedPeriod`
    at pay-calendar plan step C2-f2d-3, and ``income_service`` derives this
    same window internally -- so the oracles that read it are handed the shape the
    producer under test uses, while the ORM rows beside them stay for the
    fixtures that WRITE a ``pay_period_id``.
    """
    return calendar_for(user_id).saved()
