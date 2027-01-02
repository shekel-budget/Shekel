"""
Shekel Budget App -- Companion Service

Data access layer for the companion view.  Answers only the linked owner's
transactions a companion may see -- those whose
``Transaction.visible_to_companion`` is True -- for one pay period, or for
every paycheck of the year ahead.

This is the security boundary for all companion data access.  Whose budget a
companion may see is :func:`owner_shown_to`'s answer, given only once the user is
proved a companion with a linked owner.  The page opens its one read pass for
that owner (a Decision on step#5219) and both lists here take the pass, so every
row on a page and every price comes from one read.

**``get_companion_periods`` was DELETED at plan step C2-f2b.**  It answered
"every pay period of the companion's linked owner", built for a period-nav
``<select>`` that ``companion/index.html`` now renders from its own prev / next
links, and an AST census that day found it with ZERO callers in ``app/`` -- so
it was a live ``get_all_periods`` reader that no request could reach.  Stated
here rather than silently dropped because its tests went with it.

Architecture:
  - No Flask imports.  Receives plain data, and returns what each ORM
    transaction has in a paycheck (:class:`~app.services.plan_parts.PlanPart`)
    inside a :class:`CompanionPageRead` whose three period fields are
    ``pay_calendar`` VALUE objects (plan step C2-f2b), or raises.
  - Flushes to the session but does NOT commit.  The caller owns the
    database transaction boundary.
"""

import logging
from typing import NamedTuple

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app.extensions import db
from app import ref_cache
from app.enums import RoleEnum
from app.exceptions import NotFoundError
from app.models.transaction import Transaction
from app.models.user import User
from app.services.balance_at import BalanceContext, unpaid
from app.services.calendar_infrequency import is_infrequent
from app.services.grid_box import GridBox, grid_boxes
from app.services.money_moved import may_count_in, recorded_load
from app.services.pay_calendar import DerivedPeriod
from app.services.plan_parts import PlanPart, plan_parts
from app.utils.balance_predicates import is_cancelled
from app.utils.dates import display_today
from app.utils.period_projections import ONE_YEAR_MONTHS

logger = logging.getLogger(__name__)


class CompanionPageRead(NamedTuple):
    """Everything one companion page render needs from the owner's schedule.

    What :func:`get_visible_transactions` answers.  The companion page asks the
    linked owner's calendar THREE questions -- which paycheck is on screen,
    what opened before it, what opens after it -- and they are answered here
    together, so the page searches no schedule for itself.

    Attributes:
        parts: What each companion-visible row has in :attr:`period`, the row
            with its purchases and ``template`` eager-loaded.
        period: The paycheck on screen.  Its ``period_id`` is never ``None``
            -- both branches that produce it answer SAVED periods only.
        previous: The paycheck opening before :attr:`period`, or ``None`` at
            the head of the saved schedule -- which is what hides the back link.
        next_period: The paycheck opening after it, or ``None`` at the tail.
            Named around the ``next`` builtin rather than shadowing it.
    """

    parts: list[PlanPart]
    period: DerivedPeriod
    previous: "DerivedPeriod | None"
    next_period: "DerivedPeriod | None"

    @property
    def transactions(self) -> list[Transaction]:
        """The rows :attr:`parts` are of, in their order."""
        return [part.item for part in self.parts]


class PaycheckAhead(NamedTuple):
    """One paycheck still to come, and what a companion will find in it.

    Attributes:
        period: The paycheck, saved, so its ``period_id`` is never ``None``.
        boxes: What each row holds of what is still to come in it, never empty, in the
            order it is read (:func:`get_coming_up`): a row of several where its first is.
    """

    period: DerivedPeriod
    boxes: list[GridBox]


def owner_shown_to(companion_user_id: int) -> int:
    """Return the owner whose budget a companion may look at.

    Verifies the user exists, has the companion role, and has a
    non-null ``linked_owner_id``.

    Args:
        companion_user_id: The companion user's ID.

    Returns:
        The linked owner's ID, which the page opens its read pass for.

    Raises:
        NotFoundError: If the user does not exist, is not a
            companion, or has no linked owner.
    """
    user = db.session.get(User, companion_user_id)
    if user is None:
        raise NotFoundError("User not found.")

    companion_role_id = ref_cache.role_id(RoleEnum.COMPANION)
    if user.role_id != companion_role_id:
        raise NotFoundError("User is not a companion.")

    if user.data_owner_id is None:
        raise NotFoundError(
            f"Companion user {companion_user_id} has no linked owner. "
            "This is a data integrity issue -- contact the administrator."
        )

    return user.data_owner_id


def _visible_rows(
    ctx: BalanceContext, period_ids: list[int], *, money_too: bool,
) -> list[Transaction]:
    """Return the owner's rows a companion may see in *period_ids*, by name.

    What is still unpaid is the owner's read pass's one answer
    (:func:`~app.services.balance_at.unpaid`, step#5219), and what
    money counts there is asked of the saved rows, paid or not: an envelope can be open
    in one paycheck with purchases that count in another.

    The ONE spelling of what a companion may see, asked of each row
    (:attr:`Transaction.visible_to_companion`), for one paycheck's page and for
    the list of what is coming.  A cancelled row is left out: only the owner can
    undo a cancel, on the grid, which draws it (ruling#6683).

    Args:
        ctx: The linked owner's read pass (:func:`owner_shown_to`).
        period_ids: The paychecks to read, each off the owner's own calendar.
        money_too: Whether to answer also the rows whose money could count there
            (:func:`~app.services.money_moved.may_count_in`: too many, never too few),
            or only what is unpaid there.

    Returns:
        The rows by name, and by id within a name: two rows of one definition in
        one paycheck (a carried leftover beside its canonical) were otherwise left
        to the query plan, which flipped one production page at X-bi-1b.
    """
    asked_for = Transaction.id.in_([
        item.saved_row.id for item in unpaid(ctx).items
        if not item.is_transfer
        and item.paychecks.now_in.period_id in period_ids
    ])
    if money_too:
        asked_for = or_(
            asked_for, may_count_in(Transaction, period_ids, ctx.calendar()),
        )
    rows = (
        db.session.query(Transaction)
        # The purchases for what is left, and the template for the visibility rule
        # and the row's name, which would otherwise load one SELECT a row.
        .options(
            recorded_load(),
            selectinload(Transaction.template),
        )
        .filter(
            asked_for,
            # The owner's BASELINE scenario, and only it (plan step X-au-c2b): the
            # companion reads the owner's plan, and the plan is one scenario.  The
            # route prices these rows by this same pass.
            Transaction.scenario_id == ctx.scenario_id,
            Transaction.is_deleted.is_(False),
        )
        .order_by(Transaction.name, Transaction.id)
        .all()
    )
    return [
        txn for txn in rows
        if txn.visible_to_companion and not is_cancelled(txn)
    ]


def parts_shown_in(ctx: BalanceContext, period_id: int) -> list[PlanPart]:
    """Return what each row a companion may see has in one paycheck, by name.

    What their page of it draws, and what a press on that page is answered from.

    Args:
        ctx: The linked owner's read pass (:func:`owner_shown_to`).
        period_id: A saved paycheck of the owner's.
    """
    # The rows' query may find one whose money counts in another paycheck
    # (``may_count_in``), so what each has HERE is what the page draws.
    return [
        part for part in plan_parts(_visible_rows(ctx, [period_id], money_too=True), ctx)
        if part.paycheck.period_id == period_id
    ]


def get_visible_transactions(
    ctx: BalanceContext,
    period_id: int | None = None,
) -> CompanionPageRead:
    """Get the owner's transactions a companion may see for a pay period.

    Loads the linked owner's live rows for the period in the baseline
    scenario and keeps those whose :attr:`Transaction.visible_to_companion`
    answers True, by the flag of the definition each row names.  Eager-loads
    entries for progress computation.

    **The visibility rule is asked of each row, never restated in SQL**
    (plan step ``balance:X-bi-1b``, ruling **R-BAL19**, finding
    **BAL-482**).  This query carried ``TransactionTemplate.companion_visible
    OR (template_id IS NULL AND Transaction.companion_visible)`` -- the
    property's resolution rule spelled a second time, in another language,
    on the predicate that decides what a companion may see -- and it was the
    one reader that kept the row's ``companion_visible`` cell a public
    column when ``is_envelope`` was sealed at X-bi-1.  The clause is gone,
    the cell is sealed, and a query keyed on either name refuses to build;
    what a companion sees is decided in exactly one place, the same one
    ``auth_helpers.get_accessible_transaction`` asks.  The cost is loading
    the rows the filter drops: measured 2026-09-12 on a production restore,
    the baseline scenario's 951 live rows across its 64 saved paychecks are
    what the 64 companion pages load, 232 of them are shown, and the 719
    dropped carry 5 purchase entries between them.

    **The period comes off the OWNER's pay calendar since plan step C2-f2b,
    which makes the cross-owner refusal STRUCTURAL.**  This function
    resolved the submitted id with ``db.session.get(PayPeriod, ...)`` and then
    compared ``period.user_id`` against the linked owner -- the security
    boundary this module's docstring claims, written out by hand in one place.
    :meth:`~app.services.pay_calendar.PayCalendar.period_by_id` searches ONE
    owner's calendar, so a period belonging to anyone else is absent rather
    than rejected and the comparison no longer exists to be dropped by a later
    edit.  ``NotFoundError`` still carries one message for both "no such
    period" and "not yours", which is the project's security response rule.

    Args:
        ctx: The linked owner's read pass (:func:`owner_shown_to`).
        period_id: Optional period filter.  If None, returns the
            current period's transactions.

    Returns:
        The :class:`CompanionPageRead` -- what each row has in the paycheck, the paycheck,
        and the paychecks either side of it for the page's navigation.  The
        period's ``period_id`` is never ``None``:
        :meth:`~app.services.pay_calendar.PayCalendar.period_by_id` answers
        only saved periods, and the containment search below is the SAVED one,
        so no projected span can reach the transaction filter.

    Raises:
        NotFoundError: No paycheck holds today, the period is not found, or it
            belongs to a different owner.
        PayCalendarError: The owner's paydays cannot define a calendar.  *The
            practical route was a cadence outside 1..365 inferred for an owner
            with no ``budget.pay_schedule`` row (plan findings **P8** /
            **P35**); plan step C4-b-2 made that owner unstorable and deleted
            the inference.*  Loud rather than defaulted, for the reason
            :func:`~app.services.pay_calendar.calendar_for` gives.
    """
    calendar = ctx.calendar()

    if period_id is None:
        # SAVED containment, not ``span_containing``: the filter below needs a
        # period a ``transactions.pay_period_id`` can point at, and a projected
        # span past the owner's horizon carries no id at all.
        #
        # The USER's civil day, never the process's (plan step C2-f2b).  This
        # read ``date.today()`` -- as ``get_current_period`` did before it --
        # while the page it feeds defaults its add-purchase form to
        # ``display_today()``, so on any process not pinned to
        # ``America/New_York`` the two disagreed for the last hours of every
        # day: the companion would be shown the NEW paycheck while the form
        # defaulted to a date inside the PREVIOUS one, and every purchase they
        # added landed out of period.  One clock for the whole render.  A
        # no-op in production, whose image pins ``TZ=America/New_York``; live
        # in CI, which runs ``TZ=Pacific/Kiritimati``
        # precisely to catch this shape.  Ledger row **P49** owns the same
        # correction at the reader's remaining call sites.
        period = calendar.period_containing(display_today())
        if period is None:
            raise NotFoundError("No current pay period found for owner.")
    else:
        period = calendar.period_by_id(period_id)
        if period is None:
            raise NotFoundError("Period not found.")

    # The two navigation searches, resolved HERE beside the period they flank
    # rather than left for the route to search.
    # They were their own ``period_index +/- 1`` queries until plan step C2-f1
    # -- ``pay_period_service.get_next_period`` and this module's own
    # ``get_previous_period``, one rule written twice on the stored ordinal --
    # so stepping forward and back again was two answers nothing held equal.
    return CompanionPageRead(
        parts=parts_shown_in(ctx, period.period_id),
        period=period,
        previous=calendar.period_starting_before(period.start_date),
        next_period=calendar.period_starting_after(period.start_date),
    )


def get_coming_up(ctx: BalanceContext) -> list[PaycheckAhead]:
    """Return what is still to come for a companion, by paycheck (ruling#7349).

    Every paycheck after today's that holds something they may see, for the next
    twelve months of the owner's own pay schedule or as far as paychecks are
    saved.  A row already paid is not coming, so each is still unpaid.

    **What comes round less than once a month, or once only, is first in its
    paycheck**, since that is what a list of what is coming is read for; the
    calendar's own rule says which (:func:`~app.services.calendar_infrequency.
    is_infrequent`).  The rest follow, and each part is by name.

    Args:
        ctx: The linked owner's read pass (:func:`owner_shown_to`).

    Returns:
        One :class:`PaycheckAhead` for each paycheck that holds a row, soonest
        first.  Empty when nothing is planned after today's paycheck.

    Raises:
        NotFoundError: The owner has no paycheck holding today.
        PayCalendarError: From :func:`~app.services.pay_calendar.calendar_for`.
        RecurrenceResolutionError: From
            :func:`~app.services.calendar_infrequency.is_infrequent`.
    """
    calendar = ctx.calendar()
    now = calendar.period_containing(display_today())
    if now is None:
        raise NotFoundError("No current pay period found for owner.")
    ahead = calendar.window(
        now.period_index + 1, calendar.cadence.paychecks_within(ONE_YEAR_MONTHS),
    )
    coming_in: dict[int, list[PlanPart]] = {}
    for part in plan_parts(
        _visible_rows(ctx, [period.period_id for period in ahead], money_too=False), ctx,
    ):
        if part.unpaid_here:
            coming_in.setdefault(part.paycheck.period_id, []).append(part)
    return [
        PaycheckAhead(period, grid_boxes(sorted(
            coming_in[period.period_id],
            # False sorts first, and the sort keeps the query's order by name.
            key=lambda part: (
                part.item.recurs and not is_infrequent(part.item, calendar.cadence)
            ),
        )))
        for period in ahead if period.period_id in coming_in
    ]
