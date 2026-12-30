"""The day a payment is given, a transfer side's record, and the two presses that pay a
transfer and take a payment back.

It imports no other test helper, so :mod:`tests._events` and every helper built on it can
use what is here.
"""

from datetime import datetime as _real_datetime, time, timezone
from unittest import mock

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.extensions import db
from app.models.financial_event import EventSide
from app.models.transfer import Transfer
from app.services import (
    money_writer,
    transaction_service,
    transfer_legs,
    transfer_service,
)
from app.services.pay_calendar import calendar_for
from app.services.settle_day import SettleDay
from app.services.transfer_service import SideDay
# Pylint: ``shekel-private-module-import`` -- the day is read in the settle's own module, and
# only there can :func:`press_paid_on_transfer` pin the read.
from app.services.transfer_service import (  # pylint: disable=shekel-private-module-import
    _status as transfer_status,
)
from app.utils.dates import DISPLAY_TIMEZONE, display_today


def display_instant(*moment):
    """Return the aware-UTC instant of a wall-clock moment on the USER's day.

    *moment* is the year, the month, the day, then the hour, the minute and the second where
    the case names them, midnight where it does not.

    The arguments are read as the DISPLAY timezone -- the clock the user is
    actually looking at -- and converted to UTC for storage, which is the
    direction production runs in: the settle day and ``created_at`` are stamped
    when the user acts and stored UTC.

    **It read them as UTC until ruling R-DH (b)** (2026-07-31), and the default
    hour then meant midnight UTC -- 7pm or 8pm the PREVIOUS Eastern day.
    So a fixture writing ``date(2026, 1, 15)`` to mean "this settled on the
    15th" pinned an event the fold correctly places on the 14th, and five tests
    in the cash fold's suite asserted figures for a day their own setup had not built.
    Reading the arguments as Eastern makes the helper mean what every call site
    already said it meant, and it preserves same-day ORDERING exactly: two
    moments on one day shift by the same offset.
    """
    return _real_datetime(*moment, tzinfo=DISPLAY_TIMEZONE).astimezone(timezone.utc)


def settle_instant_on(day):
    """Return a deterministic event instant on a given civil date (noon UTC).

    A test-side helper for pinning an ASSERTION's recording instant to a
    specific day without a wall-clock read -- :func:`reassert_balance_on` takes
    one.  Noon UTC is the same civil day in the display zone (Eastern), so a
    day pinned this way reads back as that day.

    **It no longer serves a SETTLE, and that is plan step X-f1** (ruling R-EC).
    A settled transaction's day is a civil day, its payment's or ``closed_on``,
    so :func:`create_settled_transfer` and
    :func:`create_settled_cash_transaction` take the DAY directly and a caller
    that used to wrap it here passes it plain.  What remains is the assertion
    side, where ``created_at`` is genuinely an instant.

    Args:
        day: The civil :class:`datetime.date` to place the event on.

    Returns:
        A timezone-aware :class:`datetime.datetime` at noon UTC on *day*.
    """
    return _real_datetime.combine(day, time(12, 0), tzinfo=timezone.utc)


def default_settle_day(period):
    """Return the day a paid row's money moved where the test names none.

    The pay period's ``start_date``: the day every hand-computed figure in the suites that
    use :func:`add_txn` was written against.  ``display_today()`` for every row instead
    would silently move that cash to today and re-date whatever figure the fixture was
    built to grade.

    **In a paycheck still to come it is today** (step#6465): what the app writes
    when a later paycheck's bill is marked Paid, where the period's start is a
    day that has not happened and every door refuses it.  A case that needs the
    money ON that later day moves its own today there (:func:`freeze_today`).

    Args:
        period: The :class:`~app.models.pay_period.PayPeriod` the row sits in.

    Returns:
        ``period.start_date``, or today where that is earlier.
    """
    return min(period.start_date, display_today())


def an_entered_day(day):
    """Return *day* as a settle day the OWNER stated -- the ``entered`` basis.

    The three ``*_day`` builders below are what a test hands a settle door now
    that the door takes the PAIR rather than a bare ``date`` (plan step
    **X-az**): the day, and how that day is known.  They exist so a call site
    reads as the fact it is asserting instead of as a two-line construction, and
    so the BASIS is visible at the site -- which is the whole subject of the
    step, and would be invisible if a helper defaulted it.

    ``entered`` is what a manual Mark Paid on an ordinary row, a full-edit date
    box and every fixture standing in for one records: the owner's own day,
    with no bank document behind it.  (A Paid press on a TRANSFER states no day, and
    neither side stores one: :func:`create_settled_transfer`.)

    Args:
        day: The civil ``date``.

    Returns:
        Its :class:`app.services.settle_day.SettleDay` on the ``entered`` basis.
    """
    return SettleDay(day=day, basis=SettledDayBasisEnum.ENTERED)


def on_both_sides(from_account_id, to_account_id, settle_day):
    """Return ``side_days`` stating ONE day for BOTH sides of a transfer.

    What the one-box transfer popover meant before plan step
    ``balance:X-bi-6-4c-3``: one day, stated for the whole transfer, on one
    basis (ruling **R-BAL165** reads a pre-step typed day as "typed on both
    ends").  A test written against that door re-expresses its pair day
    through this, and so leaves every stored row exactly as the old door wrote
    it; a test whose subject is ONE side's day states a single
    :class:`~app.services.transfer_service.SideDay` instead, and the other side
    is worked out from it.

    Args:
        from_account_id: The account the money leaves (the expense side).
        to_account_id: The account it arrives at (the income side).
        settle_day: The :class:`~app.services.settle_day.SettleDay` both sides
            state -- :func:`an_entered_day` and its two siblings build one.

    Returns:
        A two-item tuple for a transfer verb's ``side_days``.
    """
    return (
        SideDay(from_account_id, settle_day), SideDay(to_account_id, settle_day),
    )


def an_asserted_day(day):
    """Return *day* as the day a BALANCE was asserted for -- an upper BOUND.

    What the reconcile panel records: the owner asserted a balance for this day
    and this money was inside it, so the true posting day is on or BEFORE it.
    :func:`an_entered_day` carries why these builders exist.

    Args:
        day: The civil ``date`` the balance was asserted for.

    Returns:
        Its :class:`app.services.settle_day.SettleDay` on the ``asserted``
        basis.
    """
    return SettleDay(day=day, basis=SettledDayBasisEnum.ASSERTED)


def an_observed_day(day):
    """Return *day* as a day a BANK STATEMENT showed the money post.

    What the statement matcher records.  :func:`an_entered_day` carries why
    these builders exist.

    Args:
        day: The civil ``date`` the bank posted the movement.

    Returns:
        Its :class:`app.services.settle_day.SettleDay` on the ``observed``
        basis.
    """
    return SettleDay(day=day, basis=SettledDayBasisEnum.OBSERVED)


def transfer_side_record(db_session, transfer_id, account_id):
    """Return the stored side of a transfer's payment on *account_id*, or ``None``.

    Independent SQL over the sides (ruling **R-BAL167** class 4): a test reading a side's
    record through ``transfer_legs``, the producer it grades, could not catch its fault.

    **For a test of how a side is STORED, or of code handed the stored row.**  A
    test of what moved asks ``tests/_events/`` (``side_on(event_of(xfer), account)``).

    Args:
        db_session: The test ``db.session``.
        transfer_id: The ``budget.transfers`` id.
        account_id: The account the side is on.

    Returns:
        The :class:`~app.models.financial_event.EventSide`, or ``None`` when the transfer
        holds no payment (one never paid, or a ``$0.00`` close, ruling **R-BAL141**).
    """
    return (
        db_session.query(EventSide)
        .filter_by(transfer_id=transfer_id, account_id=account_id)
        .one_or_none()
    )


def side_records_by_key(xfer):
    """Return ``{(transfer id, account id): record}`` for each side of *xfer* holding one.

    Each side's leg reads its record off the transfer's event
    (``TransferLeg.record``, **ruling#1984**), loaded in one statement
    (``transfer_legs.transfer_sides``).  Keyed by the side's ``cell_key``,
    which is the record's account (a record's account IS its side's
    endpoint, by the side keys).

    **For a test of the app's own reading of a side.**  A test of what moved asks
    ``tests/_events/``.

    Args:
        xfer: The transfer, loaded.

    Returns:
        The map, holding a key only for a side that holds a record.
    """
    return {
        leg.cell_key: leg.record
        for leg in transfer_legs.transfer_sides(xfer)
        if leg.record is not None
    }


def press_undo(item):
    """Take a paid row or transfer back to Projected as its page's Undo does; does not commit.

    Args:
        item: A settled :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.

    Raises:
        ValidationError: The door refuses it: an *item* that is not paid, or whose
            payment a bank line is matched to (**ruling#563**), among them.
    """
    if isinstance(item, Transfer):
        transfer_service.undo_transfer(item.id, item.user_id)
    else:
        transaction_service.undo_payment(item)


def undo_payment(item):
    """:func:`press_undo`, committed.

    Args:
        item: As :func:`press_undo`'s.
    """
    press_undo(item)
    db.session.commit()


def as_paid_before_it_asked(transfer, account):
    """Take back what was said of *account*'s opening, as a transfer paid before step#7251 is.

    Args:
        transfer: A transfer marked Paid.
        account: The account whose opening nobody was asked about.
    """
    db.session.flush()
    for side in transfer_legs.transfer_sides(transfer):
        if side.record is not None and side.record.account_id == account.id:
            money_writer.not_in_balance(side.record.id, None)


def press_paid_on_transfer(transfer, *, settled_amount=None, settled_on=None):
    """Press Paid on *transfer*, as if the day were *settled_on*.

    The settle half of :func:`create_settled_transfer`, for a transfer a test already
    has.  Routes through ``transfer_service.update_transfer``, the ``mark_done``
    chokepoint the route uses.

    **The press lands on *settled_on* by pinning the writer's ONE clock read**
    -- the day a pair with no evidence is paid on
    (``transfer_service._status``'s ``display_today``) -- for the length of the
    settle, and nothing else.  Not ``time_machine``: a suite running under
    :func:`freeze_today` has replaced every module's ``datetime`` with a class
    whose ``now`` a traveller cannot reach, and those are exactly the loan
    suites that pin a past day.  So the press CHECKS the pin was read: one that
    stopped reaching the writer (the read moved) fails here, naming itself, instead
    of settling every fixture on today in silence.

    **What the app would ask of an account's opening is left unsaid** (step#7251), as on every
    transfer paid before it asked: a case about what he said says it itself.

    Args:
        transfer: The Projected transfer, flushed.
        settled_amount: When not ``None``, the figure the owner typed as what moved.
        settled_on: The civil day Paid is pressed on; ``None`` presses it on the
            owner's today.
    """
    asked = [
        question for question in transfer_service.opening_questions(
            transfer, calendar_for(transfer.user_id),
        ) if question.waits
    ]
    update_kwargs = {
        "status_id": ref_cache.status_id(StatusEnum.DONE),
        "opening_answers": tuple(question.answer(False) for question in asked),
    }
    if settled_amount is not None:
        # Under the name the door reads: ``update_transfer`` ignores a key it
        # does not know, so another would settle at the plan and say nothing.
        update_kwargs["figure"] = settled_amount
    if settled_on is None:
        transfer_service.update_transfer(
            transfer.id, transfer.user_id, **update_kwargs
        )
    else:
        with mock.patch.object(
            transfer_status, "display_today", return_value=settled_on,
        ) as clock:
            transfer_service.update_transfer(
                transfer.id, transfer.user_id, **update_kwargs
            )
        assert clock.called, (
            f"Paid was pressed on transfer {transfer.id} for {settled_on}, but the pin on "
            "the writer's clock read no longer reaches it (see this helper's docstring)"
        )
    for question in asked:
        as_paid_before_it_asked(transfer, question.account)
