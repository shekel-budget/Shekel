"""Envelopes Carry Forward moves: an item whose rows hold purchases, its answer changed from a
paycheck on, the button pressed, and what a carry leaves on both rows.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.services import carry_forward_service
from app.services.balance_at import BalanceContext
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.row_valuation import settled_figure
from tests._events import bought
from tests._test_helpers import (
    clear_the_schedule,
    generate_row_of,
    make_cadence_rule,
    make_expense_template,
    repriced_by_the_owner,
    resolved_amount,
)
from tests.oracles.recurrence_baseline import ANNUAL


def envelope_item(
    seed_user, *, name="Spending Money",
    amount="100.00", category_key="Groceries",
):
    """Create a PRICED, every-paycheck envelope definition.

    The shared builder (:func:`make_expense_template`), so the definition is
    one the engine can generate from and its rows are the engine's own
    (:func:`generate_row_of`, plan step balance:X-cf-3b).  It took a
    ``with_rule=False`` switch until that step; the "missing target
    canonical" cases then CLEARED the rule after generating the source, and
    since plan step balance:X-bi-7a that no longer reaches the rollover at
    all -- a rule-less definition's row is a one-off and moves whole
    (``Transaction.recurs`` gates the envelope branch) -- so those cases
    re-author the cadence to one that RECURS but fires in no seed paycheck
    (:func:`repeats_in_no_seeded_paycheck`).
    """
    return make_expense_template(
        db.session, seed_user, amount=amount,
        name=name, category_key=category_key, is_envelope=True,
    )


def repeats_in_no_seeded_paycheck(template):
    """Re-author *template*'s cadence to a June-15 ANNUAL rule, and flush.

    The Father's Day shape: the definition RECURS, so its rows take the
    envelope rollover, and against a schedule that runs January to May the
    engine places nothing in any seed paycheck -- so the CREATE branch of
    ``_classify_leftover_target`` is the only one reachable.  Cleared as
    the app leaves a definition with no schedule (``clear_the_schedule``:
    the rule deleted, no row holding a place), then re-authored, the idiom
    ``TestACarriedForwardLeftoverRowIsDated`` uses.
    """
    clear_the_schedule(template)
    make_cadence_rule(template, ANNUAL, fires_on_day=15, fires_in_month=6)
    db.session.refresh(template)


def purchase_on_jan_5(txn, amount, *, description="Test purchase", account=None):
    """Record a purchase on *txn* and return it.

    *account* is the account the purchase's money moved on, the row's
    when ``None``; a card puts it on the card.
    """
    return bought(
        txn, Decimal(amount), date(2026, 1, 5), account=account, description=description,
    )


def spend_on_payday(row, amount):
    """Record a purchase of *amount* under *row* on its payday, committed."""
    bought(row, Decimal(amount), row.payday)
    db.session.commit()


def answer_from(template, answer, period):
    """Change what *template*'s item does from *period*'s paycheck on, flushed."""
    save_answer(template, AnswerSave(
        answer_id=ref_cache.leftover_answer_id(answer),
        type_id=template.transaction_type_id, payday=period.start_date,
    ))
    db.session.flush()


def gas_turned_bill(seed_user, envelopes, bill_from, *, account=None):
    """Return an $80.00 "Gas" with a row in each of *envelopes*, a bill from *bill_from*.

    On checking, or on *account*.
    """
    template = make_expense_template(
        db.session, seed_user, name="Gas", amount="80.00",
        category_key="Groceries", is_envelope=True, account=account,
    )
    rows = [generate_row_of(template, period) for period in envelopes]
    answer_from(template, LeftoverAnswerEnum.UNPAID_UNTIL_PAID, bill_from)
    db.session.commit()
    return template, rows


def carry_arguments(seed_user, source, target):
    """Return the arguments both of Carry Forward's entry points take."""
    return (
        (source.id, target.id, seed_user["scenario"].id),
        {"balance_ctx": BalanceContext.build(seed_user["user"].id)},
    )


def press_carry_forward(seed_user, source, target):
    """Press Carry Forward from *source* to *target*, committed; the count it answers."""
    args, kwargs = carry_arguments(seed_user, source, target)
    count = carry_forward_service.carry_forward_unpaid(*args, **kwargs)
    db.session.commit()
    db.session.expire_all()
    return count


def envelope_carried(seed_user, seed_periods, *purchases, budget="157.60"):
    """Return ``(source, target)``: an envelope of *budget* carried onto a `$100.00` one.

    The card's own case by default: `$157.60` with nothing spent rolls onto the
    next paycheck's `$100.00`, which is then worth `$257.60`.
    """
    template = envelope_item(seed_user)
    source = generate_row_of(template, seed_periods[0])
    target = generate_row_of(template, seed_periods[1])
    repriced_by_the_owner(source, budget)
    for amount in purchases:
        purchase_on_jan_5(source, amount)
    db.session.commit()
    press_carry_forward(seed_user, seed_periods[0], seed_periods[1])
    return source, target


def assert_rolled_into(target, total, *sources, own=None):
    """Assert *target* is worth *total*, and that *sources* are why.

    The state a carry leaves (plan step balance:X-ax, ruling#3973), whole:
    the total the owner is shown, the figure the target holds of its OWN, and
    the link from each source.  The three are asserted together because a total
    alone cannot tell the link from the fold it replaced.

    Args:
        target: The row the carry landed in.
        total: What it must be worth, carried money included (a string).
        sources: Every row that must be linked into it, and no other may be.
        own: ``None`` for a topped-up or generated target, which still takes
            its definition's price: no figure stored, no override flag.  A
            string for a row the carry CREATED, which holds that figure as its
            own and carries the flag.
    """
    assert resolved_amount(target) == Decimal(total)
    assert {row.id for row in target.carried_from} == {row.id for row in sources}
    if own is None:
        assert target.estimated_amount is None
        assert target.is_override is False
    else:
        assert target.estimated_amount == Decimal(own)
        assert target.is_override is True


def assert_closed_carrying_nothing(row, spent):
    """Assert *row* is Paid at *spent* and names no row its money went into."""
    assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
    assert settled_figure(row) == Decimal(spent)
    assert row.rolled_into_id is None
