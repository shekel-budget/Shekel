"""The panel an owner reconciles a balance on, and the ticks they save on it."""

from datetime import date, datetime, time, timezone

from app.extensions import db
from app.models.account import Account
from app.services import cash_ledger, reconcile_service
from app.services.pay_calendar import calendar_for
from app.services.scenario_resolver import require_baseline_scenario
from tests._events import event_of
from tests._shown_amounts import shown_on
from tests._test_helpers import reassert_balance_on

#: The day a balance is typed for unless a test says otherwise.
OBSERVED_ON = date(2026, 1, 10)

#: 17:00 UTC is midday in the app's own time zone, so the day typed is the day meant.
_NOON_EASTERN = time(17)


def panel_of(seed_user, account):
    """The statement of *account*'s latest true-up, as the panel's route builds it."""
    return reconcile_service.Statement(
        calendar_for(seed_user["user"].id), account.id,
        cash_ledger.governing_anchor(account.id), seed_user["scenario"].id,
    )


def balance_typed_for(account_id, observed_on=OBSERVED_ON):
    """Type *account_id*'s balance again for *observed_on*, and return that statement.

    Plan step **X-f3a-1** (ruling **R-FL**) made every door here take the
    governing ASSERTION rather than a bare civil day, because a tick now records
    WHICH statement showed the money and production carries three days on which
    one account holds more than one assertion.

    A day already typed is not typed twice, so a case that asks what is offered
    and then ticks it reads one statement.  Until step#6465 this lent the seeded
    balance the test's day, and a tick then took its day from a balance typed
    for another one, which no door does.

    Args:
        account_id: The account whose balance is typed.
        observed_on: The civil day it is typed for, on or after its last one.

    Returns:
        The :class:`~app.services.cash_ledger.AnchorPoint` to reconcile against.
    """
    if cash_ledger.governing_anchor(account_id).observed_on != observed_on:
        reassert_balance_on(
            db.session, db.session.get(Account, account_id),
            datetime.combine(observed_on, _NOON_EASTERN, tzinfo=timezone.utc),
        )
    statement = cash_ledger.governing_anchor(account_id)
    assert statement.observed_on == observed_on
    return statement


def panel_typed_for(seed_user, account_id=None, observed_on=OBSERVED_ON,
                    owner_id=None):
    """Return the STATEMENT a test reconciles against, its balance typed for *observed_on*.

    The value both halves of the package take since pay-calendar plan step
    **C4-a-2**: the owner's pay CALENDAR (whose rows may be offered, and the
    span each is dated against), the account, and the assertion.  Built here so
    a case that wants a MISMATCHED pair -- another owner's calendar against this
    owner's account -- says so by naming the odd one out rather than by
    assembling three values by hand.

    Args:
        seed_user: The seeded owner bundle.
        account_id: The account to reconcile; the seed user's own when omitted.
        observed_on: The civil day the balance is typed for.
        owner_id: Whose CALENDAR to date the rows against; the seed user's when
            omitted.  Named separately from *account_id* precisely so the
            ownership cases can cross the two.

    Returns:
        The :class:`~app.services.reconcile_service.Statement`.
    """
    account = seed_user["account"].id if account_id is None else account_id
    owner = seed_user["user"].id if owner_id is None else owner_id
    return reconcile_service.Statement(
        calendar_for(owner), account, balance_typed_for(account, observed_on),
        require_baseline_scenario(owner).id,
    )


def tick_and_save(statement, *, rows=(), purchases=(), transfers=(), typed=None):
    """Tick rows, purchases and transfers on *statement*'s panel and save.

    *typed* is ``{transfer id: figure}`` for a transfer's amount box typed over.

    Returns:
        How many of the ticks landed.
    """
    landed = reconcile_service.record_reconciliation(
        statement,
        reconcile_service.Ticks(
            entry_ids=set(purchases),
            transaction_ids=set(rows), corrections={},
            transfer_ids=set(transfers), transfer_corrections=dict(typed or {}),
            shown=shown_on(statement) if rows else {},
        ),
    )
    db.session.commit()
    return landed


def sides_of(transfer):
    """``{account id: (day, how it is known, balance id)}``: each side of *transfer*, re-read."""
    db.session.expire_all()
    return {
        side.account_id: (side.bank_day.day, side.bank_day.known, side.in_balance_id)
        for side in event_of(transfer).sides
    }
