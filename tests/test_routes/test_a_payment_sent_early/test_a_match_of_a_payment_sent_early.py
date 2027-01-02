"""Matching a bank line to an automatic payment asks while the card's balance is unexplained.

step#7183, task#7213, by the question **ruling#6760** put on the Reconcile page.  Before, an
automatic payment was asked about only where the match writes the bank's amount over its own.  One
matched at the amount it asks was marked Paid after the card's balance without a word, though that
balance is lower than the records come to and this payment could be why.

**The example** is ``test_paid_asks_what_the_card_was_lowered_by``'s overdue one: $250.00 typed for
Jan 28 is $600.00 less than the $850.00 the records come to, Jan 16's payment was set to pay
$600.00, and it was sent on Jan 27.  By hand checking ends at 1,000 - 600 - 250 = $150.00.

The bank's amount is what was sent, so the question fills none in.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.utils.balance_predicates import is_projected
from tests._card_charges import groceries_envelope, swipe_card
from tests._card_payments import checking_and_card
from tests._cards import tick_the_purchases
from tests._events import event_of, events_of, side_on
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._reconcile_page import ReconcilePage
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import _says

from .test_one_window_after_a_cards_balance import _last_balance
from .test_the_cards_page_asks_about_a_payment import _box, _page

_JAN_10 = date(2026, 1, 10)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_FEB_13 = date(2026, 2, 13)

_ASKS = "Is this payment already in the $250.00 you typed for Jan 28?"
_UNANSWERED = "is already in the balance you typed for it for Jan 28. Nothing was changed."


@pytest.fixture(name="sent")
def _sent(card, overdue):
    """Jan 16's payment, once the ticks leave the $600.00 unexplained."""
    tick_the_purchases(card)
    return overdue


def _ends_at(seed_user, card):
    """``(checking, what the card holds)`` once every payment planned by Feb 13 is made."""
    db.session.expire_all()
    return checking_and_card(seed_user, card, _JAN_28, _FEB_13)


def _line(seed_user, amount, on=_JAN_28, account=None, **line):
    """One line of *account*'s statement, checking's where none is named, committed."""
    imported = an_import(seed_user) if account is None else an_import(
        seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )
    shown = a_bank_line(seed_user, imported, amount=amount, posted_on=on, **line)
    db.session.commit()
    return shown


def _answer(page, line, payment, already_in):
    """What choosing Yes or No on *line* sends, as the page draws it."""
    name, says = f"balance_answer-{line.id}-{payment.id}", "in-" if already_in else "out-"
    return {name: [
        value for value in page.page.choices(line.id, name) if value.startswith(says)
    ]}


def _takes_the_banks(page, line):
    """What choosing to write the bank's amount over the payment's sends, the first offered."""
    consent = f"consent-{line.id}"
    return {consent: page.page.boxes(line.id, consent)[:1]}


class TestTheBanksAmount:
    """The $600.00 as each account's statement shows it, over the $250.00 the payment asks."""

    @pytest.mark.parametrize("on_card", [False, True], ids=["checking", "card"])
    @pytest.mark.parametrize(("already_in", "ends"), [
        (True, ("150.00", "0.00")), (False, ("400.00", "350.00")),
    ])
    def test_it_is_what_was_sent(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, sent, *, on_card, already_in, ends,
    ):
        """In it, $600.00 is all explained.  Not in it, the card holds a $350.00 credit.

        1,000 - 600 = $400.00 is left where the $600.00 came after the $250.00.

        Pylint: ``too-many-arguments`` -- the example's fixtures, and the case.
        """
        line = _line(
            seed_user, "600.00" if on_card else "-600.00", account=card if on_card else None,
        )
        page = ReconcilePage(client, card if on_card else seed_user["account"])
        page.picks(line, "250.00" if on_card else "-250.00")
        assert _ASKS in page.says(line)
        assert "You sent" not in page.says(line)
        assert _UNANSWERED in page.is_refused(line, **_takes_the_banks(page, line))
        assert is_projected(sent) and not events_of(sent)

        page.matches(line, **_answer(page, line, sent, already_in))

        moved = event_of(sent)
        assert moved.amount == Decimal("600.00")
        side = side_on(moved, card)
        named = side.in_balance_id if already_in else side.after_balance_id
        assert named == _last_balance(card)
        assert _ends_at(seed_user, card) == tuple(Decimal(figure) for figure in ends)

    def test_a_line_of_an_earlier_day_answers_it(self, client, seed_user, card, sent):
        """Checking's own Jan 27 is before the Jan 28 typed, so nothing is asked."""
        line = _line(seed_user, "-600.00", on=_JAN_27)
        page = ReconcilePage(client, seed_user["account"]).picks(line, "-250.00")
        assert "Is this payment already in" not in page.says(line)

        page.matches(line, **_takes_the_banks(page, line))

        assert event_of(sent).amount == Decimal("600.00")
        assert _ends_at(seed_user, card) == (Decimal("150.00"), Decimal("0.00"))


class TestAtTheAmountItAsks:
    """``test_the_cards_page_asks_about_a_payment``'s example: Jan 30's payment, asking $250.00."""

    @pytest.mark.usefixtures("typed")
    def test_before_the_ticks_it_has_a_yes(self, client, seed_user, payment):
        """Nothing is unexplained: it asks for the $250.00 and the $650.00 not ticked, $900.00."""
        line = _line(seed_user, "-900.00")
        page = ReconcilePage(client, seed_user["account"])

        assert "Yes" in page.page.buttons(line.id)
        assert "Is this payment already in" not in page.says(line)
        assert is_projected(payment)

    @pytest.mark.usefixtures("ticked")
    def test_once_ticked_it_asks(self, client, seed_user, card, payment):
        """The bank's $250.00 is what it asks to the cent, so before this it asked nothing."""
        line = _line(seed_user, "-250.00")
        page = ReconcilePage(client, seed_user["account"])
        assert "Yes" not in page.page.buttons(line.id)
        page.picks(line, "-250.00")
        assert _ASKS in page.says(line)

        assert _UNANSWERED in page.is_refused(line)
        assert is_projected(payment)
        page.matches(line, **_answer(page, line, payment, False))

        assert event_of(payment).amount == Decimal("250.00")
        assert side_on(event_of(payment), card).after_balance_id == _last_balance(card)
        assert _box(_page(client, card)) is None, "no other payment planned could be it"


def test_a_match_beside_it_that_changes_what_is_unexplained(
    client, seed_user, seed_periods, card, sent,
):
    """The card's statement shows a $50.00 purchase of Jan 10 too, and he says Yes to that first.

    The payment's line still stands as it was drawn before, at $300.00: the $250.00 it asks and the
    $50.00 not posted yet.  Posted, the payment asks $250.00, so his press is refused with that
    figure and he makes it again.  $650.00 is then unexplained, all of it what this payment was set
    to pay, where the page asked about $600.00.  His Yes is still about this balance and the bank's
    $600.00, so it is taken, and the card's page asks about the $50.00 left:
    1,000 - 600 - 250 = $150.00.
    """
    swipe_card(
        seed_user, groceries_envelope(seed_user, seed_periods[0], "50.00", name="Snacks"),
        card, "50.00", _JAN_10,
    )
    bought = _line(seed_user, "-50.00", on=_JAN_10, account=card, description="GROCER")
    line = _line(
        seed_user, "600.00", account=card, sequence_in_group=1,
        description="CAPITAL ONE MOBILE PYMT",
    )
    page = ReconcilePage(client, card)
    page.picks(line, "300.00")
    page.redraws(line, **_takes_the_banks(page, line))
    assert page.page.press("Yes", bought.id).ids("done") == [bought.id]

    refused = page.is_refused(line, **_answer(page, line, sent, True))
    assert "was reviewed at +$300.00 and is now +$250.00. Nothing was changed." in refused
    assert is_projected(sent) and not events_of(sent)
    page.picks(line, "250.00")
    page.redraws(line, **_takes_the_banks(page, line))
    page.matches(line, **_answer(page, line, sent, True))

    assert event_of(sent).amount == Decimal("600.00")
    assert _ends_at(seed_user, card) == (Decimal("150.00"), Decimal("0.00"))
    assert "That is $50.00 less than your records come to" in _says(_box(_page(client, card)))
