"""What a card is charged with: a row planned on it or posted, a purchase swiped from an envelope
in checking, and a bill put on it by Credit.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from tests._card_terms import a_visa, at_29_percent
from tests._events import all_events, bought, event_of, matched, paid
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    generate_row_of,
    make_expense_template,
    paycheck_holding,
)


class Charge(NamedTuple):
    """Money out of a card as a test places it: what it is called, its figure, its day."""

    name: str
    amount: str
    on: date


def place_charge(seed_user, card, period, item, **settled):
    """A row of *item* on *card*, dated its day, committed.

    Projected unless *settled* lays a settled state on it (:func:`add_txn`).
    """
    add_txn(
        db.session, seed_user, period, item.name, Decimal(item.amount),
        due_date=item.on, account=card, **settled,
    )
    db.session.commit()


def plan_charge(seed_user, card, period, amount, on):
    """A projected purchase of *amount* on *card*, dated *on*, committed."""
    add_txn(
        db.session, seed_user, period, "Groceries", Decimal(amount),
        due_date=on, account=card,
    )
    db.session.commit()


def post_charge(seed_user, card, period, amount, on):
    """A purchase of *amount* on *card*, recorded as moved on *on*, committed.

    What a pass held after *on* reads as money gone, the bank having been seen to
    take it, where :func:`plan_charge` is the row counted from its date (ruling#2926).
    """
    add_txn(
        db.session, seed_user, period, "Groceries", Decimal(amount),
        status_enum=StatusEnum.DONE, settled_amount=Decimal(amount),
        due_date=on, account=card, settled_on=on,
    )
    db.session.commit()


def groceries_envelope(seed_user, period, budget, *, on_card=None, name="Groceries"):
    """A Projected envelope of *budget* in *period*, on *on_card* or on checking.

    An item of its own each time, so a case that makes two gives the second a *name*.
    """
    template = make_expense_template(
        db.session, seed_user, amount=budget, name=name,
        category_key="Groceries", is_envelope=True, account=on_card,
    )
    row = generate_row_of(template, period)
    db.session.commit()
    return row


def swipe_charge(seed_user, envelope, card, item, posted_on=None):
    """*item*, bought on its day on *card* under *envelope*, through the add door, committed.

    Under an envelope that lives on *card* it is filed on the envelope's own
    account; under any other the CC tick puts it on *card*, as the forms post.
    Posted on *posted_on* where given, the day the owner typed the bank took
    it; else nobody has seen it post.
    """
    on_another_account = envelope.account_id != card.id
    entry_service.create_entry(
        envelope.id, seed_user["user"].id, entry_service.EntryDetails(
            figure=Decimal(item.amount), description=item.name,
            purchased_on=item.on, on_card=on_another_account,
            card_account_id=card.id if on_another_account else None,
            settle_day=(
                None if posted_on is None
                else an_entered_day(posted_on)
            ),
        ),
    )
    db.session.commit()


def swipe_card(seed_user, row, card, amount, on):
    """:func:`swipe_charge` of *amount* at Kroger on *on*, the bank not yet seen to take it."""
    swipe_charge(seed_user, row, card, Charge("Kroger", amount, on))


def buy_each(seed_user, seed_periods, card, *purchases):
    """Each of *purchases*, ``(paycheck, amount, day)``, bought on *card* from an envelope of its
    own in *seed_periods* that holds it exactly."""
    for paycheck, amount, day in purchases:
        envelope = groceries_envelope(
            seed_user, seed_periods[paycheck], amount, name=f"Groceries {day:%b %d}",
        )
        swipe_card(seed_user, envelope, card, amount, day)


def swiped_from_checking(seed_user, seed_periods, card, on, amount="55.00"):
    """*amount* of the $500.00 checking envelope bought on *card* on *on*, not yet posted."""
    row = groceries_envelope(seed_user, seed_periods[1], "500.00")
    swipe_card(seed_user, row, card, amount, on)
    return only_purchase_on(card)


def envelope_on_card(seed_user, seed_periods, card, *purchases):
    """One envelope on *card* holding each purchase ``(amount, made_on, posted_on)``, committed.

    Budgeted at what they net to, so it holds nothing back and only its
    movements move the card.  A negative amount is a refund; ``posted_on``
    ``None`` is a purchase the bank has not been seen to take.
    """
    made_on = purchases[0][1]
    row = add_txn(
        db.session, seed_user, paycheck_holding(seed_periods, made_on), "Groceries",
        sum((Decimal(amount) for amount, _, _ in purchases), Decimal("0.00")),
        due_date=made_on, account=card, is_envelope=True,
    )
    for amount, on, posted_on in purchases:
        bought(row, Decimal(amount), on, bank_day=posted_on)
    db.session.commit()


def bill_paid_by_card(seed_user, card, period, item, posted_on):
    """*item*, a bill paid with *card* on its day, whose line the card posted later, committed."""
    bill = add_txn(
        db.session, seed_user, period, item.name, Decimal(item.amount),
        due_date=item.on, account=card,
    )
    # A file that stops the day it posted: one that reached the next close with no interest in it
    # would say the card had charged none.
    line = a_bank_line(
        seed_user, an_import(seed_user, card, declared=(item.on, posted_on)),
        amount=-Decimal(item.amount), posted_on=posted_on,
    )
    db.session.commit()
    matched(line, paid(bill, on=item.on))
    db.session.commit()


def pharmacy_row(seed_user, period, on, *, amount="55.00", **planned):
    """The $55.00 Pharmacy row planned in *period*, dated *on*, committed.

    *planned* is ``add_txn``'s own: the ``account`` it is planned on, ``is_income``.
    """
    row = add_txn(
        db.session, seed_user, period, "Pharmacy", Decimal(amount),
        due_date=on, **planned,
    )
    db.session.commit()
    return row


def press_credit(row, **kwargs):
    """Press Credit on *row* and commit; return its payment on the card, read fresh."""
    transaction_service.mark_as_credit(row, **kwargs)
    db.session.commit()
    return payment_read_fresh(row)


def payment_read_fresh(row):
    """*row*'s one payment, read fresh."""
    db.session.expire_all()
    return event_of(row)


def pharmacy_put_on_the_card(seed_user, seed_periods, on):
    """The $55.00 :func:`pharmacy_row`, dated *on* in the Jan 16 paycheck, put on the card."""
    return press_credit(pharmacy_row(seed_user, seed_periods[1], on))


def only_row_on(card):
    """The one row on *card*, re-read."""
    db.session.expire_all()
    return db.session.query(Transaction).filter_by(account_id=card.id).one()


def only_purchase_on(card):
    """The one purchase on *card*, as it is stored now."""
    [swipe] = [
        one for one in all_events() if card.id in {side.account_id for side in one.sides}
    ]
    return swipe


def visa_at_29_owing_800(seed_user, seed_periods, card=None):
    """The card at 29%, $800.00 bought on it Jan 3 and posted that day."""
    card = at_29_percent(card or a_visa(seed_user))
    post_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    return card


def card_with_a_cycle_of_charges(seed_user, seed_periods):
    """task#5609's example: three charges this cycle, and what is not one.

    $800 Jan 3 (the Jan 5 statement's); Gas, $40, recorded as moved Jan 6;
    Groceries, $100 Jan 12, and Books, $20 Feb 5, the closing day, planned; a
    $15 refund Jan 10 (no charge); Dinner, $30 on Feb 6, the day after the close
    (the next cycle's).

    Returns:
        The card.
    """
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    place_charge(
        seed_user, card, seed_periods[0], Charge("Gas", "40.00", date(2026, 1, 6)),
        status_enum=StatusEnum.DONE, settled_amount=Decimal("40.00"),
        settled_on=date(2026, 1, 6),
    )
    plan_charge(seed_user, card, seed_periods[0], "100.00", date(2026, 1, 12))
    add_txn(
        db.session, seed_user, seed_periods[0], "Visa refund",
        Decimal("15.00"), is_income=True, due_date=date(2026, 1, 10),
        account=card,
    )
    db.session.commit()
    place_charge(seed_user, card, seed_periods[2], Charge("Books", "20.00", date(2026, 2, 5)))
    place_charge(seed_user, card, seed_periods[2], Charge("Dinner", "30.00", date(2026, 2, 6)))
    return card
