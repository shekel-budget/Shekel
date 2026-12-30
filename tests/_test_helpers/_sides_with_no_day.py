"""Paid transfers in every state a side nobody gave a day can be worked out from (step#7250).

Written straight to the tables, since most are reached only by a run of saves over some
days.  The reader's test asks what :mod:`tests._events` works out for each, which is written
apart from the app's rule.
"""

import json
from datetime import date, datetime, time, timedelta, timezone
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
from ._matches import a_match_of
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
    # The columns the database works out for itself take no value.
    given = ", ".join(db.session.execute(text(
        "SELECT quote_ident(attname) FROM pg_attribute WHERE attrelid = CAST(:named AS regclass) "
        "AND attnum > 0 AND NOT attisdropped AND attgenerated = '' ORDER BY attnum"
    ), {"named": f"budget.{table}"}).scalars())
    return db.session.execute(
        text(
            f"INSERT INTO budget.{table} ({given}) SELECT {given} FROM jsonb_populate_record("
            f"NULL::budget.{table}, (SELECT to_jsonb(x) FROM budget.{table} x WHERE x.id = :id) "
            "|| CAST(:changes AS jsonb) || jsonb_build_object('id', "
            f"nextval(pg_get_serial_sequence('budget.{table}', 'id')))) RETURNING id"
        ),
        {"id": row_id, "changes": json.dumps(changes, default=str)},
    ).scalar_one()


def _the_one(table, column, value):
    """The id of the one row of *table* whose *column* is *value*."""
    return db.session.execute(
        text(f"SELECT id FROM budget.{table} WHERE {column} = :value"), {"value": value},
    ).scalar_one()


class _Copied(NamedTuple):
    """The rows each state is a copy of, by id, and the day its days are counted from.

    Attributes:
        transfer: A transfer the app paid.
        event: The event of its money.
        left: The side it left checking by.
        reached: The side it reached the card by.
        share: How much it moved.
        definition: The repeating transfer a placed one is made by.
        opened_on: The day the card's books open.
        balances: The balance typed for checking on each day a tick names, by day.
    """

    transfer: int
    event: int
    left: int
    reached: int
    share: int
    definition: int
    opened_on: date
    balances: dict[int, int]

    def day(self, after):
        """The day *after* that many days, or ``None`` for ``None``."""
        return None if after is None else self.opened_on + timedelta(days=after)

    def plant(self, number, due, after_balance_id, left):
        """Store the payment number *number* in one state, its amount too; return its id.

        Args:
            number: Which payment it is, from 1.
            due: The :class:`_Due` it is due by.
            after_balance_id: The balance typed for the card that it came after, or ``None``.
            left: The :class:`_Left` checking says of it.
        """
        placed_by = {} if not due.is_placed else {
            "transfer_template_id": _copy_of(
                "transfer_templates", self.definition, name=f"Definition {number}",
            ),
            "series_number": 1,
        }
        planted = _copy_of(
            "transfers", self.transfer, amount=number, name=f"State {number}",
            due_date=self.day(due.given), on_card_from=self.day(due.came_on), **placed_by,
        )
        bank_day = left.paid_on if left.on is None else left.on
        ticked = left.known is SettledDayBasisEnum.ASSERTED
        event = _copy_of(
            # A tick is the whole of what was said of it, so nobody gave a day.
            "financial_events", self.event, transfer_id=planted,
            occurred_on=None if ticked else self.day(left.paid_on),
        )
        _copy_of("financial_event_shares", self.share, event_id=event, amount=number)
        side = _copy_of(
            "financial_event_sides", self.left, event_id=event, from_transfer_id=planted,
            stated_bank_day=(
                self.day(bank_day) if left.known is SettledDayBasisEnum.ENTERED else None
            ),
            in_balance_id=self.balances[bank_day] if ticked else None,
        )
        _copy_of(
            "financial_event_sides", self.reached, event_id=event, to_transfer_id=planted,
            after_balance_id=after_balance_id,
        )
        if left.known is SettledDayBasisEnum.OBSERVED:
            a_match_of(side, on=self.day(bank_day))
        return planted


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

    def typed(account, after):
        """The id of a balance typed for *account* that many days after the books open."""
        return append_balance_assertion(
            db.session, account, "-1000.00",
            datetime.combine(opened_on + timedelta(days=after), time(18), timezone.utc),
        ).id

    balances = [typed(card, after) for after in _TYPED_ON]
    first = create_settled_transfer(
        seed_user, checking, card, paycheck,
        amount=Decimal("9999.00"), settled_on=opened_on + timedelta(days=2),
    ).id
    definition = TransferTemplate(
        user_id=checking.user_id, name="Every state",
        newest_from_account_id=checking.id, newest_to_account_id=card.id,
    )
    db.session.add(definition)
    db.session.flush()
    event = _the_one("financial_events", "transfer_id", first)
    copied = _Copied(
        transfer=first, event=event,
        left=_the_one("financial_event_sides", "from_transfer_id", first),
        reached=_the_one("financial_event_sides", "to_transfer_id", first),
        share=_the_one("financial_event_shares", "event_id", event),
        definition=definition.id, opened_on=opened_on,
        balances={
            left.paid_on: typed(checking, left.paid_on) for left in _LEFT
            if left.known is SettledDayBasisEnum.ASSERTED
        },
    )
    planted = [
        copied.plant(number, *state)
        for number, state in enumerate(product(_DUE, (None, *balances), _LEFT), start=1)
    ]
    db.session.commit()
    return SidesWithNoDay(checking, card, planted)
