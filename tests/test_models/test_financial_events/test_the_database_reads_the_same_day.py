"""``budget.side_stated_day`` and ``money_moved.day_given`` answer one day for one side.

The database's rules on days read what an owner said in SQL and every page reads it in Python, so
the two are asked of the same rows here, over every state two days and two ticks can make: a rule
that read another day than the page shows would refuse what the page allows.  The bank's line is
the page's alone, since no rule holds one, so no state here has one on the side it asks of.

**They part in one place, on purpose** (``money_moved/_given.py``): a card payment ticked on the
card's own list is read on the payment's own date, and the database dates it by the balance.  That
day is never the later of the two.
"""

from collections import Counter
from datetime import date
from decimal import Decimal
from itertools import product
from typing import NamedTuple

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.extensions import db
from app.models.financial_event import EventSide
from app.services.money_moved import day_given
from app.services.opening_service import BooksOpening, apply_opening_restatement
from app.services.typed_balances import governing_openings
from tests._card_terms import a_visa
from tests._events import bought, paid, transferred
from tests._ledger_rows import an_assertion
from tests._test_helpers import (
    constraint_name_from,
    create_account_of_type,
    create_envelope_txn,
    create_transfer,
    generate_row_of,
    make_expense_template,
)

_JAN_2, _JAN_5, _JAN_6, _JAN_7, _JAN_8, _JAN_9, _JAN_10 = (
    date(2026, 1, day) for day in (2, 5, 6, 7, 8, 9, 10)
)

#: The rules that may refuse a state: it then has no day to compare.
_MAY_REFUSE = {
    "ck_financial_events_knows_a_day", "ck_financial_events_spent_by_its_stated_day",
    "ck_side_after_books_open",
}

_STATE = text(
    "UPDATE budget.financial_event_sides SET stated_bank_day = :stated, in_balance_id = :balance "
    "WHERE id = :side"
)


class Recorded(NamedTuple):
    """One event: what it is, its id, and each of its sides with the balances it may name."""

    what: str
    event_id: int
    sides: list[tuple[int, tuple[int, int]]]


_HAPPENED = text("UPDATE budget.financial_events SET occurred_on = :day WHERE id = :event")


def _two_balances(seed_user, account, typed_on):
    """The ids of the balance *account*'s books opened with on Jan 2 and of one of *typed_on*."""
    apply_opening_restatement(account=account, opening=BooksOpening(
        opened_on=_JAN_2, equity=Decimal("0.00"), rewards=None,
    ))
    opened_with = governing_openings({account.id})[account.id].balance_id
    assert opened_with is not None
    return opened_with, an_assertion(seed_user, observed_on=typed_on, account=account).id


@pytest.fixture(name="recorded")
def _recorded(seed_user, seed_periods):
    """One event of each kind, all of Jan 6, and two balances of each account.

    The one its books opened with on Jan 2, and one typed for Jan 8 on Checking, Jan 9 on the card
    and Jan 10 on Savings.
    """
    checking, period = seed_user["account"], seed_periods[1]
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings", observed_on=_JAN_2,
    )
    card = a_visa(seed_user)
    balances = {
        account.id: _two_balances(seed_user, account, on)
        for account, on in ((checking, _JAN_8), (savings, _JAN_10), (card, _JAN_9))
    }
    envelope = create_envelope_txn(
        seed_user, db.session, period, "Groceries", Decimal("200.00"),
    )
    bill = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="120.00", name="Rent", category_key="Rent",
        ),
        period,
    )
    swept, owed = (
        create_transfer(seed_user, checking, to, period, amount=Decimal("300.00"))
        for to in (savings, card)
    )
    owed.stated_due_date = _JAN_5
    ids = {
        "a purchase on checking": bought(envelope, Decimal("25.00"), _JAN_6).ref,
        "a purchase on the card": bought(envelope, Decimal("30.00"), _JAN_6, account=card).ref,
        "a payment": paid(bill, on=_JAN_6).ref,
    }
    for transfer in (swept, owed):
        transferred(transfer, on=_JAN_6)
    db.session.commit()
    events = {
        name: db.session.get(EventSide, side_id).event for name, side_id in ids.items()
    } | {"money to savings": swept.event, "a card payment": owed.event}
    return [
        Recorded(what, event.id, [
            (side.id, balances[side.account_id]) for side in event.sides
        ])
        for what, event in events.items()
    ]


def _days(side_ids):
    """What the database and the page each read of *side_ids*, as they now stand."""
    db.session.expire_all()
    in_sql = [
        db.session.execute(text("SELECT budget.side_stated_day(:id)"), {"id": side_id}).scalar()
        for side_id in side_ids
    ]
    given = [day_given(db.session.get(EventSide, side_id)) for side_id in side_ids]
    return list(zip(in_sql, (None if one is None else one.day for one in given), strict=True))


def _states(one):
    """Every state of *one*'s sides that is stored, with the day or two it then reads.

    A day the owner gave its bank (Jan 7 or none) and a balance that had it (either or none) on
    each side, and the day it happened said or not.
    """
    said = [list(product((None, _JAN_7), (None, *balances))) for _, balances in one.sides]
    for happened_on, *each in product((_JAN_6, None), *said):
        with db.session.begin_nested() as state:
            try:
                db.session.execute(_HAPPENED, {"day": happened_on, "event": one.event_id})
                for (side_id, _), (stated, balance_id) in zip(one.sides, each, strict=True):
                    db.session.execute(
                        _STATE, {"stated": stated, "balance": balance_id, "side": side_id},
                    )
                db.session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            except DBAPIError as refused:
                assert constraint_name_from(refused) in _MAY_REFUSE, str(refused)
                state.rollback()
                continue
            yield (happened_on, *each), _days([side_id for side_id, _ in one.sides])
            state.rollback()


def test_every_state_reads_one_day(recorded):
    """The five kinds of money, over every state the database stores of each.

    One side makes 2 x 3 = 6 states, and the day it happened, said or not, twice that.  Of a
    purchase's 12, one says no day at all, and the opening balance's tick alone two more: nothing
    is recorded on the day the books open.  On a card that tick reads the day it was bought, so
    only the one with no such day goes.  Of a transfer's 72 the one with no day goes.

    The card payment is read on its own date where the card's list alone says a day: on the card's
    side with Checking's silent or in its opening balance, and on both with both ticked.
    """
    read = Counter()
    for one in recorded:
        for state, days in _states(one):
            read[one.what] += 1
            for in_sql, on_the_page in days:
                if one.what == "a card payment" and in_sql != on_the_page:
                    # Read on its own date, Jan 5 (the module docstring).
                    assert on_the_page == _JAN_5 < in_sql, (one.what, state)
                    read["read on its own date"] += 1
                else:
                    assert in_sql == on_the_page, (one.what, state)

    assert read == {
        "a purchase on checking": 12 - 3, "a payment": 12 - 3, "a purchase on the card": 12 - 2,
        "money to savings": 72 - 1, "a card payment": 72 - 1, "read on its own date": 1 + 1 + 2,
    }
