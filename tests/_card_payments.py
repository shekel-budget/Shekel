"""Payments from checking into a card: worked out from what the card owes, repeating on its due
dates or once, and what is done with one (its price typed over, settled, cancelled).

Each is made through the services' own doors, as the forms make it.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import CardPaymentModeEnum, RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.card_payment_settings import CardPaymentSettings
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence, transfer_service
from app.services.balance_at import BalanceContext, balance_at, cash_balance_at
from app.services.cash_ledger import amounts_by_key
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_calendar import calendar_for
from app.services.recurrence import RecurrenceSpec, author_rule
from tests._test_helpers import (
    an_entered_day,
    make_every_period_rule,
    on_both_sides,
    priced_alone,
    state_template_price,
)

#: ``seed_periods``' first payday, and the day a repeat starts covering unless told another.
FIRST_PAYDAY = date(2026, 1, 2)

#: A card's due dates, due the 27th, from :data:`FIRST_PAYDAY` to the end of the saved horizon.
DUE_ON_THE_27TH = [
    date(2026, 1, 27), date(2026, 2, 27), date(2026, 3, 27), date(2026, 4, 27),
]

#: What :func:`due_date_transfer` is priced at each due date.
PAYMENT = Decimal("200.00")


def worked_out_payment(seed_user, card, mode, *, on_due_dates=False, paid_from=None):
    """A worked-out payment from checking into *card*, its rows generated.

    Built as the doors build a definition: the template and its settings, no
    price stated (ruling#2667), then its rule.  *paid_from* names another
    account it leaves from, as a payoff made from a primary that is not
    checking would (task#2933).

    Returns:
        The committed template.
    """
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=(
            seed_user["account"] if paid_from is None else paid_from
        ).id,
        newest_to_account_id=card.id,
        name="Pay the Visa",
    )
    db.session.add(template)
    db.session.flush()
    db.session.add(CardPaymentSettings(
        template=template, user_id=template.user_id,
        mode_id=ref_cache.card_payment_mode_id(mode),
    ))
    db.session.flush()
    if on_due_dates:
        author_rule(
            due_date_spec(seed_user),
            calendar_for(template.user_id),
            template,
        )
    else:
        make_every_period_rule(template)
    db.session.flush()
    return generated_on_a_fresh_pass(
        seed_user, transfer_recurrence.generate_for_template, template,
    )


def due_date_payment(seed_user, card, mode=CardPaymentModeEnum.STATEMENT_BALANCE):
    """The opt-in payment on each statement's due date."""
    return worked_out_payment(seed_user, card, mode, on_due_dates=True)


def payday_payoff(seed_user, card, mode=CardPaymentModeEnum.CARD_BALANCE):
    """The payoff row: a payment each payday."""
    return worked_out_payment(seed_user, card, mode)


def generated_on_a_fresh_pass(seed_user, generate, template):
    """*template*, its rows written by *generate* on a fresh read pass, committed.

    *generate* is the engine of *template*'s kind: ``transfer_recurrence``'s for
    a transfer, as :func:`worked_out_payment` passes, and ``recurrence_engine``'s for a
    bill on the card.  Each walks the owner's whole schedule into the baseline scenario.

    Returns:
        The committed template.
    """
    generate(
        template,
        GenerationSchedule.for_pass(BalanceContext.build(template.user_id)),
        seed_user["scenario"].id,
    )
    db.session.commit()
    return template


def due_date_spec(seed_user, starts_on=FIRST_PAYDAY):
    """A repeat on each statement's due date covering from *starts_on*."""
    return RecurrenceSpec(
        user_id=seed_user["user"].id,
        unit=RecurrenceUnitEnum.DUE_DATE,
        starts_on=starts_on,
    )


def due_date_transfer(seed_user, to_account, *, name="Pay the Visa", starts_on=FIRST_PAYDAY):
    """A $200.00 transfer from checking into *to_account* on each due date.

    Built as the doors build a definition: the template, its price stated,
    then its rule authored through the write door (which resolves the spec
    and never walks it, so no dates are needed to store it).
    """
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=to_account.id,
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, PAYMENT)
    author_rule(
        due_date_spec(seed_user, starts_on),
        calendar_for(template.user_id),
        template,
    )
    db.session.flush()
    return template


def generate_payments(seed_user, template):
    """Run the transfer generate pass for *template* over every saved paycheck."""
    ctx = BalanceContext.build(template.user_id)
    transfer_recurrence.generate_for_template(
        template,
        GenerationSchedule.for_period_ids(
            ctx, {period.period_id for period in ctx.calendar().periods},
        ),
        seed_user["scenario"].id,
    )
    db.session.flush()


def one_off_payment(seed_user, card, period, amount, on):
    """A projected one-off of the owner's own figure into *card*, committed."""
    transfer = transfer_service.create_transfer(transfer_service.TransferSpec(
        user_id=seed_user["user"].id,
        from_account_id=seed_user["account"].id,
        to_account_id=card.id,
        pay_period_id=period.id,
        scenario_id=seed_user["scenario"].id,
        amount_ownership=AmountOwnership.own(Decimal(amount)),
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        category_id=seed_user["categories"]["Rent"].id,
        name="Extra to the Visa",
        due_date=on,
    ))
    db.session.commit()
    return transfer


def payment_due(template, due):
    """The payment row of *template* dated *due*."""
    return db.session.query(Transfer).filter_by(
        transfer_template_id=template.id, due_date=due,
    ).one()


def payment_price(template, due, as_of=date(2026, 1, 1)):
    """What a fresh pass held at *as_of* prices the row dated *due* at."""
    ctx = BalanceContext.build(template.user_id, as_of=as_of)
    return priced_alone(amounts_by_key, payment_due(template, due), ctx.amounts())


def type_over_payment(row, amount):
    """Type the owner's *amount* over *row*, through the update door."""
    transfer_service.update_transfer(
        row.id, row.user_id,
        amount_ownership=AmountOwnership.own(Decimal(amount)),
        is_override=True,
    )
    db.session.commit()


def settle_payment(row, on):
    """Settle *row* as paid on *on*, through the settle door."""
    transfer_service.settle_transfer(
        row.id, row.user_id,
        side_days=on_both_sides(
            row.from_account_id, row.to_account_id,
            an_entered_day(on),
        ),
    )
    db.session.commit()


def cancel_payment(row):
    """Cancel *row* through the update door, as the transfer cancel route does."""
    transfer_service.update_transfer(
        row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()


def cancel_payment_due(template, due):
    """Cancel *template*'s row dated *due*, committed."""
    cancel_payment(payment_due(template, due))


def checking_and_card(seed_user, card, as_of, day):
    """What checking and the card hold at the end of *day*, read at *as_of*."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=as_of)
    return (
        balance_at(seed_user["account"], ctx, day),
        cash_balance_at(card, ctx, day),
    )
