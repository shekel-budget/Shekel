"""
Shekel Budget App -- Recurring route package: the one act that adds an item

:func:`add_item` takes a new recurring item, how it repeats and what it costs, and saves all
of it with the rows that follow, or none.  Two doors call it, each with the item it has read
off its own form: the recurring form
(:func:`~app.routes.templates.crud.create_template`) and the form that sets money aside for
one-time expenses (:func:`~app.routes.templates.unplanned.set_up_unplanned`, step#6129).

A name its owner has already is asked about, the item's rows written
(:func:`~app.routes.templates._join.settle_the_name`, step#6532).

Route-tier: its refusals ``flash`` and redirect.
"""

from flask import Response, flash
from flask.typing import ResponseReturnValue

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.routes._recurrence_form_helpers import author_recurrence_for_create
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._join import settle_the_name
from app.services import (
    recurrence_engine,
    template_amount_service,
    unplanned_expense,
)
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.recurrence import RecurrenceSpec, RowsComeOn


def add_item(
    template: TransactionTemplate, spec: RecurrenceSpec, amount: str, *,
    ctx: BalanceContext, redirect: RedirectTarget,
) -> ResponseReturnValue | None:
    """Save *template*, how it repeats, its first price and the rows they make.

    Args:
        template: The item, not yet added.  Its fields have passed its door's checks.
        spec: How it repeats.
        amount: The price its series opens at.
        ctx: The request's one read pass.
        redirect: Where a refusal sends the owner: the form it was stated on.

    Returns:
        ``None`` once it is committed; otherwise what to answer with, nothing saved: the
        refusal, its reason flashed, or the page that asks about the name.
    """
    db.session.add(template)
    db.session.flush()

    # **The definition comes FIRST and the rule is authored onto it** (plan
    # step R-F6).  A recurrence rule carries its owner's FK now, so it cannot
    # be written before there is an owner -- which is the same fact that makes
    # the orphan finding **F-6** measured inexpressible.  The order reversed
    # here; nothing else about the create did.
    rule = author_recurrence_for_create(
        spec, template, redirect=redirect, calendar=ctx.calendar(),
    )
    if isinstance(rule, Response):
        return rule

    # What the money set aside for one-time expenses may be, asked of the item
    # as it would be saved, its schedule with it.  Any other item may be anything.
    refusal = unplanned_expense.refusal_of(template)
    if refusal is not None:
        db.session.rollback()
        flash(refusal, "danger")
        return redirect.to_response()

    # State the first price, which opens the definition's series (plan step
    # X-au-a).  The series is the only thing that prices this definition's
    # rows -- generation writes no figure since plan step X-au-e, and plan step
    # X-bp dropped the ``default_amount`` copy (rulings **R-IY**, **R-BAL16**)
    # -- so a template whose series never opened generates rows
    # ``_stated_amount`` REFUSES.  It carries no date, so it prices the rows a
    # template created today generates into historical pay periods too.
    template_amount_service.open_series(template, amount)

    # Auto-generate transactions from the rule into future periods.
    if ctx.scenario is not None:
        recurrence_engine.generate_for_template(
            template,
            # The day typed, which a bill on a card is dated from
            # (ruling#4837); the rule may hold the payday hosting it instead.
            GenerationSchedule.for_pass(ctx, comes_on=RowsComeOn(spec.stated_day)),
            ctx.scenario_id,
        )

    asked = settle_the_name(template)
    if asked is not None:
        return asked
    db.session.commit()
    return None


__all__ = ["add_item"]
