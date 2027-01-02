"""Transfers and settled cash: the seam's confirmed rows and cash views, a projected or settled
transfer, a settled cash transaction, and the default grid account.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.amount_ownership import AmountOwnership
from app.models.scenario import Scenario
from app.models.transfer import Transfer
from app.models.user import UserSettings
from app.services import balance_at, template_amount_service, transfer_service
# Pylint: ``shekel-private-module-import`` -- the seam publishes the contract line's projections
# over a stored loan alone (``balance_at.loan_contract_installments``), so the line replayed with
# an extra is replayed by the seam module's own what-if, as the contract line's own tests do.
from app.services.balance_at._loan_stream import (  # pylint: disable=shekel-private-module-import
    replayed_with,
)
from app.services.card_today import today_on_a_card
from app.services.loan_ledger import contract_line
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    free_name,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from tests._events import paid, transferred
from tests._settle_days import press_paid_on_transfer

from ._rows import one_off_row_of


def seam_confirmed_rows(loan_account_id, scenario_id, as_of):
    """Return the schedule rows of a loan's recorded payments, at an explicit scenario and as-of.

    :func:`app.services.balance_at.loan_confirmed_rows`, what the loan page's
    confirmed rows are.  *It returned them inside a ``ConfirmedLedgerView``, or
    ``None`` for a loan with no record to read, until task#4006
    deleted the view: a loan with no record has no rows.*

    Pins the scenario and the as-of EXPLICITLY rather than through
    ``BalanceContext.build``, because the callers are frozen-clock or
    named-scenario tests whose baseline lookup must not be re-derived.

    Args:
        loan_account_id: The loan account whose confirmed rows to read.
        scenario_id: The scenario to scope the walk to.
        as_of: The evaluation date.

    Returns:
        The rows in walk order; empty when the loan has no record to read.
    """
    loan = db.session.get(Account, loan_account_id)
    return balance_at.loan_confirmed_rows(loan, balance_at.BalanceContext(
        user_id=loan.user_id,
        scenario=db.session.get(Scenario, scenario_id),
        as_of=as_of,
    ))


def contract_forward_references(loan_params, scenario_id, as_of, extra):
    """Return ``(contract, with_extra)``: the contract, and the contract plus *extra*.

    The reference the payoff-oracle suite grades the balance seam's forward
    fold against.  ``contract`` is the loan's contract line
    (:func:`app.services.balance_at.loan_contract_installments`): the record's
    facts, then every installment from the first after its last event
    (ruling#3382) at its level P&I, the term's last closing the loan.
    ``with_extra`` is the same line with *extra* a month joined from its next
    bill not due yet (``balance_at._loan_stream.replayed_with``, the replay
    the raw target-date search probes).  So it is the one replay with a cash
    source the fold it grades does not read: the contract's level P&I and
    escrow, where the fold's plan prices the loan's recurring payment (ruling
    **R-R53**, one fold with three cash sources).  Agreement says the plan
    bills each installment as the contract does, with the standing extra on
    top, on every month.  It ends with the installment that pays the loan off
    (finding REC-539), whose date :func:`first_zero_balance_due` reads off the
    balances.

    *It was the amortization engine's own walk with the extra
    (``project_forward``'s what-if ``extra_monthly``), started at the seam's
    balance at the read, until plan step recurrence:R16-f deleted that walk;
    the two gave the same dates and balances through the payoff (measured
    2026-11-14 on the hand-stated notes ``test_the_contract_line_amortizes``
    re-cut from the engine's tests).  It started from the confirmed view's
    balance until task#4165 deleted that second home of the same
    fold.  The composer produced this reference itself -- its ACCELERATED
    slice, ``compute_payoff_scenarios(extra_monthly=...)`` -- until plan step
    R7d-g-3 deleted the composer's planned slices (ruling **R-R88**), and the
    contract was the composer's ``original_forward``, ``project_forward`` over
    the contract, until plan step recurrence:R16-f moved the contract onto the
    one replay.*

    Args:
        loan_params: The loan's :class:`LoanParams`.
        scenario_id: The scenario to scope the read pass to.
        as_of: The evaluation date the read pass folds the record to.
        extra: The what-if extra per month; ``0.00`` makes ``with_extra`` the
            contract's own installments.

    Returns:
        ``(contract, with_extra)``: the contract line's installments, and the
        same line's replayed with *extra* (each a list of ``PaymentOutcome``,
        in installment order).
    """
    loan = db.session.get(Account, loan_params.account_id)
    pass_ctx = balance_at.BalanceContext(
        user_id=loan.user_id,
        scenario=db.session.get(Scenario, scenario_id),
        as_of=as_of,
    )
    contract = balance_at.loan_contract_installments(loan, pass_ctx)
    with_extra = replayed_with(
        contract_line(pass_ctx.loan_walk(loan).stream, as_of), extra, as_of,
    ).projected_splits
    return contract, with_extra


def seam_cash_balance_at(account, scenario_id, as_of):
    """Return what the SEAM says an account's cash balance is on a date.

    :func:`app.services.balance_at.cash_balance_at` -- the cash FOLD sampled at
    one date, and since plan step X-c2b2 the figure every cash-flow surface
    renders.  Shared by the five pay-period CRUD suites, which need a balance
    PROBE rather than a balance test: what they assert is that extending,
    truncating, regenerating, resetting or topping up a schedule leaves the
    projection marching correctly, and the balance is how they read that.

    They probed ``_cash_engine.balance_as_of_date`` until plan step X-c2b3
    deleted it.  Routing them here rather than at a replacement producer is the
    point: a schedule-mutation suite should read the figure a SCREEN shows, so a
    mutation that corrupts the projection fails these tests instead of passing
    them against a producer no screen reads.

    **The reader's NOW and the valuation date are DIFFERENT dates here, and
    conflating them would silently zero every probe.**  ``cash_balance_at``
    takes both: ``ctx.as_of`` is the reader's now -- the floor a still-projected
    row's landing day is clamped UP to, because a plan cannot already have
    happened (ruling R-G) -- while the trailing argument is the date being
    valued.  Passing the valuation date as both would clamp every projected row
    to ``valuation + 1`` and answer with the assertions alone.  So the now comes
    from :meth:`BalanceContext.build`, which is the app's own default
    (``date.today()`` inside ``balance_at._context``) and therefore the date a
    ``freeze_today`` suite has patched -- a helper-local ``date.today()`` would
    read the WALL clock instead, which is the N-65 / N-8 trap.

    ``scenario_id`` is load-bearing rather than decorative: the context resolves
    the BASELINE, so a caller probing any other scenario is refused here instead
    of being answered about a scenario it did not write to.

    Args:
        account: The cash account to value (session-attached).
        scenario_id: The scenario the caller wrote its rows under.  Must be the
            user's baseline, which is what every current caller uses.
        as_of: The calendar date to value at, a civil ``date``.

    Returns:
        The cent-quantized ``Decimal`` cash-flow balance at *as_of*.
    """
    ctx = balance_at.BalanceContext.build(account.user_id)
    assert ctx.scenario_id == scenario_id, (
        f"seam_cash_balance_at probes the BASELINE scenario "
        f"({ctx.scenario_id}), but was asked for {scenario_id}"
    )
    return balance_at.cash_balance_at(account, ctx, as_of)


def create_transfer(
    seed_user, from_account, to_account, period,
    amount=Decimal("100.00"), *, due_date=None, name=None, scenario=None,
):
    """Place a PROJECTED one-time transfer, as the app makes one.

    **The suite's shared builder for a transfer that does not repeat**, the twin of
    :func:`one_off_row_of`.  A one-time transfer is an ITEM with no repeat plus
    the one transfer it places (ruling **R-BAL20**), and the app has one maker of
    it: :func:`app.services.one_time_transfer.place_one_time_transfer`, which the
    Transfers page, a card's payment toward a statement and a bank line's
    Transfer button all call.  This calls it too, with the paycheck read off the
    owner's own calendar, so a test cannot check a kind of transfer no owner has.
    It made a transfer of NO item until step#1188, which no page could.

    Three things follow, as for a one-off:

    * **Its price is its item's.**  The transfer stores no figure:
      ``transfer.amount`` is ``None``, and :func:`transfer_amount` is what it
      moves.
    * **One nobody gave a day is due on its paycheck's first day**
      (``transfer.due_date``), and ``transfer.stated_due_date`` is ``None``.  A
      payment into a loan states its day (:func:`installment_day`).
    * **Into a card, it is due the day it was added where that is later**
      (**ruling#2965**), which is today: this asks the Transfers page's own question
      (:func:`~app.services.card_today.today_on_a_card`), the one door that adds a
      payment with no day.  So a test of one holds its clock on the day it is added.

    Flushes; the caller commits.

    Args:
        seed_user: The ``seed_user`` fixture dict (supplies ``user_id`` and the
            baseline scenario).
        from_account: The account money leaves (the from-side).
        to_account: The account money enters (the to-side).
        period: The :class:`~app.models.pay_period.PayPeriod` to place the
            transfer in.  Must be one of the owner's saved paychecks.
        amount: What it moves, the item's price (Decimal).
        due_date: The day somebody gave it, or ``None`` for one nobody did.
        name: What the item is called, passed as typed, so one the owner already
            has is refused as on the page.  ``None`` names it for its accounts,
            numbered by the app's own rule where that name is taken.
        scenario: The :class:`~app.models.scenario.Scenario` to place the
            transfer in.  Defaults to the seed user's baseline.

    Returns:
        The placed (Projected) :class:`~app.models.transfer.Transfer`, with
        ``transfer.template`` its item.

    Raises:
        AssertionError: *period* is not in the owner's calendar, refused before
            anything is written.
    """
    user_id = seed_user["user"].id
    placed_in = calendar_for(user_id).period_by_id(period.id)
    assert placed_in is not None, (
        f"pay period {period.id} is not in user {user_id}'s calendar -- it "
        f"was never flushed, or it belongs to someone else"
    )
    return place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=user_id,
            from_account_id=from_account.id,
            to_account_id=to_account.id,
            name=(
                free_name(user_id, f"{from_account.name} to {to_account.name}")
                if name is None else name
            ),
            amount=amount,
            category_id=None,
        ),
        placed_in,
        scenario_id=(seed_user["scenario"] if scenario is None else scenario).id,
        due_date=due_date,
        on_card_from=today_on_a_card(to_account) if due_date is None else None,
    )


def stored_transfer_of_no_item(
    seed_user, to_account, period, amount=Decimal("100.00"), *, due_date=None,
):
    """Store a PROJECTED transfer out of checking that belongs to no item, written by hand.

    **No door of the app makes one** (step#1188) and production holds none, but the
    table still allows it: ``transfer_template_id`` may be empty.  So this is only for
    a test whose subject is that row: a constraint on it, a migration that meets it, or
    a reader's answer for it.  Any other test takes :func:`create_transfer`, the kind an
    owner has.  It goes with the migration that closes the column.

    It owns its figure (``ck_transfers_adhoc_owns_amount``), and with no day given it
    shows none.  Flushes; the caller commits.

    Args:
        seed_user: The ``seed_user`` fixture dict (supplies ``user_id``, the
            checking account it leaves and the baseline scenario).
        to_account: The account money enters.
        period: The :class:`~app.models.pay_period.PayPeriod` it is in.
        amount: The figure it stores (Decimal).
        due_date: The day it stores, or ``None``.

    Returns:
        The stored :class:`~app.models.transfer.Transfer`.
    """
    from_account = seed_user["account"]
    transfer = Transfer(
        user_id=seed_user["user"].id,
        from_account_id=from_account.id,
        to_account_id=to_account.id,
        pay_period_id=period.id,
        scenario_id=seed_user["scenario"].id,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        name=f"{from_account.name} to {to_account.name}",
        amount_ownership=AmountOwnership.own(amount),
        stated_due_date=due_date,
    )
    db.session.add(transfer)
    db.session.flush()
    return transfer


def create_spec_of(definition, period, scenario, **stated):
    """What a door asks of ``transfer_service.create_transfer`` for a transfer of *definition*.

    **Only for a test whose subject is that create.**  It asks what the app's two askers do
    (:func:`~app.services.one_time_transfer.place_one_time_transfer` and the engine's
    ``transfer_recurrence._create_from_definition``): a Projected transfer between the
    definition's accounts, under its name and category, priced by it.  So nothing but what the
    case states stands between the spec and a row.  Any other test takes :func:`create_transfer`.

    Args:
        definition: The :class:`~app.models.transfer_template.TransferTemplate` it is of.
        period: The :class:`~app.models.pay_period.PayPeriod` it is placed in.
        scenario: The :class:`~app.models.scenario.Scenario` it is placed in.
        **stated: Fields of the spec the case sets or replaces.  With no ``due_date`` and no
            ``occurs_on`` of these, the transfer states no day.

    Returns:
        The :class:`~app.services.transfer_service.TransferSpec`, nothing written.
    """
    return transfer_service.TransferSpec(**{
        "user_id": definition.user_id,
        "from_account_id": definition.newest_from_account_id,
        "to_account_id": definition.newest_to_account_id,
        "pay_period_id": period.id,
        "scenario_id": scenario.id,
        "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
        "category_id": definition.category_id,
        "name": definition.name,
        "transfer_template_id": definition.id,
        "series_number": template_amount_service.current_series(definition),
        **stated,
    })


def create_settled_transfer(
    seed_user, from_account, to_account, period, amount=Decimal("100.00"), settled_amount=None,
    settled_on=None, name=None, scenario=None, due_date=None,
):
    """Place a one-time transfer and settle it (Paid), returning it.

    :func:`create_transfer`'s transfer, then Paid through ``update_transfer``
    (the same ``mark_done`` chokepoint the route uses), so the transfer and each
    side's payment record are what production produces.

    **It PRESSES Paid, and a Paid press states no day** (ruling **R-BAL163**,
    plan step ``balance:X-bi-6-4c-3``): neither side stores a day, and both are worked out
    as *settled_on*, the day it was pressed (step#7250).  It stated that day as
    ``entered`` on the pair until that step, which is what the one-box popover
    recorded; a test whose subject is a day the owner TYPED states it per side
    through the verb (``side_days``) rather than through this builder.

    **The press is** :func:`tests._events.transferred`'s, which checks that what the
    app stored is the day and the figure asked for.

    Flushes via the service; the caller commits.

    Args:
        seed_user: The ``seed_user`` fixture dict (supplies ``user_id`` and
            the baseline scenario).
        from_account: The :class:`~app.models.account.Account` money leaves
            (the from-side).
        to_account: The account money enters (the to-side).
        period: The :class:`~app.models.pay_period.PayPeriod` to place the
            transfer in.
        amount: The transfer amount (Decimal).  Defaults to
            ``Decimal("100.00")``.
        settled_amount: When not ``None``, the figure the owner typed as what
            moved, passed to the settle as a person's typed figure
            (:func:`typed`).  Defaults to ``None``: the transfer settles at
            *amount*.
        settled_on: The civil DAY Paid is pressed on, which both sides then
            read.  ``None`` (the default) presses it on the owner's today.
            A loan test reading a PAST balance must pin this to the day it
            wants the payment visible from -- balance step C2 keys visibility
            on the SETTLED date -- typically the period's ``start_date``.  It
            took an INSTANT until plan step X-f1 and callers wrapped their day
            in ``settle_instant_on``; the column stores the day now, so the
            day is passed directly.
        name: Optional transfer display name.
        due_date: The day somebody gave it, or ``None``, as :func:`create_transfer`
            takes it.  A payment into a loan states its day
            (:func:`installment_day`), and two in ONE accrual period state
            DIFFERENT ones.
        scenario: The :class:`~app.models.scenario.Scenario` to place the
            transfer in.  Defaults to ``None``, which uses
            the seed user's baseline scenario (``seed_user["scenario"]``);
            pass a non-baseline scenario to exercise multi-scenario isolation
            (the Commit-6 reconciliation oracle).

    Returns:
        The settled (Paid) parent :class:`~app.models.transfer.Transfer`.
    """
    transfer = create_transfer(
        seed_user, from_account, to_account, period,
        amount=amount, name=name, scenario=scenario, due_date=due_date,
    )
    if settled_on is not None and settled_amount == 0:
        # A transfer of $0.00 happened on no day, so the package takes none for one: this
        # is only the day Paid is pressed, for a test that the press day counts for nothing.
        press_paid_on_transfer(transfer, settled_amount=settled_amount, settled_on=settled_on)
    else:
        transferred(transfer, on=settled_on, amount=settled_amount)
    return transfer


def create_settled_cash_transaction(  # pylint: disable=too-many-arguments
    seed_user, period, amount,
    *, account=None, scenario=None, is_income=False,
    category=None, settled_amount=None, name="Cash Txn",
    settled_on=None, due_date=None,
):
    """Create an ordinary (non-transfer) transaction and settle it go-forward.

    The cash analog of :func:`create_settled_transfer` for the Build-Order
    Step 3 posting-ledger oracle: a ONE-OFF placed through
    :func:`one_off_row_of` (plan step balance:X-bi-7c; it built a link-less
    row owning its figure until then, the shape the cutover deleted), then
    paid through :func:`tests._events.paid`, the door the Paid button uses.

    Flushes; the caller commits.  It took the test ``db.session`` as its
    second argument until task#3084, and read nothing of it.

    Args:
        seed_user: The ``seed_user`` (or ``seed_second_user``) fixture dict --
            supplies the default account / scenario and the owning ``user_id``.
        period: The :class:`~app.models.pay_period.PayPeriod` to place the
            transaction in.
        amount: The definition's price (Decimal) -- the confirmed effect when
            no *settled_amount* is given.
        account: The :class:`~app.models.account.Account` the cash leg lands on;
            defaults to ``seed_user["account"]`` (the Checking account).
        scenario: The :class:`~app.models.scenario.Scenario` to place the
            transaction in; defaults to the seed user's baseline scenario.  Pass
            a non-baseline scenario to exercise multi-scenario isolation.
        is_income: When True, an Income transaction settling to Received (cash
            leg positive); otherwise an Expense settling to Paid (cash leg
            negative).
        category: The :class:`~app.models.category.Category` the counter leg
            files under, or ``None``.
        settled_amount: The figure the owner typed at the settle, or ``None``
            for the row's own.
        name: The transaction name.
        settled_on: The civil day the money moved, today at the latest, or ``None``
            for the app's own: today, or the row's own date where it is on a card.
        due_date: See :func:`one_off_row_of`.

    Returns:
        The settled :class:`~app.models.transaction.Transaction`, flushed.
    """
    account = seed_user["account"] if account is None else account
    scenario = seed_user["scenario"] if scenario is None else scenario
    type_id = ref_cache.txn_type_id(
        TxnTypeEnum.INCOME if is_income else TxnTypeEnum.EXPENSE
    )
    txn = one_off_row_of(
        period, name=name, amount=amount,
        user_id=period.user_id, account_id=account.id,
        scenario_id=scenario.id, transaction_type_id=type_id,
        category_id=None if category is None else category.id,
        due_date=due_date,
    )
    paid(txn, on=settled_on, amount=settled_amount)
    return txn


def set_default_grid_account(db_session, user_id, account_id):
    """Point a user's default grid account at *account_id* (re-queried, flushed).

    Sets ``UserSettings.default_grid_account_id`` so
    ``account_resolver.resolve_grid_account``'s tier-1 picks this account --
    the way a test makes the dashboard / grid render a NON-checking account.
    Re-queries the live ``UserSettings`` row rather than mutating the
    ``seed_user["settings"]`` object directly: the account factories
    (:func:`create_hysa_account`, :func:`make_investment_account`, ...) commit
    internally, which detaches the fixture's settings instance, so a write to
    it would be silently dropped.  Flushes so the change is visible to the
    producer under test in the same session.

    Args:
        db_session: The test ``db.session``.
        user_id: The user whose default grid account to set.
        account_id: The account id to point the default at.

    Returns:
        The live :class:`~app.models.user.UserSettings` row, updated.
    """
    settings = (
        db_session.query(UserSettings).filter_by(user_id=user_id).first()
    )
    settings.default_grid_account_id = account_id
    db_session.flush()
    return settings
