"""A loan and the recurring payment priced from it, whose own stated price is stale so a test can
tell which of the two was read, and one side of a payment with its record.
"""

from datetime import date
from decimal import Decimal

from app.enums import AcctTypeEnum
from app.extensions import db
from app.models.loan_payment_settings import LoanPaymentSettings
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service, transfer_legs, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from tests._test_helpers import (
    LoanSpec,
    add_escrow_line,
    create_loan_account,
    loan_params_for,
    make_cadence_rule,
    transfer_side_record,
)
from tests.oracles.recurrence_baseline import MONTHLY


def state_price(template, figure):
    """State *figure* as the template's price, through the one write door.

    ``template_amount_service.set_amount`` is what every app-side create calls,
    and since plan step X-au-f it is what prices the transfers a template
    generates.  Dated at the epoch the suite's periods sit after, so every
    generated row resolves to it whatever its own due date -- these cases grade
    a MODE, not the series' time dimension, which
    ``test_amount_source.test_what_each_rule_answers``'s
    ``TestTheTransferRule`` already owns.

    Args:
        template: The TransferTemplate to price.
        figure: The amount it states.
    """
    template_amount_service.set_amount(
        template, figure, effective_on=date(2000, 1, 1),
    )
    db.session.flush()


def loan_and_its_payment(
    seed_user, escrow_annual, origination_date=date(2026, 1, 1),
    payment_day=1, fires_on_day=1,
):
    """Create a $200k/6%/360 mortgage + a derive_from_loan recurring transfer.

    The loan is due on *payment_day* and its payment's rule fires on
    *fires_on_day*; both are the 1st unless a case states otherwise, and a
    case that parts them builds a payment due OFF the contractual day.

    Returns ``(loan_account, escrow_version, scenario_id)``.  The
    transfer's stated price is intentionally a stale value so the test
    can prove the live override, not the stated price, drives the
    result.

    The loan is built by the shared :func:`create_loan_account` factory, which
    writes the rows every production loan-write path writes
    (``routes/loan/params.py``).  *It also opened the loan's genesis postings in
    the stored ledger until task#3132, which a hand-rolled
    ``LoanParams`` insert did not.*
    """
    user = seed_user["user"]
    scenario_id = seed_user["scenario"].id
    checking = seed_user["account"]

    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Live Mortgage", principal=Decimal("200000.00"), rate=Decimal("0.06000"),
            term=360, origination_date=origination_date, payment_day=payment_day,
            account_type=AcctTypeEnum.MORTGAGE,
        ),
    )
    params = loan_params_for(db.session, loan.id)

    escrow = add_escrow_line(
        db.session, loan.id, "Property Tax", escrow_annual,
        effective_date=params.origination_date,
    )

    # Authored through the write door (plan step R7c-b): the day a rule fires
    # on is its first occurrence's own day, so "the 1st" is a DATE the fixture
    # schedule reaches rather than a separate column.
    template = TransferTemplate(
        user_id=user.id,
        newest_from_account_id=checking.id,
        newest_to_account_id=loan.id,
        name="Live Mortgage Payment",
    )
    db.session.add(template)
    db.session.flush()
    # **The definition STATES its price through the one write door**, which is
    # what every app-side transfer-template create does
    # (``routes/transfers/templates``, ``routes/loan/payment_transfer``) and
    # what a fixture had not needed to until plan step X-au-f.  A generated
    # transfer stored its own figure before that step, so a MANUAL payment's
    # base was read off the row's column and the series was never asked; the
    # parent reads its definition now, and a template with no version states
    # no price at all -- amount rule 3 REFUSES it (plan step X-au-a).  The
    # figure is deliberately stale ($1.00): the live derivation must win.
    # Stated BEFORE the derive-mode settings are attached, because
    # ``owns_its_amount`` is False for a derive-mode template and the write door
    # reads the mode: that is the same order ``track_payment`` takes, and the
    # versions stay as the record of what was stated while it was manual.
    state_price(template, Decimal("1.00"))
    # derive_from_loan moved off transfer_templates into the 1:1
    # loan_payment_settings row (decision B); attach it via the relationship.
    # AFTER the price above, for the reason stated there.
    template.settings = LoanPaymentSettings(derive_from_loan=True)
    db.session.flush()
    # The definition first, then the cadence onto it (plan step R-F6).
    rule = make_cadence_rule(
        template, MONTHLY, fires_on_day=fires_on_day,
    )

    periods = seed_user["periods"] if "periods" in seed_user else None
    return loan, escrow, scenario_id, template, rule, periods


def side_leg(transfer_id, account_id):
    """Return *transfer_id*'s leg on *account_id*, its record checked by its own SQL.

    What these cases value a settled side as since plan step
    ``balance:X-bi-6-4d-2`` (ruling **R-BAL167** class 4): a side's payment
    record hangs off the TRANSFER and nothing keeps a twin's status or figure,
    so a settled side is the transfer's status and the side's record, where
    these cases read the twin row until then.  ``test_transfer_settle_freeze/``
    imports it.  The leg reads its record off the transfer's list since
    **ruling#1984** and can no longer be handed one, so the independent SQL over
    the side links (``transfer_side_record``, never ``transfer_legs``' own
    read) stays as a check on that read rather than as its source.
    """
    leg = transfer_legs.leg_of(db.session.get(Transfer, transfer_id), account_id)
    assert leg.record is transfer_side_record(db.session, transfer_id, account_id)
    return leg


def first_loan_payment(seed_user, seed_periods):
    """Return one projected loan-payment transfer.

    Built on the derive-from-loan fixture the live-override integration test
    already owns, so the two grade the same loan with the same arithmetic: a
    $200k / 6% / 360mo mortgage with $3,600/yr escrow behind a recurring
    transfer whose stated price is stale.

    It returned the transfer AND its expense shadow until plan step
    ``balance:X-bi-6-4d-2``, where a transfer became one row and the shadow
    stopped being born (ruling **R-BAL167** class 4).  Four callers read the
    shadow and every other discarded it: three read only its ``account_id``,
    the transfer's from-account, where the expense twin sat; one read the
    period it was filed in and its due date, both copied off the transfer.
    Each reads the transfer's own column now.
    """
    loan, _escrow, scenario_id, template, _rule, _periods = (
        loan_and_its_payment(seed_user, Decimal("3600.00"))
    )
    transfer_recurrence.generate_for_template(
        template,
        GenerationSchedule.for_period_ids(
            BalanceContext.build(template.user_id), {p.id for p in seed_periods},
        ),
        scenario_id,
    )
    db.session.commit()

    xfer = (
        db.session.query(Transfer)
        .filter_by(to_account_id=loan.id)
        .order_by(Transfer.id)
        .first()
    )
    assert xfer is not None, "expected a generated loan-payment transfer"
    return xfer
