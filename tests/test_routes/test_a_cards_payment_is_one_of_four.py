"""task#7054: a card's payment is one of four, and its page names no fifth.

A card is paid by payoff rows each payday, or by the statement balance, the
minimum or everything on the card on each statement's due date (ruling#2888,
ruling#2889).  The card's page also worded a payment whose "dates were set on its
own form", which the recurring transfer form could make until task#4046 had it
refuse any part of a card payment's repeat.  ``card_payoff.current_choice``
answers one of the four now, and raises for a payment that is none of them
rather than let a page say the card is paid some way it is not.

What else rewrites a payment's repeat, a change of paydays and a change of the
card's terms, is graded through its own door: the payment is the one it was.

The calendar, the card and today are ``test_the_card_payment_door``'s: paydays
every two weeks from Jan 2 2026, a card closing on the 5th and due on the 27th,
and today held at Jan 8.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services import card_payoff
from app.services.pay_calendar import calendar_for
from app.services.recurrence import reauthor_rule, recurrence_spec
from tests._test_helpers import clear_the_schedule, freeze_today
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _paydays, _rebuild
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _DUE_ON_20,
    _DUE_ON_20_FORM,
    _live_dates,
)
from tests.test_routes.test_the_card_payment_door import (
    _TODAY,
    _card,
    _page,
    _switch,
    _with_its_payoff,
)


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock at Jan 8 2026, inside the Jan 2 paycheck."""
    freeze_today(monkeypatch, _TODAY)


@pytest.fixture(name="paid")
def _paid(auth_client, seed_user, seed_periods):
    """The card, and its payment made one of the four: ``paid(token)`` answers both."""
    def switched_to(token):
        card = _card(seed_user)
        template = _with_its_payoff(seed_user, seed_periods, card)
        if token != "payoff":
            assert _switch(auth_client, card, token).status_code == 302
        return card, template
    return switched_to


def _settings(template):
    """The payment's settings as stored, read fresh."""
    db.session.expire_all()
    return db.session.get(TransferTemplate, template.id).card_payment_settings


@pytest.mark.parametrize("token", list(card_payoff.PAYMENT_CHOICES))
class TestEachOfTheFourIsNamed:
    """The token the page posts is the one the stored payment answers."""

    def test_the_page_says_and_checks_the_payment_it_has(self, auth_client, paid, token):
        """Switched to it, the payment answers that token and the page checks it alone.

        The form is folded until Change opens it, whichever payment it is.
        """
        card, template = paid(token)

        assert card_payoff.current_choice(_settings(template)) == token
        text, radios = _page(auth_client, card)
        assert [value for value, (checked, _off) in radios.items() if checked] == [token]
        assert 'aria-expanded="false" aria-controls="card-payment-change"' in text
        assert '<div class="collapse" id="card-payment-change">' in text
        assert "set on its own form" not in text

    def test_a_change_of_paydays_leaves_it(self, auth_client, paid, token):
        """Paid from Jan 23 every 21 days instead of Jan 16 every 14: the same payment."""
        _card_paid, template = paid(token)

        _rebuild(auth_client, date(2026, 1, 23), cadence_days="21")

        assert sorted(_paydays().values())[:4] == [
            date(2026, 1, 2), date(2026, 1, 23), date(2026, 2, 13), date(2026, 3, 6),
        ]
        assert card_payoff.current_choice(_settings(template)) == token

    def test_a_change_of_terms_leaves_it(self, auth_client, paid, token):
        """Due on the 20th instead of the 27th: the same payment as before."""
        card, template = paid(token)

        response = auth_client.post(
            f"/accounts/{card.id}/card/terms", data=_DUE_ON_20_FORM,
        )

        assert response.status_code == 302, response.get_data(as_text=True)[:400]
        assert card_payoff.current_choice(_settings(template)) == token
        assert (_live_dates(template) == _DUE_ON_20) is (token != "payoff"), (
            "the terms the save stated did not reach the payment's rows"
        )


class TestAPaymentThatIsNoneOfThem:
    """A state no door makes is said to be broken, never worded as a way the card is paid."""

    def test_one_with_no_repeat(self, paid):
        """Its schedule cleared under the doors: refused by name."""
        _card_paid, template = paid("payoff")
        clear_the_schedule(template)
        db.session.commit()

        with pytest.raises(RuntimeError, match=(
            r"Card payment 'Pay the Visa' \(transfer template \d+\) pays "
            "CARD_BALANCE and repeats never, which is none of the payments"
        )):
            card_payoff.current_choice(_settings(template))

    def test_one_every_other_payday(self, paid):
        """Every 2 paydays is not each payday, so it is not called one."""
        _card_paid, template = paid("payoff")
        rule = template.recurrence_rule
        reauthor_rule(
            rule, replace(recurrence_spec(rule), interval_n=2),
            calendar_for(template.user_id),
        )
        db.session.commit()

        with pytest.raises(RuntimeError, match="repeats every 2 PERIOD, which is none"):
            card_payoff.current_choice(_settings(template))

    def test_one_paying_its_statement_each_payday(self, paid):
        """The statement balance on paydays: each half is one of the four's, the pair is not."""
        _card_paid, template = paid("payoff")
        template.card_payment_settings.mode_id = ref_cache.card_payment_mode_id(
            CardPaymentModeEnum.STATEMENT_BALANCE,
        )
        db.session.commit()
        assert recurrence_spec(template.recurrence_rule).unit is RecurrenceUnitEnum.PERIOD

        with pytest.raises(RuntimeError, match="pays STATEMENT_BALANCE and repeats every 1"):
            card_payoff.current_choice(_settings(template))
