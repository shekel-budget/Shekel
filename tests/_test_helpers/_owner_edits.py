"""An owner's edits through the app's doors: a row or transfer re-priced, a row moved or deleted,
a definition's schedule cleared, and a definition firing twice in one paycheck.
"""

from datetime import date as _real_date
from decimal import Decimal

from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.transaction import Transaction
from app.models.transfer_template import TransferTemplate
from app.routes._recurrence_form_helpers import _clear_recurrence_rule
from app.services import transfer_service
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import accounts_of
from app.services.deleted_month_return import bring_back, months_to_bring_back
from app.services.deleted_occurrences import leave_the_line
from app.services.line_places import dates_of_the_deleted
from app.services.line_start import begin_the_line
from app.services.one_off import amounts_planned_last
from app.services.template_amount_service import amount_versions
from app.services.transfer_service import undate_transfers_of_a_stopped_repeat
from app.utils.dates import display_today

from tests._cadences import MONTHLY

from ._rows import generate_row_of
from ._prices_and_rules import (
    bare_expense_template,
    make_cadence_rule,
    resolved_amount,
    state_template_price,
)
from ._templates import make_expense_template
from ._calendar import rebuild_calendar


def repriced_by_the_owner(row, figure):
    """Re-price *row* the way the edit door does, and hand it back.

    **The OWNER's row, stated once** (plan step balance:X-cf-3b, ruling
    R-BAL17): a fixture wanting a row a human re-priced takes the engine's
    row (:func:`generate_row_of`) and performs the two acts
    ``routes/transactions/mutations`` performs on a typed figure -- the
    figure through ``amount_ownership.state_own_amount``, which stores it and
    releases the relation that priced the row in one attribute, and
    ``is_override = True`` beside it, because the row is the owner's now
    rather than the rule's.  The pair was spelled at every site that wanted
    it before this helper, which is rule 14's tell; a site that performs one
    act without the other builds a row the write doors cannot produce.

    Args:
        row: The flushed :class:`~app.models.transaction.Transaction`, the
            engine's.
        figure: The figure the owner typed (str or Decimal-coercible).

    Returns:
        *row*, flushed, owning *figure*.
    """
    state_own_amount(row, Decimal(str(figure)))
    row.is_override = True
    db.session.flush()
    return row


def transfer_repriced_by_the_owner(xfer, figure):
    """Re-price the transfer *xfer* the way the transfer edit door does.

    :func:`repriced_by_the_owner` one table over (plan step balance:X-ch,
    ruling R-BAL17 on the twin), through the twin table's own door: every
    write of a transfer goes through ``transfer_service``, so the two acts
    ``routes/transfers/mutations`` performs on a typed figure for a recurring
    transfer go through ``transfer_service.update_transfer``: the figure as
    OWNERSHIP, and ``is_override=True`` beside it because the transfer is
    the owner's now rather than the rule's.  The PLANNED figure lives on the
    transfer alone, and both legs are drawn off it: it lived on THREE rows
    -- the parent and its two shadow legs, which that door moved together
    -- until plan step ``balance:X-bi-6-4d-2`` made a transfer one row.

    Args:
        xfer: The flushed :class:`~app.models.transfer.Transfer`, the
            engine's (:func:`generate_transfer_of`).
        figure: The figure the owner typed (str or Decimal-coercible).

    Returns:
        *xfer*, flushed, owning *figure*.
    """
    transfer_service.update_transfer(
        xfer.id, xfer.user_id,
        amount_ownership=AmountOwnership.own(Decimal(str(figure))),
        is_override=True,
    )
    return xfer


def moved_by_the_owner(row, *, into):
    """Move *row* into the paycheck *into* the way the move door does.

    The other of the edit door's two acts on a row of a definition (plan
    step balance:X-cf-3b): the period, and ``is_override = True`` beside it
    -- a moved row is the owner's, and the flag is what keeps the maintain
    pass and the generate pass off it.  The row keeps the occurrence it was
    generated for; it is one of the two ways the
    application puts an override beside a canonical, the other being
    carry-forward.  A fixture wanting "an override sibling in paycheck N"
    generates the definition's row in ANOTHER paycheck and moves it here.

    Args:
        row: The flushed :class:`~app.models.transaction.Transaction`, the
            engine's.
        into: The :class:`~app.models.pay_period.PayPeriod` the owner moved
            it into.

    Returns:
        *row*, flushed, in *into*.
    """
    row.pay_period_id = into.id
    row.is_override = True
    db.session.flush()
    return row


def an_archived_occurrence(db_session, owner, period, **definition):
    """*owner*'s every-period expense, ARCHIVED, its row in *period* hidden with it.

    The one hidden row there is (step#5217): an archive hides the item's unpaid rows
    (``routes/templates/crud._soft_delete_projected_rows``), and a month its owner deletes has no
    row.  Its name reaches only a requester who may reach the row (ruling **R-CC104**).

    Args:
        db_session: The test's SQLAlchemy session; committed.
        owner: The owning user's fixture dict (``seed_user``'s shape).
        period: The owner's :class:`~app.models.pay_period.PayPeriod` the row
            is generated in.
        **definition: Keywords for :func:`make_expense_template` (``name``,
            ``amount``, ``category_key``, ``companion_visible``, ...).

    Returns:
        The hidden :class:`~app.models.transaction.Transaction`, committed.
    """
    template = make_expense_template(db_session, owner, **definition)
    row = generate_row_of(template, period)
    template.archive(display_today())
    row.is_deleted = True
    db_session.commit()
    return row


def months_deleted(definition):
    """``[(place, date)]`` of the months its owner deleted from *definition* (step#5217).

    Each is known by one of the two and the other is ``None``: its place in the item's line, or
    its date where the line has no place for it
    (:class:`~app.models.deleted_occurrence.DeletedOccurrence`).
    """
    return sorted(
        (
            (month.place_in_line, month.occurs_on)
            for month in definition.deleted_occurrences
        ),
        key=lambda month: (month[0] is None, month),
    )


def months_offered(definition):
    """``{date: the record's id}`` of the months of *definition* that can be brought back."""
    db.session.expire_all()
    return {
        month.placement.occurrence: month.id
        for month in months_to_bring_back(
            definition, BalanceContext.build(definition.user_id),
        )
    }


def month_brought_back(definition, day):
    """Bring back the month on *day* its owner deleted from *definition*, which must be offered."""
    bring_back(
        definition, months_offered(definition)[day], BalanceContext.build(definition.user_id),
    )
    db.session.commit()
    db.session.expire_all()


def clear_the_schedule(template):
    """Clear *template*'s schedule, leaving its rows as the app leaves them: none holds a place.

    **A definition with no schedule holds no place** (step#5216, decided on
    its card in "What a row with no place answers, and a cleared schedule's
    rows"), and a schedule added to it later starts a line of its own.
    Setting ``recurrence_rule = None`` alone deletes the rule
    (``delete-orphan``) but leaves every row the
    place the schedule gave it, a state no door makes: such a row answers
    by its place, so a fixture built that way grades a path production
    never takes, and a schedule added later meets a line already held.
    This is the suite's one way to clear a schedule, so every fixture
    states the state the app makes.

    * **A transfer template** is cleared by the app's own act, the edit
      door's (``routes._recurrence_form_helpers._clear_recurrence_rule``):
      the rule's delete and
      :func:`~app.services.transfer_service.take_the_places_away` together,
      then the one the door makes after its pass
      (:func:`~app.services.transfer_service.undate_transfers_of_a_stopped_repeat`):
      a transfer due on its payday follows its paycheck again, and keeps the
      occurrence it answered.  Calling them rather than restating them keeps the
      fixture from drifting from the door.
    * **A transaction definition**'s schedule is cleared by no door: its
      update schema refuses "Does not repeat" (ruling **R-BAL23**,
      ``TemplateUpdateSchema.validate_a_cadence_is_chosen``).  A rule-less
      transaction definition is a one-off's, whose row ``one_off.place_one_off``
      writes as one somebody added, due the day it was given and answering no
      day of a schedule (task#8006), its amount its own (step#6532).  So the
      rule goes, and its prices with it, and every row of the
      definition is left as that door writes one, whatever its state and in
      every scenario, costing what it did; and each month deleted from it is
      known by its date from then on, as a transfer's is.

    Args:
        template: A flushed
            :class:`~app.models.transaction_template.TransactionTemplate` or
            :class:`~app.models.transfer_template.TransferTemplate` that
            carries a schedule.

    Returns:
        *template*, flushed, with no ``recurrence_rule`` and no row holding
        a place.

    Raises:
        ValueError: *template* carries no schedule.  A clear of nothing is
            a fixture mistake, and the app's act would pass it over in
            silence.
    """
    if template.recurrence_rule is None:
        raise ValueError(
            f"template {template.id} ({template.name!r}) has no schedule to "
            "clear: a fixture wanting a definition with none builds it without one"
        )
    ctx = BalanceContext.build(template.user_id)
    if isinstance(template, TransferTemplate):
        _clear_recurrence_rule(template, ctx)
        undate_transfers_of_a_stopped_repeat(template)
        db.session.flush()
        return template
    leave_the_line(template, dates_of_the_deleted(template, ctx))
    costs = {
        row: resolved_amount(row) for row in db.session.query(Transaction).filter(
            Transaction.template_id == template.id,
            Transaction.user_id == template.user_id,
        )
    }
    template.recurrence_rule = None
    for row, cost in costs.items():
        row.place_in_line = row.occurs_on = row.first_due_on = None
        row.series_number = None
        state_own_amount(row, cost)
    template.amount_versions.clear()
    db.session.flush()
    return template


def given_another_schedule(template, cadence, **rule):
    """Give *template* a schedule in place of the one it has, every row it holds its own.

    A repeating item whose rows no schedule names: each is left as :func:`clear_the_schedule`
    leaves it, and the new schedule writes at the price the old one did.

    Args:
        template: A flushed :class:`~app.models.transaction_template.TransactionTemplate`
            that repeats at a price of its own.
        cadence: As :func:`make_cadence_rule` takes it.
        **rule: As that takes them.

    Returns:
        *template*, flushed, with no row the new schedule wrote.
    """
    price = amount_versions(template)[-1].amount
    clear_the_schedule(template)
    make_cadence_rule(template, cadence, **rule)
    state_template_price(template, price)
    db.session.flush()
    db.session.refresh(template)
    return template


def made_to_repeat(template, cadence, *, amount=None, **kwargs):
    """Give *template*, a one-time item, its first schedule as its edit page does.

    The rule and the line it begins are one act of the page
    (``routes._recurrence_form_helpers._author_a_first_cadence``): a row due on a date of the
    schedule's becomes that date's, and any other stays a purchase of its own (task#8006).
    A rule authored alone leaves the first kind as the second, which no page does.  The
    amount typed beside it is the item's first price (step#6532).

    Args:
        template: A flushed :class:`~app.models.transaction_template.TransactionTemplate`
            with no schedule.
        cadence: As :func:`make_cadence_rule` takes it.
        amount: The schedule's amount (str or Decimal-coercible); what the page's box opens
            on, the newest purchase's, where left out.
        **kwargs: As that takes them.

    Returns:
        *template*, committed.
    """
    if amount is None:
        amount = amounts_planned_last([template.id])[template.id]
    make_cadence_rule(template, cadence, **kwargs)
    begin_the_line(
        template, BalanceContext.build(template.user_id), accounts=accounts_of(template),
        typed_place=None, left=None,
    )
    state_template_price(template, Decimal(str(amount)))
    db.session.commit()
    return template


def definition_firing_twice_in_a_paycheck(db_session, seed_user, *, name):
    """Pin a 60-day calendar and author a MONTHLY definition that names ONE
    occurrence in its first paycheck and TWO in its second; return
    ``(template, first paycheck, second paycheck)``.

    The one fixture for "a paycheck holding two rows of one definition" -- the
    state plan step R17 made storable -- so the cases that need it (the
    builder's 2+ refusal in ``test_fixture_validation``, the R17 downgrade
    guard, DC-06's acceptance of the pair, carry-forward's earliest-occurrence
    tie-break) state it once and the calendar arithmetic is argued once.
    :func:`generate_row_of` REFUSES this definition in the second paycheck by
    design; the cases that want the pair written take it from
    :func:`populate_in_a_fresh_pass`.  In the FIRST paycheck it answers the
    definition's one row there, which is what a case rolling a leftover INTO
    the pair needs as its source (plan step balance:X-cf-3b).

    **The calendar is pinned to a stated date rather than derived from today,
    and the reason was measured, not argued.**  A 60-day paycheck that opens
    in January or February of a non-leap year spans THREE firsts of the month
    (Jan+Feb and Feb+Mar are 59 days each), and ``seed_schedule_at_cadence(60)``
    opens its second paycheck 180-186 days before today -- so the same cases
    read three rows for about two months of every non-leap year, from late
    June into early September (2026-06-29..08-30, 2027-07-05..08-29,
    2029-07-02..09-02, 2030-07-01..09-01; none in 2028).  Found by
    adversarial review 2026-09-11 under ``SHEKEL_FAKE_TODAY=2026-07-15``,
    which is the way to see it.  The first paycheck here opens 2026-03-02 and
    closes 2026-04-30, the second opens 2026-05-01 and closes 2026-06-29:
    the rule's first occurrence is 2026-04-01, so the first paycheck holds
    that one and no other (the 1st of March precedes the rule); May and June
    are 61 days, so the second holds the 1st of May and the 1st of June and no
    third, on every clock.

    Args:
        db_session: The test session.
        seed_user: The seed user fixture dict; its calendar is REBUILT.
        name: The definition's name.

    Returns:
        ``(template, first, second)``: the flushed
        :class:`~app.models.transaction_template.TransactionTemplate` carrying
        the monthly rule, the :class:`~app.models.pay_period.PayPeriod` it
        fires once in, and the one it fires twice in.
    """
    periods = rebuild_calendar(
        seed_user["user"].id, _real_date(2026, 3, 2), 6, 60,
    )
    template = bare_expense_template(db_session, seed_user, name=name)
    make_cadence_rule(template, MONTHLY, starts_on=_real_date(2026, 4, 1))
    return template, periods[0], periods[1]
