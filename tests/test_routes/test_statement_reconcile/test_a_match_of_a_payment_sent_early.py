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
from tests._cards import tick_the_purchases
from tests._events import event_of, events_of, side_on
from tests.test_routes._statement_forms import reconcile_offerable
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import _says
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_one_window_after_a_cards_balance import (  # pylint: disable=unused-import
    _bought,
    _client,
    _last_balance,
    _on_jan_28,
    _the_card,
    _the_payoff_sent,
)
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_paid_asks_what_the_card_was_lowered_by import (  # pylint: disable=unused-import
    _overdue,
)
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_the_cards_page_asks_about_a_payment import (  # pylint: disable=unused-import
    _box,
    _page,
    _ticked,
    _typed,
)
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _balances
from tests.test_services.test_statement_match._builders import a_bank_line, an_import

from ._helpers import _card_markup, _consent_options
from .test_a_match_asks_about_a_payment import _Reconcile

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
    return _balances(seed_user, card, _JAN_28, _FEB_13)


def _line(seed_user, amount, on=_JAN_28, account=None, **line):
    """One line of *account*'s statement, checking's where none is named, committed."""
    imported = an_import(seed_user) if account is None else an_import(
        seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )
    shown = a_bank_line(seed_user, imported, amount=amount, posted_on=on, **line)
    db.session.commit()
    return shown


def _answer(page, line, payment, already_in):
    """What choosing Yes or No on *line*'s card posts, as the page draws it."""
    name, says = f"balance_answer-{line.id}-{payment.id}", "in-" if already_in else "out-"
    (value,) = [
        value for field, value in reconcile_offerable(page.page)
        if field == name and value.startswith(says)
    ]
    return {name.replace("-", "__"): value}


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
        page = _Reconcile(client, card if on_card else seed_user["account"])
        page.picks(line, "250.00" if on_card else "-250.00")
        assert _ASKS in page.pane(line)
        assert "You sent" not in page.pane(line)
        writes = {f"consent__{line.id}": _consent_options(page.page, line.id)[0]}
        assert _UNANSWERED in page.applies(line, **writes)
        assert is_projected(sent) and not events_of(sent)

        said = page.applies(line, **writes, **_answer(page, line, sent, already_in))

        assert "1 applied" in said
        moved = event_of(sent)
        assert moved.amount == Decimal("600.00")
        side = side_on(moved, card)
        named = side.in_balance_id if already_in else side.after_balance_id
        assert named == _last_balance(card)
        assert _ends_at(seed_user, card) == tuple(Decimal(figure) for figure in ends)

    def test_a_line_of_an_earlier_day_answers_it(self, client, seed_user, card, sent):
        """Checking's own Jan 27 is before the Jan 28 typed, so nothing is asked."""
        line = _line(seed_user, "-600.00", on=_JAN_27)
        page = _Reconcile(client, seed_user["account"]).picks(line, "-250.00")
        assert "Is this payment already in" not in page.pane(line)

        said = page.applies(
            line, **{f"consent__{line.id}": _consent_options(page.page, line.id)[0]},
        )

        assert "1 applied" in said
        assert event_of(sent).amount == Decimal("600.00")
        assert _ends_at(seed_user, card) == (Decimal("150.00"), Decimal("0.00"))


class TestAtTheAmountItAsks:
    """``test_the_cards_page_asks_about_a_payment``'s example: Jan 30's payment, asking $250.00."""

    @pytest.mark.usefixtures("typed")
    def test_before_the_ticks_it_is_one_click(self, client, seed_user, payment):
        """Nothing is unexplained: it asks for the $250.00 and the $650.00 not ticked, $900.00."""
        line = _line(seed_user, "-900.00")
        page = _Reconcile(client, seed_user["account"])

        assert "data-rec-one-click" in _card_markup(page.page, line.id)
        assert "Is this payment already in" not in page.picks(line, "-900.00").pane(line)
        assert is_projected(payment)

    @pytest.mark.usefixtures("ticked")
    def test_once_ticked_it_asks(self, client, seed_user, card, payment):
        """The bank's $250.00 is what it asks to the cent, so before this it asked nothing."""
        line = _line(seed_user, "-250.00")
        page = _Reconcile(client, seed_user["account"])
        assert "data-rec-one-click" not in _card_markup(page.page, line.id)
        page.picks(line, "-250.00")
        assert _ASKS in page.pane(line)

        assert _UNANSWERED in page.applies(line)
        assert is_projected(payment)
        assert "1 applied" in page.applies(line, **_answer(page, line, payment, False))

        assert event_of(payment).amount == Decimal("250.00")
        assert side_on(event_of(payment), card).after_balance_id == _last_balance(card)
        assert _box(_page(client, card)) is None, "no other payment planned could be it"


def test_a_match_beside_it_that_changes_what_is_unexplained(
    client, seed_user, seed_periods, card, sent,
):
    """The card's statement shows a $50.00 purchase of Jan 10 too, and one Apply records both.

    The purchase is recorded first.  $650.00 is then unexplained, all of it what this payment was
    set to pay, where the page asked about $600.00.  His Yes is still about this balance and the
    bank's $600.00, so it is taken, and the card's page asks about the $50.00 left:
    1,000 - 600 - 250 = $150.00.
    """
    _swipe(
        seed_user, _envelope(seed_user, seed_periods[0], "50.00"), card, "50.00", _JAN_10,
    )
    bought = _line(seed_user, "-50.00", on=_JAN_10, account=card, description="GROCER")
    line = _line(
        seed_user, "600.00", account=card, sequence_in_group=1,
        description="CAPITAL ONE MOBILE PYMT",
    )
    page = _Reconcile(client, card)
    # The $50.00 is not posted yet, so it stands on top of the $250.00 the payment asks.
    page.picks(bought, "-50.00").picks(line, "300.00")

    said = page.applies(
        bought, line, **{f"consent__{line.id}": _consent_options(page.page, line.id)[0]},
        **_answer(page, line, sent, True),
    )

    assert "2 applied" in said
    assert event_of(sent).amount == Decimal("600.00")
    assert _ends_at(seed_user, card) == (Decimal("150.00"), Decimal("0.00"))
    assert "That is $50.00 less than your records come to" in _says(_box(_page(client, card)))
