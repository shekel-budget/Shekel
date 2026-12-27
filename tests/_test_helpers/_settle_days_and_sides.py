"""Settling a row: the settle instant and day a fixture states, the figure's source, and the record
each side of a transfer holds.
"""

from datetime import datetime as _real_datetime

from ._prices_and_rules import priced_alone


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
    from datetime import time, timezone  # pylint: disable=import-outside-toplevel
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
    # pylint: disable=import-outside-toplevel  -- same circular-dep
    # avoidance as the loan helpers in ``_loans.py``.
    from app.utils.dates import display_today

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
    from app.enums import MovementFigureSourceEnum
    from app.services.stated_figure import StatedFigure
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
    from app.enums import MovementFigureSourceEnum
    from app.services.stated_figure import StatedFigure
    return StatedFigure(
        amount=amount, source=MovementFigureSourceEnum.OBSERVED,
    )


def settlement_if_settling(txn, new_status_id, submitted=None):
    """Return the :class:`Settlement` a fixture owes the seam, or ``None``.

    A fixture that drives ``status_seam.apply_status_change`` directly is
    settling a row the long way round, and since plan step X-au-c3 a settle
    states WHAT MOVED as well as when.  This answers what such a fixture means
    -- and it answers ARM FOR ARM the way the real verbs do, because a fixture
    producing a record no door can write builds a row the app could never have
    created, and every test over that row grades the wrong branch in silence.

    The two arms, mirroring
    ``transaction_service._settle.settle_transaction`` and
    ``transfer_service._settle.settle``:

      * an ENVELOPE (``settles_from_entries``) records the ``purchases`` basis
        and stores NO figure -- its own entries state it.  Taking the
        ``derived`` arm here stored the PLAN instead, so
        ``row_valuation.settled_figure`` answered a stored column for every
        fixture-built settled envelope where the app answers from its children;
      * the ECHO rule (finding **N-231**): a *submitted* figure equal to what
        the row would book anyway is not a correction, so it records
        ``derived`` rather than manufacturing a human's figure nobody typed.

    ``None`` for a move that does not ENTER the settled band, which the seam
    requires: a record offered beside a Projected / Cancelled status is
    refused, and leaving the band takes the payment away (step#6229).

    **What the settle BOOKS is the app's own published rule**
    (``transaction_service.settle_amounts_by_key``, asked of the row alone
    over a basis built the way the verb builds one), not the row's
    ``estimated_amount`` column.  It WAS that column
    until plan step balance:X-au-e, on the stated ground that "such rows own
    their plan, so the two agree" -- true while a generated row stored a figure
    and false the moment one stopped.  A generated row is DERIVED now and its
    column is NULL, so the old spelling handed the seam
    ``Settlement(amount=None, source=None)`` and every fixture that settles a
    generated row died on the record's own refusal: *a 'derived' settlement
    must state the figure that moved*.  Reading the rule instead is what makes
    this helper's promise -- that it answers ARM FOR ARM the way the real verbs
    do -- true again rather than true of the rows fixtures happened to build.

    Args:
        txn: The row being moved, at its PRE-move status.
        new_status_id: The status the fixture is moving it to.
        submitted: A figure a human typed, when the fixture is exercising a
            correction.

    Returns:
        The ``Settlement`` to hand the seam, or ``None``.
    """
    # pylint: disable=import-outside-toplevel  -- the lazy-app-import
    # convention every helper in this module follows.
    from app.services.status_seam import Settlement
    from app.services.cash_ledger import derived_amount_basis
    from app.services.transaction_service import (
        settle_amounts_by_key,
        settles_from_entries,
    )
    from app.utils.balance_predicates import enters_settled_band

    if not enters_settled_band(txn, new_status_id):
        return None
    if settles_from_entries(txn):
        return Settlement(amount=None, source=None)
    # ONE basis for the whole act, exactly as ``settle_transaction`` builds it.
    booked = priced_alone(
        settle_amounts_by_key, txn,
        derived_amount_basis(txn.account.user_id, txn.scenario_id),
    )
    # A fixture's figure is a PERSON's, stated as such (plan step X-bi-3e-1,
    # ruling R-BAL69): the verbs take the figure and its writer as one value.
    correction = (
        typed(submitted) if submitted is not None and submitted != booked
        else None
    )
    return Settlement.from_settle(booked, correction)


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
    # pylint: disable=import-outside-toplevel  -- the lazy-app-import
    # convention every helper in this module follows.
    from app import ref_cache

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
    with no bank document behind it.  (A Paid press on a TRANSFER records
    ``borrowed`` on both sides since plan step ``balance:X-bi-6-4c-3``: it
    states no day, see :func:`create_settled_transfer`.)

    Args:
        day: The civil ``date``.

    Returns:
        Its :class:`app.services.settle_day.SettleDay` on the ``entered`` basis.
    """
    # pylint: disable=import-outside-toplevel  -- same lazy-app-import
    # convention every helper in this module follows.
    from app.enums import SettledDayBasisEnum
    from app.services.settle_day import SettleDay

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
    borrows it.

    Args:
        from_account_id: The account the money leaves (the expense side).
        to_account_id: The account it arrives at (the income side).
        settle_day: The :class:`~app.services.settle_day.SettleDay` both sides
            state -- :func:`an_entered_day` and its two siblings build one.

    Returns:
        A two-item tuple for a transfer verb's ``side_days``.
    """
    # pylint: disable=import-outside-toplevel  -- same lazy-app-import
    # convention every helper in this module follows.
    from app.services.transfer_service import SideDay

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
    # pylint: disable=import-outside-toplevel  -- same lazy-app-import
    # convention every helper in this module follows.
    from app.enums import SettledDayBasisEnum
    from app.services.settle_day import SettleDay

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
    # pylint: disable=import-outside-toplevel  -- same lazy-app-import
    # convention every helper in this module follows.
    from app.enums import SettledDayBasisEnum
    from app.services.settle_day import SettleDay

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
    # pylint: disable=import-outside-toplevel  -- same lazy-app-import
    # convention every helper in this module follows.
    from app import ref_cache
    from app.enums import SettledDayBasisEnum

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
    # pylint: disable=import-outside-toplevel  -- same lazy-app-import
    # convention every helper in this module follows.
    from app import ref_cache
    from app.enums import MovementFigureSourceEnum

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
    # pylint: disable=import-outside-toplevel -- same lazy-app-import
    # convention every helper in this module follows.
    from app.extensions import db
    from app.models.transaction_entry import TransactionEntry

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
    # pylint: disable=import-outside-toplevel -- same lazy-app-import
    # convention every helper in this module follows.
    from app.services import transfer_legs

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
    # pylint: disable=import-outside-toplevel -- same lazy-app-import
    # convention every helper in this module follows.
    from app.extensions import db
    from app.models.transfer import Transfer
    from app.services import (
        match_press, match_withdrawal, transaction_service, transfer_service,
    )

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
    # pylint: disable=import-outside-toplevel -- as :func:`press_undo`'s.
    from app.extensions import db

    press_undo(item)
    db.session.commit()


def leave_a_kept_payment(item):
    """Set a paid row or transfer back to Projected as the app did before step#6229.

    An undo removes a payment now.  A revert KEPT it (ruling **R-BAL61**):
    un-dated, its statement link released, any bank match still naming it, and
    a transfer's ``settled_figure`` standing.  No door writes that state any
    more and the database refuses it, so this first steps the schema down
    through the revision that refuses it
    (:func:`~tests._test_helpers.step_down_through_the_payment_rule`), which
    commits what the case has staged.  For ``tests/test_models`` alone: the
    migrations older than step#6229 must still cross the state.  A test of the
    app sets a payment back with :func:`undo_payment`.  Planted by SQL, each
    row's counter moved as the seam's write moved it.  Flushes; the caller
    commits.

    Args:
        item: A settled :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer` whose payment is dated.
    """
    # pylint: disable=import-outside-toplevel -- same lazy-app-import
    # convention every helper in this module follows.
    from sqlalchemy import text

    from app import ref_cache
    from app.enums import StatusEnum
    from app.extensions import db
    from app.models.transfer import Transfer
    from tests._test_helpers._step_downs import step_down_through_the_payment_rule

    step_down_through_the_payment_rule(db.session)
    db.session.flush()
    is_transfer = isinstance(item, Transfer)
    holder = (
        "expense_transfer_id = :id OR income_transfer_id = :id" if is_transfer
        else "transaction_id = :id"
    )
    kept = db.session.execute(
        text(
            "UPDATE budget.transaction_entries SET settled_on = NULL, "
            "settled_day_basis_id = NULL, reconciled_by_id = NULL, "
            "version_id = version_id + 1 "
            f"WHERE covers_settlement AND ({holder})"
        ),
        {"id": item.id},
    ).rowcount
    assert kept == (2 if is_transfer else 1), f"{kept} payments kept"
    released = "" if is_transfer else (
        "settled_on = NULL, settled_day_basis_id = NULL, reconciled_by_id = NULL, "
    )
    db.session.execute(
        text(
            f"UPDATE budget.{'transfers' if is_transfer else 'transactions'} "
            f"SET {released}status_id = :projected, version_id = version_id + 1 "
            "WHERE id = :id"
        ),
        {"id": item.id, "projected": ref_cache.status_id(StatusEnum.PROJECTED)},
    )
    db.session.expire_all()


def spoil_what_is_stored(record_ids, *, day=9, amount=1000):
    """Make matched records store another day and amount than their bank line gives them.

    What a match writes into a record is the bank's day and amount again, so a test that they
    are READ from the line has to make the two differ, which no door does (**ruling#563**).
    The session forgets what it holds.  The caller commits.

    Args:
        record_ids: The records' ids.
        day: How many days later the stored day is made; ``None`` takes it away.
        amount: How many dollars are added to the stored amount, which for one side of a
            transfer is the transfer's own.
    """
    # pylint: disable=import-outside-toplevel -- same lazy-app-import
    # convention every helper in this module follows.
    from sqlalchemy import text

    from app.extensions import db

    db.session.flush()
    named = {"ids": list(record_ids), "days": day, "dollars": amount}
    if day is None:
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = NULL, "
            "settled_day_basis_id = NULL WHERE id = ANY(:ids)"
        ), named)
    else:
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = settled_on + :days, "
            "purchased_on = CASE WHEN covers_settlement THEN purchased_on + :days "
            "ELSE purchased_on END WHERE id = ANY(:ids)"
        ), named)
    db.session.execute(text(
        "UPDATE budget.transaction_entries SET amount = amount + :dollars WHERE id = ANY(:ids)"
    ), named)
    db.session.execute(text(
        "UPDATE budget.transfers SET settled_figure = settled_figure + :dollars WHERE id IN ("
        "SELECT coalesce(expense_transfer_id, income_transfer_id) "
        "FROM budget.transaction_entries WHERE id = ANY(:ids))"
    ), named)
    db.session.expire_all()
