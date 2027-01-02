"""Bills and transfers that repeat, their rows written as a door writes them, and what each row
answers: its date, its place in the line, its price.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import PeriodPlacementEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import amounts_by_key
from app.services.definition_accounts import NO_GOALS, accounts_of, moved, write_accounts
from app.services.definition_goals import goals_of
from app.services.generation_schedule import GenerationSchedule
from app.services.recurrence import authored_line
from tests._card_payments import generated_on_a_fresh_pass
from tests._test_helpers import (
    bare_expense_template,
    create_account_of_type,
    leftover_answer_for,
    make_cadence_rule,
    priced_alone,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY


def schedule_of(user_id):
    """The owner's whole schedule, as a door hands it to a pass."""
    return GenerationSchedule.for_pass(BalanceContext.build(user_id))


def empty_savings(seed_user, name="Savings"):
    """A committed savings account holding nothing, its books opened on the first payday."""
    account = create_account_of_type(
        seed_user, db.session, "Savings", name,
        anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
    )
    db.session.commit()
    return account


def monthly_bill(seed_user, account, starts_on, price="100.00", before=False):
    """A monthly bill on *account* from *starts_on*, its rows generated and committed.

    *before* is whether a closed bank takes it the business day before.
    """
    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=account.id,
        category_id=seed_user["categories"]["Rent"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        leftover_answer_id=leftover_answer_for(),
        name="Streaming",
        business_day_before=before,
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal(price))
    make_cadence_rule(template, MONTHLY, starts_on=starts_on)
    db.session.flush()
    recurrence_engine.generate_for_template(
        template, schedule_of(template.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return template


def monthly_transfer(seed_user, card, starts_on, price="200.00", before=False):
    """A monthly fixed transfer into *card*, the rest as :func:`monthly_bill` takes it."""
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=card.id,
        name="Extra to the card",
        business_day_before=before,
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal(price))
    make_cadence_rule(template, MONTHLY, starts_on=starts_on)
    db.session.flush()
    transfer_recurrence.generate_for_template(
        template, schedule_of(template.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return template


def monthly_item(seed_user, kind, first, before=False):
    """A $100.00 *kind* every month from *first*, its rows generated and committed.

    *before* is as :func:`monthly_bill` takes it.
    """
    if kind == "transfer":
        return monthly_transfer(
            seed_user, empty_savings(seed_user), first, price="100.00", before=before,
        )
    return monthly_bill(seed_user, seed_user["account"], first, before=before)


def recurring_item(seed_user, kind, cadence, starts_on, price, **rule):
    """A *kind* repeating at *cadence* from *starts_on* at *price*, its rows generated.

    *rule* is anything else the rule states (``make_cadence_rule``), and ``name`` what it is
    called, Rent unless it says.
    """
    name = rule.pop("name", "Rent")
    if kind == "transfer":
        definition = TransferTemplate(
            user_id=seed_user["user"].id, name=name,
            newest_from_account_id=seed_user["account"].id,
            newest_to_account_id=empty_savings(seed_user).id,
        )
        engine = transfer_recurrence
    else:
        definition = TransactionTemplate(
            user_id=seed_user["user"].id, name=name,
            newest_account_id=seed_user["account"].id,
            category_id=seed_user["categories"]["Rent"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            leftover_answer_id=leftover_answer_for(),
        )
        engine = recurrence_engine
    db.session.add(definition)
    db.session.flush()
    state_template_price(definition, Decimal(price), effective_on=date(2025, 11, 28))
    make_cadence_rule(definition, cadence, starts_on=starts_on, **rule)
    db.session.flush()
    engine.generate_for_template(
        definition, schedule_of(definition.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return definition


def repeating_transfer(seed_user, to_account, amount, cadence, name, **rule):
    """A recurring transfer of the owner's own *amount* from checking, committed."""
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=to_account.id,
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal(amount))
    make_cadence_rule(template, cadence, **rule)
    db.session.commit()
    return template


def phone_bill_on_the_10th(seed_user, card):
    """A $100.00 bill on *card* on the 10th of each month, its saved rows generated."""
    phone = bare_expense_template(db.session, seed_user, name="Phone", account=card)
    state_template_price(phone, Decimal("100.00"))
    make_cadence_rule(phone, MONTHLY, fires_on_day=10)
    db.session.commit()
    return generated_on_a_fresh_pass(
        seed_user, recurrence_engine.generate_for_template, phone,
    )


def fund_from(template, placement):
    """Fund *template* from *placement* and write its rows again, as though made that way."""
    is_transfer = isinstance(template, TransferTemplate)
    template.recurrence_rule.newest.placement_id = ref_cache.period_placement_id(placement)
    db.session.flush()
    if is_transfer:
        db.session.query(Transfer).filter_by(transfer_template_id=template.id).delete()
    else:
        db.session.query(Transaction).filter_by(template_id=template.id).delete()
    engine = transfer_recurrence if is_transfer else recurrence_engine
    engine.generate_for_template(
        template, schedule_of(template.user_id),
        BalanceContext.build(template.user_id).scenario_id,
    )
    db.session.commit()


def moved_to(item, account, *, since):
    """Put *item* on *account* from *since* on, flushed and its rows left as they are.

    A transfer's receiving side is the one that moves.
    """
    stood = accounts_of(item)
    side = "account_id" if stood.newest.account_id else "to_account_id"
    write_accounts(
        item, moved(stood, stood.newest._replace(**{side: account.id}), since),
        goals_of(item) if isinstance(item, TransferTemplate) else NO_GOALS,
    )
    db.session.flush()


def on_another_account(seed_user, item, *, since):
    """Put *item* on another account from *since* on, its rows written again and committed.

    Returns:
        The accounts it was on, and those it is on from *since*.
    """
    was = accounts_of(item).newest
    moved_to(item, empty_savings(seed_user, name="Credit union"), since=since)
    db.session.commit()
    fund_from(item, PeriodPlacementEnum.CONTAINING_DATE)
    return was, accounts_of(item).newest


def row_answering(template, occurs_on):
    """The live row of *template* answering *occurs_on*."""
    if isinstance(template, TransferTemplate):
        return db.session.query(Transfer).filter_by(
            transfer_template_id=template.id, occurs_on=occurs_on, is_deleted=False,
        ).one()
    return db.session.query(Transaction).filter_by(
        template_id=template.id, occurs_on=occurs_on, is_deleted=False,
    ).one()


def every_row_of(definition):
    """Every row of *definition*, a deleted one too, by its id."""
    model, link = (
        (Transfer, Transfer.transfer_template_id)
        if isinstance(definition, TransferTemplate)
        else (Transaction, Transaction.template_id)
    )
    db.session.expire_all()
    return {
        row.id: row
        for row in db.session.query(model).filter(link == definition.id)
    }


def dates_by_place(definition):
    """``{place: the date it answers}`` of *definition*'s live rows."""
    return {
        row.place_in_line: row.occurs_on for row in every_row_of(definition).values()
        if not row.is_deleted
    }


def terms_by_place(definition):
    """``[(first place, last place, first date)]`` of each set of terms, read back."""
    db.session.expire_all()
    line = authored_line(definition.recurrence_rule)
    return [
        *(
            (terms.spec.starts_at_place, terms.through_place, terms.spec.stated_day)
            for terms in line.earlier
        ),
        (line.newest.starts_at_place, None, line.newest.stated_day),
    ]


def price_read_at(row, as_of):
    """What a fresh pass held at *as_of* prices *row* at."""
    return priced_alone(
        amounts_by_key, row, BalanceContext.build(row.user_id, as_of=as_of).amounts(),
    )
