"""
Shekel Budget App -- Reconcile is not Done over a card's bill dated after its last statement

Step#4601's task#7052 (task#3315): a dated bill on a card is owed from its date, marked
paid or not (ruling#2926), so it is a record of the card's books on that day.  The
Reconcile page may not say Done while the books hold a record no statement has reached
(ruling#2346), and it said so over a bill nobody had marked, because the last record was
read off settled rows and typed balances alone
(:func:`app.services.balance_at.cash_last_record_on`).

**The example.**  The Visa's books open owing $0.00.  A $50.00 bill dated Jan 3 is
matched to the one line of a statement running Jan 2 to 5 and ending on -$50.00, so with
nothing else on the card the page says Done.  Read Jan 22.  An $800.00 bill dated Jan 8 is
then owed from Jan 8, three days past the statement.  **The failing control** is the
unmarked one: until this task its last record was Jan 3 and the page said Done.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services import bank_agreement
from app.services.balance_at import BalanceContext, cash_last_record_on
from app.services.statement_match import Tab, reconcile_page
from tests._events import matched
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _envelope, _swipe
from tests.test_services.test_books_vs_bank_names_what_waits import _line_on
from tests.test_services.test_card_interest_for_a_cycle import _at_29
from tests.test_services.test_card_payment_price import (
    _card,
    _one_off,
    _spend,
    _spent,
)
from tests.test_services.test_statement_import._placement_builder import _seed_import
from tests.test_services.test_statement_match._builders import a_scope

_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_8 = date(2026, 1, 8)
_JAN_22 = date(2026, 1, 22)
_JAN_25 = date(2026, 1, 25)
_FEB_5 = date(2026, 2, 5)
_ZERO = Decimal("0.00")


@pytest.fixture(name="card")
def _agreed_through_jan_5(seed_user, seed_periods):
    """The Visa, its $50.00 bill matched to its one statement's one line."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "50.00", _JAN_3)
    bill = db.session.query(Transaction).filter_by(account_id=card.id).one()
    _seed_import(
        db, card, stated="-50.00", effective_on=_JAN_5, proved=True,
        lines=[(_JAN_3, "-50.00")], period=(_JAN_2, _JAN_5), file_name="jan.ofx",
    )
    db.session.flush()
    matched(_line_on(card, _JAN_3), bill)
    db.session.commit()
    return card


def _page(seed_user, card):
    """The Reconcile page's figures for *card*, read Jan 22."""
    agreement = bank_agreement.bank_agreement(
        card, BalanceContext.build(seed_user["user"].id, as_of=_JAN_22),
    )
    return reconcile_page(a_scope(seed_user, card), agreement, Tab.TO_EXPLAIN)


@pytest.mark.parametrize("record", [_spend, _spent], ids=["unmarked", "marked"])
def test_a_bill_dated_after_the_statement_holds_done(
    seed_user, seed_periods, card, record,
):
    """$800.00 dated Jan 8: Jan 6, 7 and 8 unpriced, the records through Jan 8, not Done.

    The figures stay the statement's own day's: -$50.00 on both sides on Jan 5, off by
    $0.00, nothing to explain.
    """
    record(seed_user, card, seed_periods[0], "800.00", _JAN_8)

    page = _page(seed_user, card)

    assert (page.hero.day, page.hero.bank, page.hero.books, page.hero.off_by) == (
        _JAN_5, Decimal("-50.00"), Decimal("-50.00"), _ZERO,
    )
    assert (page.hero.records_through, page.hero.unpriced_after) == (_JAN_8, 3)
    assert page.hero.to_explain == 0
    assert page.is_done is False


def _nothing_more(_seed_user, _seed_periods, _card_):
    """Nothing beside the matched bill."""


def _a_purchase_waiting_to_post(seed_user, seed_periods, card):
    """$55.00 bought on the card Jan 8 from an envelope, not seen to post."""
    _swipe(seed_user, _envelope(seed_user, seed_periods[0], "500.00"), card, "55.00", _JAN_8)


def _a_bill_still_to_come(seed_user, seed_periods, card):
    """$800.00 dated Jan 25, after the day the page is read."""
    _spend(seed_user, card, seed_periods[1], "800.00", _JAN_25)


def _a_bill_of_nothing(seed_user, seed_periods, card):
    """A $0.00 bill dated Jan 8, which moves nothing."""
    _spend(seed_user, card, seed_periods[0], "0.00", _JAN_8)


def _an_unpaid_payment(seed_user, seed_periods, card):
    """$100.00 to the card dated Jan 8 and not marked paid, so still to be sent (ruling#6503)."""
    _one_off(seed_user, card, seed_periods[0], "100.00", _JAN_8)


@pytest.mark.parametrize("beside", [
    _nothing_more, _a_purchase_waiting_to_post, _a_bill_still_to_come,
    _a_bill_of_nothing, _an_unpaid_payment,
])
def test_what_does_not_hold_done(seed_user, seed_periods, card, beside):
    """None of these is a record past the statement: the last is Jan 3, and the page says Done."""
    beside(seed_user, seed_periods, card)
    db.session.commit()

    page = _page(seed_user, card)

    assert (page.hero.records_through, page.hero.unpriced_after) == (None, 0)
    assert page.is_done is True


def test_worked_out_interest_is_a_record_on_its_closing_day(seed_user, seed_periods):
    """At 29%, $800.00 of Jan 3 never paid is charged interest at the Feb 5 close.

    Read Feb 4 the last record is the purchase's Jan 3; read on the closing day it is
    Feb 5, a day the card's books move on and only a later statement can price.
    """
    card = _at_29(_card(seed_user))
    _spent(seed_user, card, seed_periods[0], "800.00", _JAN_3)

    assert [
        cash_last_record_on(card, BalanceContext.build(card.user_id, as_of=day))
        for day in (date(2026, 2, 4), _FEB_5)
    ] == [_JAN_3, _FEB_5]
