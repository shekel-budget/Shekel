"""A card's worked-out interest past the last saved paycheck (step#1247, task#6677).

The card's estimate goes on with the walk its saved paychecks are priced by: each close
adds its charge, the payments after it ask for it, and saving one paycheck more moves
nothing.

**The schedule** is :mod:`.test_a_card_payment_past_the_horizon`'s: ten saved paychecks,
the last ending May 21 2026, and projected ones from May 22; a pass is held on Mar 1
unless a test says so.  **The card** closes on the 5th, is due on the 27th and charges
29%: $800.00 bought on it Apr 10 is on the May 5 statement.  The figures are worked by
hand from ``n`` days' growth at 0.29 / 365 a day:

====  ===========
days  growth
====  ===========
9     0.007173453
10    0.007973673
21    0.016818166
30    0.024112263
31    0.024925941
====  ===========
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum
from app.exceptions import AmountUnresolvable
from app.extensions import db
from app.models.card_payment_settings import CardPaymentSettings
from app.services.balance_at import (
    BalanceContext,
    card_books,
    cash_balance_at,
    cash_daily_balance_series,
    records_balance_at,
)
from app.services.balance_at._card_cycle_doors import card_interest
from app.services.pay_period_admin import extend_pay_periods
from tests._card_charges import post_charge
from tests._card_payments import cancel_payment_due, worked_out_payment
from tests._card_terms import a_visa, a_visa_with_no_terms, at_29_percent
from tests._recurring_items import phone_bill_on_the_10th
from tests._test_helpers import (
    make_transfer_template,
    populate_in_a_fresh_pass,
    today_is,
)
from tests._typed_balances import true_up_card
from tests.test_services.test_balance_at.test_a_card_payment_past_the_horizon import (
    _past_the_horizon,
)

_ZERO = Decimal("0.00")
_AS_OF = date(2026, 3, 1)
_APR_10 = date(2026, 4, 10)
_MAY_5 = date(2026, 5, 5)
_JUN_5 = date(2026, 6, 5)
_JUN_10 = date(2026, 6, 10)
_JUL_5 = date(2026, 7, 5)
_LAST_DAY = date(2026, 7, 31)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_EVERYTHING = CardPaymentModeEnum.CARD_BALANCE


@pytest.fixture(name="card")
def _owing(seed_user, seed_periods):
    """The card, $800.00 bought on it Apr 10, which is today only while it is recorded."""
    card = at_29_percent(a_visa(seed_user))
    with today_is(_APR_10):
        post_charge(seed_user, card, seed_periods[7], "800.00", _APR_10)
    return card


def _pass(card, as_of=_AS_OF):
    """A fresh read pass held at *as_of*."""
    return BalanceContext.build(card.user_id, as_of=as_of)


class TestEachCloseAddsItsCharge:
    """Closes on Jun 5 and Jul 5, past the last saved paycheck."""

    def test_nothing_paid(self, card):
        """31 days of $800.00, 19.940753; then 30 of $819.94, 19.770609."""
        assert _past_the_horizon(card) == {
            _JUN_5: Decimal("-19.94"), _JUL_5: Decimal("-19.77"),
        }

    def test_the_door_answers_it(self, card):
        """Asked by its close, as a saved paycheck's is: $0.00 on May 5, then those."""
        ctx = _pass(card)

        assert [card_interest(card, ctx, day) for day in (_MAY_5, _JUN_5, _JUL_5)] == [
            _ZERO, Decimal("19.94"), Decimal("19.77"),
        ]

    def test_a_day_that_is_no_close_is_refused(self, card):
        """Jun 6 is not one: an error, never $0.00."""
        with pytest.raises(ValueError, match="no cycle to charge interest for"):
            card_interest(card, _pass(card), date(2026, 6, 6))

    def test_the_minimum_paid_is_net_of_and_asks_for_it(self, seed_user, card):
        """$25.00 on May 27, Jun 27 and Jul 27, on the card as on checking.

        Jun 5: $775.00 all 31 days, x 0.024925941 = 19.317604.  Jul 5: 21 days of
        $794.32, x 0.016818166 = 13.359006; then 9 of $769.32, 782.679006 x
        0.007173453 = 5.614511.  Together 18.973516.
        """
        worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)

        assert _past_the_horizon(card) == {
            date(2026, 5, 27): Decimal("25.00"),
            _JUN_5: Decimal("-19.32"),
            date(2026, 6, 27): Decimal("25.00"),
            _JUL_5: Decimal("-18.97"),
            date(2026, 7, 27): Decimal("25.00"),
        }

    def test_the_statement_paid_there_asks_for_it(self, seed_user, seed_periods):
        """$800.00 bought Mar 10, Apr 27's row cancelled: May 27 pays $819.29, Jun 27 $13.89.

        May 5 charges 30 days of $800.00, x 0.024112263 = 19.289810.  Jun 5: 21 days of
        $819.29, x 0.016818166 = 13.778955, then 10 on that interest alone, x
        0.007973673 = 0.109869: 13.888824.  Two statements paid in a row, so Jul 5
        charges nothing and Jul 27 pays $0.00.
        """
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[4], "800.00", date(2026, 3, 10))
        template = worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        cancel_payment_due(template, date(2026, 4, 27))

        assert _past_the_horizon(card) == {
            date(2026, 5, 27): Decimal("819.29"),
            _JUN_5: Decimal("-13.89"),
            date(2026, 6, 27): Decimal("13.89"),
        }
        assert _past_the_horizon(seed_user["account"]) == {
            date(2026, 5, 27): Decimal("-819.29"), date(2026, 6, 27): Decimal("-13.89"),
        }


@pytest.mark.parametrize(("as_of", "more"), [
    (_AS_OF, 1), (_AS_OF, 3), (date(2026, 5, 20), 1), (date(2026, 5, 20), 3),
    # Past the last saved paycheck, and past the one saved here too.  With three saved
    # the Jun 10 bill is a row, which counts from its own date: step#6709.
    (_JUN_10, 1),
])
@pytest.mark.parametrize("mode", [None, _MINIMUM, _STATEMENT, _EVERYTHING])
def test_a_plan_saved_further_reads_the_same(seed_user, card, mode, as_of, more):
    """*more* paychecks saved, their rows generated: every day and every close as before.

    With $100.00 billed to the card on the 10th of each month, saved or estimated.
    """
    phone_bill_on_the_10th(seed_user, card)
    if mode is not None:
        worked_out_payment(seed_user, card, mode, on_due_dates=mode is not _EVERYTHING)

    def read():
        """Every day's balance and each close's charge, on a fresh pass."""
        ctx = _pass(card, as_of)
        return (
            cash_daily_balance_series(card, ctx, _MAY_5, _LAST_DAY),
            cash_daily_balance_series(seed_user["account"], ctx, _MAY_5, _LAST_DAY),
            [card_interest(card, ctx, day) for day in (_MAY_5, _JUN_5, _JUL_5)],
        )

    before = read()
    added = extend_pay_periods(card.user_id, more)
    populate_in_a_fresh_pass(card.user_id, [period.id for period in added])
    db.session.commit()

    assert read() == before


class TestAPassPastTheLastSavedPaycheck:
    """Read on Jun 10, Jun 5 closed: what it charged is in the card's books."""

    def test_the_card_owes_it_from_its_day(self, card):
        """$800.00 on Jun 4, $819.94 from Jun 5, and 19.77 more on Jul 5."""
        ctx = _pass(card, _JUN_10)

        assert [
            -cash_balance_at(card, ctx, day)
            for day in (date(2026, 6, 4), _JUN_5, _JUN_10, _JUL_5)
        ] == [
            Decimal("800.00"), Decimal("819.94"), Decimal("819.94"), Decimal("839.71"),
        ]

    def test_a_balance_typed_since_holds_it(self, card):
        """The records say $819.94 for Jun 8, and typing it corrects nothing."""
        jun_8 = date(2026, 6, 8)
        assert records_balance_at(
            card, _pass(card, _JUN_10), jun_8,
        ).balance == Decimal("-819.94")

        true_up_card(card, "819.94", jun_8)
        ctx = _pass(card, _JUN_10)

        assert card_books(card, ctx).corrections[-1].delta == _ZERO
        assert -cash_balance_at(card, ctx, _JUN_10) == Decimal("819.94")
        assert -cash_balance_at(card, ctx, _JUL_5) == Decimal("839.71")


@pytest.mark.usefixtures("seed_periods")
def test_a_card_with_no_terms_is_not_priced_for_its_closes(seed_user):
    """No terms is no close, so its books are read; what needs a statement refuses.

    A payment of its statement, no row of it saved, read on Jun 10: May 20 owes the
    $0.00 the card opened at.  Jun 5's charge, and Jun 19's balance, which holds
    payments of that statement, cannot be worked out.
    """
    card = a_visa_with_no_terms(seed_user)
    template = make_transfer_template(db.session, seed_user, card)
    db.session.add(CardPaymentSettings(
        template=template, user_id=template.user_id,
        mode_id=ref_cache.card_payment_mode_id(_STATEMENT),
    ))
    db.session.commit()
    ctx = _pass(card, _JUN_10)

    assert cash_balance_at(card, ctx, date(2026, 5, 20)) == _ZERO
    with pytest.raises(AmountUnresolvable, match="no terms"):
        card_interest(card, ctx, _JUN_5)
    with pytest.raises(AmountUnresolvable, match="no terms"):
        cash_balance_at(card, ctx, date(2026, 6, 19))
