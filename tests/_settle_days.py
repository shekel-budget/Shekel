"""The day a payment is given, the figure's source, a transfer side's record, and the two
presses that pay a transfer and take a payment back.

It imports no other test helper, so :mod:`tests._events` and every helper built on it can
use what is here.
"""

from datetime import datetime as _real_datetime, time, timezone
from unittest import mock

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, StatusEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import (
    match_press,
    match_withdrawal,
    money_writer,
    transaction_service,
    transfer_legs,
    transfer_service,
)
from app.services.pay_calendar import calendar_for
from app.services.settle_day import SettleDay
from app.services.stated_figure import StatedFigure
from app.services.transfer_service import SideDay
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


def typed(amount):
    """Return *amount* as a figure a PERSON stated.

    The :class:`~app.services.stated_figure.StatedFigure` every human door
    builds (plan step **X-bi-3e-1**, ruling **R-BAL69**), for a fixture that
    plays one: the add-purchase form, the entry PATCH, the popovers, the
    reconcile panel.  A test that means the BANK stated the figure says
    :func:`observed`; the two names keep the writer visible at every call
    site, which is the fact the step exists to record.

    Args:
        amount: The figure, a ``Decimal``.

    Returns:
        The ``typed`` :class:`~app.services.stated_figure.StatedFigure`.
    """
    return StatedFigure(amount=amount, source=MovementFigureSourceEnum.TYPED)


def observed(amount):
    """Return *amount* as a figure the BANK's line stated.

    :func:`typed`'s twin for a fixture that plays the statement matcher, the
    one writer that states ``observed`` (plan step **X-bi-3e-1**, ruling
    **R-BAL61**).

    Args:
        amount: The figure, a ``Decimal``.

    Returns:
        The ``observed`` :class:`~app.services.stated_figure.StatedFigure`.
    """
    return StatedFigure(
        amount=amount, source=MovementFigureSourceEnum.OBSERVED,
    )


def settled_day_basis_id(basis):
    """Return one ``ref.settled_day_bases`` id, for a fixture that states it.

    The narrow companion of :func:`settle_day_columns` (plan step **X-az**),
    for a fixture writing the pair through raw SQL -- a simulated concurrent
    ``UPDATE`` -- where there is no model instance for the pair writer to
    take.

    Resolved through ``ref_cache`` like every other ref value, so a fixture
    names the BASIS and never an id.

    Args:
        basis: The :class:`app.enums.SettledDayBasisEnum` member to resolve.

    Returns:
        The ``ref.settled_day_bases.id``.
    """
    return ref_cache.settled_day_basis_id(basis)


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


def settle_day_columns(settled_on, basis=None):
    """Return the settle-day COLUMN PAIR a bare-built fixture row owes.

    Plan step **X-az**: ``settled_on`` and ``settled_day_basis_id`` are one
    fact in two columns, welded by
    ``ck_transaction_entries_settle_day_basis_pairing``'s BICONDITIONAL, so a bare
    ``TransactionEntry(settled_on=...)`` that names only the day is an
    ``IntegrityError`` at flush rather than a row.  A row closed with no payment
    says one day, ``closed_on``, and owes no basis (step#6236).

    Every bare builder goes through this rather than spelling the pair, for the
    reason the app has ONE writer for it (:mod:`app.services.money_writer`): a
    fixture that states half of a pair builds a row no door could have written, and
    every test over that row grades a state the app cannot reach.

    **The default basis is ``entered``**, which is what a bare-built settled row
    MEANS: nobody imported a statement and nobody reconciled a balance to make
    it, so the day is the fixture's own assertion -- exactly what a manual Mark
    Paid records.  A suite grading the matcher's window rule passes
    ``SettledDayBasisEnum.ASSERTED`` or ``.OBSERVED`` explicitly, because there
    the KIND of day is the subject.

    Args:
        settled_on: The civil day, or ``None`` for a row that carries none.
        basis: The :class:`~app.enums.SettledDayBasisEnum` member, or ``None``
            for the ``entered`` default.  Ignored when *settled_on* is ``None``,
            where the pair is both-NULL.

    Returns:
        ``{"settled_on": ..., "settled_day_basis_id": ...}``, ready to splat
        into a model constructor.
    """
    if settled_on is None:
        return {"settled_on": None, "settled_day_basis_id": None}
    member = SettledDayBasisEnum.ENTERED if basis is None else basis
    return {
        "settled_on": settled_on,
        "settled_day_basis_id": ref_cache.settled_day_basis_id(member),
    }


def figure_source_columns(member=None):
    """Return the FIGURE-SOURCE column a bare-built purchase owes.

    The figure's twin of :func:`settle_day_columns` (plan step **X-bi-3a**,
    ruling **R-BAL39**): ``transaction_entries.figure_source_id`` is NOT NULL
    with no default, because both of the app's writers of a movement state who
    wrote its figure and a stored guess is the shape ruling R-IY deletes.  A
    bare ``TransactionEntry(...)`` that says nothing is therefore an
    ``IntegrityError`` at flush rather than a row, and every bare builder goes
    through this rather than spelling the id.

    **The default is ``typed``**, which is what a bare-built purchase MEANS:
    nobody imported a statement line and no settle resolved it, so a person
    stated the figure -- exactly what the entry form records.  A suite grading
    the source itself passes ``MovementFigureSourceEnum.OBSERVED`` or
    ``.RESOLVED`` explicitly, because there the source is the subject.

    Args:
        member: The :class:`~app.enums.MovementFigureSourceEnum` member, or
            ``None`` for the ``typed`` default.

    Returns:
        ``{"figure_source_id": ...}``, ready to splat into the constructor.
    """
    chosen = MovementFigureSourceEnum.TYPED if member is None else member
    return {"figure_source_id": ref_cache.movement_figure_source_id(chosen)}


def transfer_side_record(db_session, transfer_id, account_id):
    """Return the record of a transfer's side on *account_id*, or ``None``.

    The movement filed under that side (plan step ``balance:X-bi-6-4d-2``,
    ruling **R-BAL88**): it hangs off the TRANSFER by ``expense_transfer_id``
    / ``income_transfer_id``, on its endpoint, at most one per side.  It hung
    off the side's shadow row until then (``shadow.covering_movements``).
    Independent SQL over the side links (ruling **R-BAL167** class 4): a test
    reading a side's record through ``transfer_legs``, the producer it
    grades, could not catch its fault.

    **For a test of how a side is STORED, or of code handed the stored row.**  A
    test of what moved asks ``tests/_events/`` (``side_on(event_of(xfer), account)``).

    Args:
        db_session: The test ``db.session``.
        transfer_id: The ``budget.transfers`` id.
        account_id: The account the side is on.

    Returns:
        The side's :class:`~app.models.transaction_entry.TransactionEntry`,
        or ``None`` when the side holds none (an unsettled side never paid,
        or a ``$0.00`` close, ruling **R-BAL141**).
    """
    return (
        db_session.query(TransactionEntry)
        .filter(
            db.or_(
                TransactionEntry.expense_transfer_id == transfer_id,
                TransactionEntry.income_transfer_id == transfer_id,
            ),
            TransactionEntry.account_id == account_id,
        )
        .one_or_none()
    )


def side_records_by_key(xfer):
    """Return ``{(transfer id, account id): record}`` for each side of *xfer* holding one.

    The map ``transfer_legs.covering_movements_by_leg`` answered until
    **ruling#1984** deleted it, built from what replaced it: each side's leg
    reads its record off the transfer's list for that side
    (``TransferLeg.record``), both lists loaded in one statement
    (``transfer_legs.transfer_sides``).  The cases that asserted that
    map assert it unchanged through this, keyed by the side's ``cell_key``,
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

    The undo removes the payment and withdraws a match naming nothing else
    (step#6229), so the press names each bank line that frees, as the page's
    question does (ruling **R-CC127**).

    Args:
        item: A settled :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.

    Raises:
        ValidationError: The door refuses it, an *item* that is not paid
            among them.
    """
    is_transfer = isinstance(item, Transfer)
    records = item.covering_movements if not is_transfer else [
        record for record in (
            transfer_side_record(db.session, item.id, account_id)
            for account_id in (item.from_account_id, item.to_account_id)
        ) if record is not None
    ]
    named = match_press.Shown(
        match_withdrawal.pending_for_movements(
            [record.id for record in records],
        ).line_ids,
    )
    with match_press.Press(named) as press:
        if is_transfer:
            transfer_service.undo_transfer(item.id, item.user_id, press=press)
        else:
            transaction_service.undo_payment(item, press=press)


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
    # Pylint: ``shekel-private-module-import`` -- the day is read in the settle's own module,
    # and only there can the read be pinned; ``import-outside-toplevel`` -- kept inside the one
    # press that pins it.
    # pylint: disable=import-outside-toplevel,shekel-private-module-import
    from app.services.transfer_service import _status as transfer_status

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
        # The service's key is the VALUE -- the figure and who wrote it, a
        # person's here as the popover's would be (plan step X-bi-3e-1) --
        # under the name the door reads; ``update_transfer`` ignores a key it
        # does not know, so the old column-named key would settle at the plan
        # and say nothing.
        update_kwargs["figure"] = typed(settled_amount)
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
