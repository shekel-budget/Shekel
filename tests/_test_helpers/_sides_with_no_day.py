"""Paid transfers in every state a side nobody gave a day can be worked out from (step#7250).

Written straight to the tables, since most are reached only by a run of saves over some
days.  The reader's test and the migration's both ask what :mod:`tests._events` works out for
each, which is written apart from the app's rule.
"""

import json
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from itertools import product
from typing import NamedTuple

from sqlalchemy import text

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import Account
from app.models.transfer_template import TransferTemplate

from ._accounts import create_account_via_service
from ._anchors import append_balance_assertion
from ._settle_days_and_sides import settled_day_basis_id
from ._transfers import create_settled_transfer

#: The days a balance is typed for the card, counted from the day its books open.  Two on
#: one day, so that which of them a payment came after is told by the row and not the day.
_TYPED_ON = (3, 6, 6, 10)


class _Due(NamedTuple):
    """When a payment is due.

    Attributes:
        given: The day somebody gave it, counted as :data:`_TYPED_ON` is, or ``None``.
        is_placed: Whether a definition placed it: with no day given it is then due on its
            paycheck's first day, or the day it came onto the card where that is later.
        came_on: That day, or ``None``.
    """

    given: int | None = None
    is_placed: bool = False
    came_on: int | None = None


#: Due on no day, on one the card's books cannot hold, and on three they can, one of them a
#: day a balance closes; then given none, by the paycheck and by the day it came on.
_DUE = (
    _Due(), _Due(0), _Due(3), _Due(5), _Due(9),
    _Due(is_placed=True), _Due(is_placed=True, came_on=4),
)



class _Left(NamedTuple):
    """When the money left checking, in days counted as :data:`_TYPED_ON` is.

    Attributes:
        paid_on: The day Paid was pressed.
        known: How checking knows the day it left, or ``None`` where nobody said one.
        on: That day, where it is not the day Paid was pressed.
    """

    paid_on: int
    known: SettledDayBasisEnum | None = None
    on: int | None = None


#: Nothing said, paid on each of four days; a day known each way; and two the bank took it days
#: after Paid was pressed, with a balance typed for the card between.
_LEFT = (
    *(_Left(paid_on) for paid_on in (2, 5, 8, 11)),
    _Left(5, SettledDayBasisEnum.OBSERVED),
    _Left(5, SettledDayBasisEnum.ENTERED),
    _Left(8, SettledDayBasisEnum.ASSERTED),
    _Left(5, SettledDayBasisEnum.OBSERVED, on=8),
    _Left(8, SettledDayBasisEnum.OBSERVED, on=11),
)


class SidesWithNoDay(NamedTuple):
    """The transfers planted, and the two accounts they run between.

    Attributes:
        checking: The bank account.
        card: The credit card.
        transfer_ids: Every transfer, the card's side of each holding no day.
    """

    checking: Account
    card: Account
    transfer_ids: list[int]


def _copy_of(table, row_id, **changes):
    """Insert a copy of *table*'s row *row_id* with *changes*; return its id."""
    return db.session.execute(
        text(
            f"INSERT INTO budget.{table} SELECT (jsonb_populate_record("
            f"NULL::budget.{table}, to_jsonb(x) || CAST(:changes AS jsonb) || "
            "jsonb_build_object('id', "
            f"nextval(pg_get_serial_sequence('budget.{table}', 'id'))))).* "
            f"FROM budget.{table} x WHERE x.id = :id RETURNING id"
        ),
        {"id": row_id, "changes": json.dumps(changes, default=str)},
    ).scalar_one()


def _record_id(link, transfer_id):
    """The id of the record that names *transfer_id* by its column *link*."""
    return db.session.execute(
        text(f"SELECT id FROM budget.transaction_entries WHERE {link} = :id"),
        {"id": transfer_id},
    ).scalar_one()


def plant_sides_with_no_day(seed_user, paycheck) -> SidesWithNoDay:
    """Store one paid transfer into a card for each state, and commit.

    Every mix of the day it is due, the balance typed for the card that it came after, and
    what checking says of it.  The app writes the first, and the rest are its rows with the
    state's own columns.  None leaves the card: the app refuses that one
    (``transfer_service._validation``).

    Args:
        seed_user: The owner's bundle.
        paycheck: The paycheck they are all in, one after the owner's first.
    """
    checking = seed_user["account"]
    # A day before the paycheck, so its first day is one the card's books hold.
    opened_on = paycheck.start_date - timedelta(days=1)
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Every state",
        anchor_balance=Decimal("0.00"), observed_on=opened_on,
    )
    balances = [
        append_balance_assertion(
            db.session, card, "-1000.00",
            datetime.combine(opened_on + timedelta(days=after), time(18), timezone.utc),
        ).id
        for after in _TYPED_ON
    ]
    first = create_settled_transfer(
        seed_user, db.session, checking, card, paycheck,
        amount=Decimal("9999.00"), settled_on=opened_on + timedelta(days=2),
    ).id
    definition = TransferTemplate(
        user_id=checking.user_id, name="Every state",
        newest_from_account_id=checking.id, newest_to_account_id=card.id,
    )
    db.session.add(definition)
    db.session.flush()
    left, reached = (
        _record_id(link, first) for link in ("expense_transfer_id", "income_transfer_id")
    )
    planted = []
    for amount, (due, after, left_on) in enumerate(
        product(_DUE, (None, *balances), _LEFT), start=1,
    ):
        paid_on = opened_on + timedelta(days=left_on.paid_on)
        bank_day = None if left_on.known is None else opened_on + timedelta(
            days=left_on.paid_on if left_on.on is None else left_on.on,
        )
        planted.append(_copy_of(
            "transfers", first, amount=amount, name=f"State {amount}", after_balance_id=after,
            due_date=None if due.given is None else opened_on + timedelta(days=due.given),
            on_card_from=None if due.came_on is None else opened_on + timedelta(days=due.came_on),
            **({} if not due.is_placed else {
                "transfer_template_id": _copy_of(
                    "transfer_templates", definition.id, name=f"Definition {amount}",
                ),
                "series_number": 1,
            }),
        ))
        _copy_of(
            "transaction_entries", left, expense_transfer_id=planted[-1], purchased_on=paid_on,
            settled_on=bank_day,
            settled_day_basis_id=(
                None if left_on.known is None else settled_day_basis_id(left_on.known)
            ),
        )
        _copy_of(
            "transaction_entries", reached, income_transfer_id=planted[-1],
            purchased_on=paid_on,
        )
    db.session.commit()
    return SidesWithNoDay(checking, card, planted)
