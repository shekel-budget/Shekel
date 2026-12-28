"""The card, and the old shape on it, that every module of this package starts from."""

import pytest

from app.extensions import db
from tests._test_helpers import create_account_of_type, number_an_older_writers_rows

from ._helpers import (
    _CASH_BACK,
    _OWED,
    _STORE,
    _as_before_the_ruling,
    _filed_as_income,
    _line,
    _payment_of,
)


@pytest.fixture(autouse=True)
def _older_rows_are_numbered(app):  # pylint: disable=unused-argument
    """The revision under test writes rows that name no price series."""
    number_an_older_writers_rows(db.session)


@pytest.fixture(name="card")
def _card(app, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


@pytest.fixture(name="books")
def _books(app, seed_user, card):  # pylint: disable=unused-argument
    """The old shape: two cash-back one-offs and a deposit on the card, one on checking.

    $15.00 of cash back on day 5 and $25.00 on day 7, under both of Capital
    One's names; a $40.00 deposit from a store on day 5, which the card's
    statement does not call cash back, filed as Salary by the owner's answer;
    and $10.00 under the cash back name on checking's import, which is no
    card.
    """
    checking = seed_user["account"]
    first = _as_before_the_ruling(
        seed_user, card, _line(seed_user, card, _CASH_BACK[0], "15.00", 5),
    )
    second = _as_before_the_ruling(
        seed_user, card, _line(seed_user, card, _CASH_BACK[1], "25.00", 7),
    )
    deposit = _filed_as_income(
        seed_user, card, _line(seed_user, card, _STORE, "40.00", 5), _STORE,
    )
    on_checking = _as_before_the_ruling(
        seed_user, checking,
        _line(seed_user, checking, _CASH_BACK[0], "10.00", 5),
    )
    recorded = {
        "cash_back": (first.id, second.id),
        "payments": (_payment_of(first.id), _payment_of(second.id)),
        "one_offs": (first.template_id, second.template_id),
        "deposit": deposit.id,
        "on_checking": on_checking.id,
    }
    # Those reads opened a transaction on this session, which is not the case's
    # own: left open, it holds the definitions' table against the change of
    # columns ``_helpers._run`` makes around each step.
    db.session.commit()
    return recorded
