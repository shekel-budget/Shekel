"""
Shekel Budget App -- the day a card payment was sent is asked once for a page of them

A payment into a card is in the card's balance from the day the card's own line says it was
sent (step#6768), which one query reads off the lines.  The accepted list and the page that
offers an import's delete read many matches, so they ask it for all of them at once
(step#6233): a card with a year of payments costs what a card with one does.

Every door to a payment also answers the same day, whichever way a caller reached it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.services.money_moved import moved_on, payment_of, share_of, shares_of
from app.services.statement_match import accepted_register, undo_plans
from tests._card_payments import one_off_payment, settle_payment
from tests._card_terms import a_visa
from tests._events import matched
from tests._made_transfers import make_transfer
from tests._review_pass import accepted_acts
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import capture_sql_statements


def _jan(day):
    """A day of January 2026."""
    return date(2026, 1, day)


@pytest.fixture(name="card")
def _the_card(seed_user):
    """The owner's card."""
    return a_visa(seed_user)


def _its_line(seed_user, card, sent, amount):
    """The card's own line for money sent on *sent* and posted the day after."""
    line = a_bank_line(
        seed_user, an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount=amount, posted_on=_jan(sent + 1), transaction_on=_jan(sent),
        description="CAPITAL ONE MOBILE PYMT", merchant="CAPITAL ONE MOBILE PYMT",
    )
    db.session.commit()
    return line


def _a_matched_payment(seed_user, seed_periods, card, sent):
    """A payment marked Paid on the day it was *sent*, matched to the card's line.

    Of $200.00 and the day's number in cents, since two one-time transfers of one
    paycheck between the same accounts cannot be for the same amount.
    """
    amount = f"200.{sent}"
    payment = one_off_payment(seed_user, card, seed_periods[1], amount, _jan(sent))
    settle_payment(payment, _jan(sent))
    matched(_its_line(seed_user, card, sent, amount), payment)
    db.session.commit()
    return payment


def _lines_read(read):
    """How many statements of *read*'s name the bank's lines, and what it answers."""
    db.session.expire_all()
    answer, statements = capture_sql_statements(read)
    return sum("bank_statement_lines" in sql for sql, _ in statements), answer


def test_every_door_to_a_payment_says_the_day_it_was_sent(seed_user, seed_periods, card):
    """The account's load, the payment by its id, and the payment of the transfer in hand."""
    payment = _a_matched_payment(seed_user, seed_periods, card, 17)
    (loaded,) = moved_on(card.id, seed_user["scenario"].id)
    entry = loaded.plan.record

    said = {
        "the account's load": loaded,
        "by its id": shares_of((loaded.side.id,))[loaded.side.id],
        "the record in hand": share_of(entry),
        "the plan in hand": payment_of(loaded.plan),
    }

    assert loaded.plan.transfer.id == payment.id
    assert {door: share.side.sent_on for door, share in said.items()} == dict.fromkeys(
        said, _jan(17),
    )


def test_the_accepted_list_asks_once_for_all_of_a_cards_payments(
    seed_user, seed_periods, card,
):
    """The bank's lines are read as often for four payments on the list as for one."""
    owner_id, card_id = seed_user["user"].id, card.id

    def listed():
        return accepted_register(owner_id, card_id)

    _a_matched_payment(seed_user, seed_periods, card, 17)
    with_one, _ = _lines_read(listed)
    for sent in (18, 19, 20):
        _a_matched_payment(seed_user, seed_periods, card, sent)
    with_four, _ = _lines_read(listed)

    assert with_four == with_one


@pytest.mark.usefixtures("seed_periods")
def test_what_an_imports_delete_would_undo_asks_once_for_all_of_them(seed_user, card):
    """Three transfers made from the card's own lines cost what one does, each worth $200.00."""
    owner_id, card_id, checking = seed_user["user"].id, card.id, seed_user["account"]

    def made(sent):
        make_transfer(
            seed_user, _its_line(seed_user, card, sent, "200.00"), checking, account=card,
        )
        db.session.commit()

    def undone():
        return undo_plans(owner_id, card_id, {act: (act,) for act in acts})

    made(17)
    acts = {act.match_id for act in accepted_acts(seed_user, card)}
    with_one, _ = _lines_read(undone)
    made(18)
    made(19)
    acts = {act.match_id for act in accepted_acts(seed_user, card)}
    with_three, planned = _lines_read(undone)

    assert [plan.removed_cash for plan in planned.values()] == [Decimal("200.00")] * 3
    assert with_three == with_one
