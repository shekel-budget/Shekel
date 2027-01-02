"""One paid item of each kind, its page and its page's Save (step#6229).

Read by ``test_the_paid_page_by_kind`` (what each page draws and its button
does) and ``test_an_undo_saves_what_the_page_holds`` (what an Undo does with
what was typed).

**The figures**, one paycheck, every payment on its payday:

* **bill** and **card**: Electric, planned $115.00, $120.00 paid, from Checking
  or on the Visa;
* **deposit**: Paycheck, planned $2,000.00, $2,015.40 received into Checking;
* **envelope**: Groceries, planned $400.00, three purchases, $142.75 + $61.05 +
  $147.40 = $351.20, so 400.00 - 351.20 = $48.80 left;
* **transfer**: $500.00 from Checking to Savings.
"""

import re
from datetime import timedelta
from decimal import Decimal

from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transaction_service, transfer_service
from tests import _events
from tests._cards import add_card, add_savings
from tests._events import events_of, payment_of
from tests._statement_forms import form_fields
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    create_transfer,
    derived_span,
    generate_row_of,
    make_expense_template,
)

#: The paycheck ``seed_periods_today`` puts today in.
NOW = 4
KINDS = ("bill", "card", "deposit", "envelope", "transfer")
BOUGHT = ("142.75", "61.05", "147.40")


def status_id_of(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def payday_of(periods):
    """The first day of the paycheck holding today."""
    return derived_span(periods[NOW]).start_date


def planned_row(seed_user, periods, name, amount, **facts):
    """A one-off named *name* planned at *amount* on the payday, committed."""
    row = add_txn(
        db.session, seed_user, periods[NOW], name, Decimal(amount),
        due_date=payday_of(periods), **facts,
    )
    db.session.commit()
    return row


def envelope_with(seed_user, periods, bought=BOUGHT):
    """Groceries, planned $400.00 and repeating, with *bought* purchased on the payday."""
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="400.00", name="Groceries",
            category_key="Groceries", is_envelope=True,
        ),
        periods[NOW],
    )
    for amount in bought:
        _events.bought(row, Decimal(amount), payday_of(periods))
    db.session.commit()
    return row


def mark_paid(row, day, *, figure=None, card=None):
    """Mark *row* paid on *day*, at *figure* and on *card* where named; commit and return it."""
    transaction_service.settle_transaction(
        row, settle_day=an_entered_day(day),
        submitted=None if figure is None else Decimal(figure),
        tender_account_id=None if card is None else card.id,
    )
    db.session.commit()
    return row


def paid_transfer(seed_user, periods, *, left_on=None):
    """The $500.00 transfer, paid; both sides on the payday, or leaving Checking on *left_on*."""
    savings = add_savings(seed_user, observed_on=payday_of(periods) - timedelta(days=30))
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, periods[NOW], Decimal("500.00"),
        due_date=payday_of(periods),
    )
    db.session.commit()
    payday = payday_of(periods)
    transfer_service.settle_transfer(xfer.id, xfer.user_id, side_days=(
        transfer_service.SideDay(xfer.from_account_id, an_entered_day(left_on or payday)),
        transfer_service.SideDay(xfer.to_account_id, an_entered_day(payday)),
    ))
    db.session.commit()
    return xfer


def one_paid(kind, seed_user, periods):
    """The paid item of *kind*, by the figures above."""
    day = payday_of(periods)
    if kind == "bill":
        return mark_paid(
            planned_row(seed_user, periods, "Electric", "115.00"), day, figure="120.00",
        )
    if kind == "card":
        card = add_card(seed_user)
        row = planned_row(seed_user, periods, "Electric", "115.00")
        transaction_service.mark_as_credit(row, day=day)
        db.session.commit()
        transaction_service.apply_requested_status(
            row, row.status_id,
            stated=transaction_service.StatedRecord(figure=Decimal("120.00")),
        )
        db.session.commit()
        assert payment_of(row).side.account_id == card.id
        return row
    if kind == "deposit":
        return mark_paid(
            planned_row(seed_user, periods, "Paycheck", "2000.00", is_income=True), day,
            figure="2015.40",
        )
    if kind == "envelope":
        return mark_paid(envelope_with(seed_user, periods), day)
    return paid_transfer(seed_user, periods)


def doors_of(item):
    """``(its page's address, its Save's address)``."""
    if isinstance(item, Transfer):
        return f"/transfers/{item.id}/full-edit", f"/transfers/instance/{item.id}"
    return f"/transactions/{item.id}/full-edit", f"/transactions/{item.id}"


def page_of(client, item, query=""):
    """*item*'s page."""
    response = client.get(doors_of(item)[0] + query)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def paid_on_box(page):
    """What the page's one box for the day it was paid posts as: a bill's names its payment."""
    (name,) = re.findall(r'<input type="date" name="(paid_on[^"]*)"', page)
    return name


def save_page(client, item, **typed_over):
    """The page's Save as a browser posts it, *typed_over* its boxes."""
    fields = form_fields(page_of(client, item), doors_of(item)[1], attribute="hx-patch")
    sent = [pair for pair in fields if pair[0] not in typed_over]
    return client.patch(
        doors_of(item)[1], data=MultiDict([*sent, *typed_over.items()]),
    )


def fresh(item):
    """*item* read again from the database."""
    db.session.expire_all()
    return db.session.get(type(item), item.id)


def holds_a_payment(item):
    """Whether *item* holds a payment of its own."""
    if isinstance(item, Transfer):
        return bool(events_of(item))
    return payment_of(item) is not None
