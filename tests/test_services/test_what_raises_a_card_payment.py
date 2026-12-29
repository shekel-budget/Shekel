"""
Shekel Budget App -- a card payment says how much the card's interest raises it (step#1247)

task#6726, ruling#6717 and ruling#6786: a payment the card's interest raises says by how
much and why, "$19.94 more: interest the card charged on Feb 5."; one it does not raise
says nothing.  What each close charges and each payment asks is
``test_card_interest_is_owed.py``'s; this module grades the difference, the charges named
for it and the sentence.

**The card** is ``test_card_interest_for_a_cycle.py``'s: $800.00 bought Jan 3 at 29%,
closing on the 5th and due on the 27th, its minimum the greater of 2% and $25.00.  Jan 27
goes by unpaid, so Feb 5 charges 800 x 0.024925941 = 19.940753: $19.94.  Every pass is
held at Feb 6 unless a test says so, and every other figure is worked by hand beside its
test from ``n`` days' growth of one balance at 0.29 / 365:

====  ===========
days  growth
====  ===========
7     0.005574918
21    0.016818166
31    0.024925941
====  ===========
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, CardPaymentModeEnum
from app.services.balance_at import (
    CloseCharge,
    RaisedPayment,
    _raised_payments,
    payments_raised_on,
)
from app.services.card_payment_notes import (
    PaymentNote,
    payment_notes_by_key,
    raised_in_words,
)
from app.services.cash_ledger import amounts_by_key
from app.services.transfer_legs import leg_of
from tests._card_charges import post_charge, visa_at_29_owing_800
from tests._card_items import charged_under, posting_days_cleared
from tests._card_payments import (
    cancel_payment_due,
    one_off_payment,
    payment_due,
    payment_price,
    worked_out_payment,
)
from tests._card_terms import a_visa, at_29_percent, visa_earning_cash_back
from tests._empty import EMPTY_DICT
from tests._test_helpers import capture_sql_statements, priced_alone
from tests._typed_balances import true_up_card
from tests.test_services.test_card_interest_is_owed import _pass
from tests.test_services.test_card_rewards import _bill

_JAN_3 = date(2026, 1, 3)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_7 = date(2026, 2, 7)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)
_MAR_5 = date(2026, 3, 5)
_MAR_27 = date(2026, 3, 27)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _raised(card, as_of=_FEB_6):
    """Each payment raised on a fresh pass, as ``{its day: (how much more, {close: charge})}``."""
    return {
        each.dated_on: (each.more, {charge.on: charge.amount for charge in each.charges})
        for each in payments_raised_on(card, _pass(card, as_of)).values()
    }


@pytest.fixture(name="card")
def _missed(seed_user, seed_periods):
    """The module's card."""
    return visa_at_29_owing_800(seed_user, seed_periods)


@pytest.fixture(name="template")
def _statement_payer(seed_user, card):
    """The statement balance paid on each due date from Feb 27, Jan 27's row cancelled."""
    template = worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
    cancel_payment_due(template, _JAN_27)
    return template


class TestAPaymentOfTheStatement:
    """Feb 27 pays Feb 5's $819.94, so Mar 5 charges what it accrued until then.

    21 days of 819.94, x 0.016818166 = 13.789887, and that interest for the 7 days
    left, x 0.005574918 = 0.076878: 13.866765, $13.87.  Mar 27 pays it, so no later
    close charges anything.
    """

    @pytest.mark.usefixtures("template")
    def test_each_charge_raises_the_one_payment_of_its_statement(self, card):
        """Feb 27 is $19.94 more and Mar 27 $13.87: Mar 27's does not name Feb 5's."""
        assert _raised(card) == {
            _FEB_27: (Decimal("19.94"), {_FEB_5: Decimal("19.94")}),
            _MAR_27: (Decimal("13.87"), {_MAR_5: Decimal("13.87")}),
        }

    @pytest.mark.usefixtures("template")
    @pytest.mark.parametrize("dated", [
        date(2026, 2, 4), _FEB_5, _FEB_7,
    ])
    def test_the_banks_own_figure_raises_it_the_same(
        self, seed_user, seed_periods, card, dated,
    ):
        """$20.10 the bank charged around Feb 5: $20.10 more, named by its close.

        Mar 5 then charges 820.10 x 0.016818166 = 13.792578, + x 0.005574918 =
        0.076892: 13.869470, $13.87 again.
        """
        charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("20.10", dated, dated),
        )

        assert _raised(card, _FEB_10) == {
            _FEB_27: (Decimal("20.10"), {_FEB_5: Decimal("20.10")}),
            _MAR_27: (Decimal("13.87"), {_MAR_5: Decimal("13.87")}),
        }

    @pytest.mark.usefixtures("template")
    def test_two_the_bank_charged_at_one_close_are_one_charge(
        self, seed_user, seed_periods, card,
    ):
        """$15.00 on purchases and $5.10 on cash, a day apart: Feb 5's $20.10."""
        charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("15.00", _FEB_5, _FEB_5), ("5.10", _FEB_6, _FEB_6),
        )

        assert _raised(card, _FEB_10)[_FEB_27] == (
            Decimal("20.10"), {_FEB_5: Decimal("20.10")},
        )

    def test_a_balance_typed_since_leaves_the_statement_holding_it(self, card, template):
        """$700.00 typed Feb 10: $119.94 of the statement went, and Feb 27 asks the rest.

        819.94 - 119.94 = $700.00; with no interest, 800.00 - 119.94 = $680.06: $19.94
        more all the same.
        """
        true_up_card(card, "700.00", _FEB_10)

        assert payment_price(template, _FEB_27, _FEB_10) == Decimal("700.00")
        assert _raised(card, _FEB_10)[_FEB_27] == (
            Decimal("19.94"), {_FEB_5: Decimal("19.94")},
        )


class TestAMinimum:
    """The greater of 2% of the statement and $25.00, Jan 27's row cancelled."""

    @staticmethod
    def _minimum(seed_user, card):
        """The minimum paid on each due date from Feb 27."""
        template = worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)
        cancel_payment_due(template, _JAN_27)
        return template

    def test_held_at_its_floor_it_says_nothing(self, seed_user, card):
        """2% of $819.94 is $16.40: Feb 27 asks $25.00 with the interest or without."""
        template = self._minimum(seed_user, card)

        assert payment_price(template, _FEB_27, _FEB_6) == Decimal("25.00")
        assert not _raised(card)

    def test_above_it_goes_up_by_its_share_and_names_every_charge_carried(
        self, seed_user, seed_periods,
    ):
        """$2,000.00 missed: $1.00 more on Feb 27, and $1.89 on Mar 27 for both charges.

        Feb 5: 2,000 x 0.024925941 = 49.851882, $49.85.  Feb 27: 2% of 2,049.85 =
        $41.00, not 2% of 2,000 = $40.00.  Mar 5: 21 days of 2,049.85, x 0.016818166 =
        34.474718; the 7 left on 2,049.85 - 41.00 + 34.474718 = 2,043.324718, x
        0.005574918 = 11.391368: 45.866086, $45.87.  Mar 27: 2% of 2,008.85 + 45.87 =
        2,054.72 is $41.09; with no interest, 2% of 2,000 - 40 = 1,960 is $39.20.
        """
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[0], "2000.00", _JAN_3)
        self._minimum(seed_user, card)

        raised = _raised(card)

        assert raised[_FEB_27] == (Decimal("1.00"), {_FEB_5: Decimal("49.85")})
        assert raised[_MAR_27] == (
            Decimal("1.89"), {_FEB_5: Decimal("49.85"), _MAR_5: Decimal("45.87")},
        )


class TestAPaymentOfEverythingOwed:
    """Each payday, whatever the card owes; Jan 30's row cancelled, so Feb 13 is the first."""

    @pytest.fixture(name="paydays", autouse=True)
    def _each_payday(self, seed_user, card):
        """The payments, those up to Jan 30 cancelled."""
        template = worked_out_payment(seed_user, card, _CARD)
        for payday in (_JAN_3.replace(day=2), _JAN_3.replace(day=16), _JAN_30):
            cancel_payment_due(template, payday)

    def test_the_first_after_the_close_pays_the_charge(self, card):
        """Feb 13 asks $819.94, $19.94 of it Feb 5's.

        Paid in full Feb 13, inside the cycle closing Mar 5: 7 days of 819.94 from Feb 6
        to 12, x 0.005574918 = 4.571098, and that interest for the 21 left, x
        0.016818166 = 0.076877: 4.647975, $4.65, which Mar 13 pays.
        """
        assert _raised(card) == {
            _FEB_13: (Decimal("19.94"), {_FEB_5: Decimal("19.94")}),
            date(2026, 3, 13): (Decimal("4.65"), {_MAR_5: Decimal("4.65")}),
        }

    def test_a_balance_typed_since_holds_the_charge(self, card):
        """$819.94 typed Feb 10: Feb 13 asks it with the interest or without, and says nothing."""
        true_up_card(card, "819.94", _FEB_10)

        assert _FEB_13 not in _raised(card, _FEB_10)

    @pytest.mark.parametrize("cleared", [False, True], ids=["posted", "day cleared"])
    def test_a_balance_typed_since_holds_the_banks_figure_while_it_has_its_day(
        self, seed_user, seed_periods, card, cleared,
    ):
        """$20.10 recorded by hand for Feb 5 and $820.10 typed Feb 10.

        It is in the figure typed: Feb 13 asks $820.10 with it or without.  With its
        posting day cleared it is on top: 820.10 + 20.10 = $840.20, $20.10 of it this.
        """
        row = charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("20.10", _FEB_5, None),
        )
        if cleared:
            posting_days_cleared(row)
        true_up_card(card, "820.10", _FEB_10)

        assert _raised(card, _FEB_10).get(_FEB_13) == (
            (Decimal("20.10"), {_FEB_5: Decimal("20.10")}) if cleared else None
        )


class TestWhereThereIsNoneToName:
    """No interest in the books: the payments are priced once."""

    @staticmethod
    def _comparisons(monkeypatch):
        """A list growing by one each time a card's two pricings are compared."""
        asked = []
        real = _raised_payments.named_on_each

        def counted(rows, moved_by, counted_in):
            """The real comparison, counted."""
            asked.append(len(rows))
            return real(rows, moved_by, counted_in)

        monkeypatch.setattr(_raised_payments, "named_on_each", counted)
        return asked

    def test_a_card_paid_in_full_and_checking(
        self, seed_user, card, monkeypatch,
    ):
        """Jan 27 pays the $800.00, so no close charges; checking has none."""
        worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        asked = self._comparisons(monkeypatch)

        for account in (card, seed_user["account"]):
            assert payments_raised_on(account, _pass(account, _JAN_3)) == EMPTY_DICT
        assert not asked

    def test_with_some_it_is_worked_out_once_a_pass_and_reads_nothing(
        self, card, template, monkeypatch,
    ):
        """Asked twice after the prices are read: one comparison, no statement."""
        asked = self._comparisons(monkeypatch)
        ctx = _pass(card, _FEB_6)
        # The grid prices its rows before it asks what raised them.
        assert priced_alone(
            amounts_by_key, payment_due(template, _FEB_27), ctx.amounts(),
        ) == Decimal("819.94")

        (first, second), statements = capture_sql_statements(
            lambda: [payments_raised_on(card, ctx) for _ in range(2)],
        )

        assert len(first) == 2
        assert second is first
        assert len(asked) == 1
        assert not statements


def _notes(card, row, as_of=_FEB_6):
    """The notes on *row*'s two sides, checking's then the card's, on a fresh pass."""
    sides = [
        leg_of(row, account_id) for account_id in (row.from_account_id, row.to_account_id)
    ]
    notes = payment_notes_by_key(sides, _pass(card, as_of))
    return [notes[side.cell_key] for side in sides]


class TestTheNote:
    """What the marker says, on both sides of the payment."""

    def test_the_whole_of_a_charge_is_said_in_the_ruled_words(self, card, template):
        """ruling#6786's sentence on Feb 27, read Feb 6, and Mar 27's of a close to come."""
        assert _notes(card, payment_due(template, _FEB_27)) == [(PaymentNote(
            raises=True, sentence="$19.94 more: interest the card charged on Feb 5.",
        ),)] * 2
        assert _notes(card, payment_due(template, _MAR_27)) == [(PaymentNote(
            raises=True, sentence="$13.87 more: interest the card charges on Mar 5.",
        ),)] * 2

    def test_on_the_closing_day_it_has_been_charged_and_the_day_before_not(
        self, card, template,
    ):
        """Read Feb 5: "charged"; read Feb 4: "charges"."""
        said = {
            as_of: _notes(card, payment_due(template, _FEB_27), as_of)[0][0].sentence
            for as_of in (date(2026, 2, 4), _FEB_5)
        }

        assert said == {
            date(2026, 2, 4): "$19.94 more: interest the card charges on Feb 5.",
            _FEB_5: "$19.94 more: interest the card charged on Feb 5.",
        }

    def test_a_payment_it_does_not_raise_and_an_extra_one_say_nothing(
        self, seed_user, seed_periods, card, template,
    ):
        """Apr 27 has nothing to pay; a one-off into the card asks its own figure."""
        extra = one_off_payment(seed_user, card, seed_periods[4], "10.00", _FEB_27)

        assert _notes(card, payment_due(template, date(2026, 4, 27))) == [(), ()]
        assert _notes(card, extra) == [(), ()]

    def test_one_raised_and_lowered_says_the_interest_first(self, seed_user, seed_periods):
        """The Visa owing $800.00 from Jan 3 at 29%, and $1,100 planned Feb 10: both on Feb 13.

        Feb 5 charges $19.94.  The $1,100 at 2.00% brings the cash back to 3.00 + 22.00 =
        $25.00, redeemed Feb 11.  Feb 13 asks 819.94 + 1,100.00 - 25.00 = $1,894.94.
        """
        card = at_29_percent(visa_earning_cash_back(seed_user))
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        template = worked_out_payment(seed_user, card, _CARD)
        for payday in (date(2026, 1, 2), date(2026, 1, 16), _JAN_30):
            cancel_payment_due(template, payday)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)

        assert payment_price(template, _FEB_13, _FEB_6) == Decimal("1894.94")
        assert _notes(card, payment_due(template, _FEB_13)) == [(
            PaymentNote(
                raises=True, sentence="$19.94 more: interest the card charged on Feb 5.",
            ),
            PaymentNote(
                raises=False,
                sentence=(
                    "$25.00 less: the card redeems $25.00 of cash back by itself on Feb 11."
                ),
            ),
        )] * 2


class TestTheSentence:
    """The words alone, over charges no one card here is given."""

    _CHARGES = (
        CloseCharge(on=date(2026, 12, 5), amount=Decimal("19.94")),
        CloseCharge(on=date(2027, 1, 5), amount=Decimal("21.31")),
        CloseCharge(on=date(2027, 2, 5), amount=Decimal("20.00")),
        CloseCharge(on=date(2027, 3, 5), amount=Decimal("20.50")),
    )

    def _said(self, count, more, as_of):
        """The sentence of a payment of Mar 27 2027 raised by the first *count* of them."""
        return raised_in_words(
            RaisedPayment(
                dated_on=date(2027, 3, 27), more=Decimal(more),
                charges=self._CHARGES[:count],
            ),
            as_of,
        )

    def test_one_that_is_not_the_whole_rise_says_its_own_figure(self):
        """A minimum goes up by its share: the charge is said beside it, with its year."""
        assert self._said(1, "0.40", date(2027, 1, 1)) == (
            "$0.40 more: the card charged $19.94 of interest on Dec 5, 2026."
        )

    def test_two_and_three_are_each_named_in_their_tense(self):
        """Read Jan 5, the second close's own day, which has charged."""
        assert self._said(2, "41.25", date(2027, 1, 4)) == (
            "$41.25 more: the card charged $19.94 of interest on Dec 5, 2026 "
            "and charges $21.31 on Jan 5."
        )
        assert self._said(3, "61.25", date(2027, 1, 5)) == (
            "$61.25 more: the card charged $19.94 of interest on Dec 5, 2026 "
            "and $21.31 on Jan 5 and charges $20.00 on Feb 5."
        )

    def test_more_than_three_are_said_together(self):
        """Four, all gone by: 19.94 + 21.31 + 20.00 + 20.50 = $81.75."""
        assert self._said(4, "1.64", date(2027, 3, 6)) == (
            "$1.64 more: the card charged $81.75 of interest in 4 charges "
            "from Dec 5, 2026 to Mar 5."
        )
