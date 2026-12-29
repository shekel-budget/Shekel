"""A card's worked-out payment past the last saved paycheck (task#4526, ruling#4547).

Past the last saved paycheck no row exists, so the card's fold goes on pricing
its payment's occurrences by the card's rule, in date order after its saved
rows, off its own running total extended by its estimated bills and credits,
and checking reads each figure off the card's fold.  Until this task every read
there raised: the estimate asked ``cash_ledger.definition_cash``, which cannot
state the card's rule and refuses it by name.

**The schedule every case reads**, the ``seed_periods`` fixture: ten saved
biweekly paychecks from 2026-01-02 (paydays Jan 2, Jan 16, Jan 30, Feb 13,
Feb 27, Mar 13, Mar 27, Apr 10, Apr 24, May 8), so the saved horizon is
2026-05-21, and the projected paydays go on at the same cadence: May 22, Jun 5,
Jun 19, Jul 3, Jul 17 and Jul 31.  **The card** (``Visa``) opens owing $0.00 on
Jan 2, closes on the 5th and falls due on the 27th.  Each pass is held on
Mar 1, inside the saved schedule, and read through Jul 31.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    cash_balance_without_movement,
    cash_daily_balance_series,
    cash_estimated_flows,
)
from app.services.recurrence_engine import generate_for_template
from tests._card_charges import plan_charge
from tests._card_payments import generated_on_a_fresh_pass, worked_out_payment
from tests._card_terms import a_visa
from tests._events import payment_of
from tests._test_helpers import (
    add_txn,
    bare_expense_template,
    freeze_today,
    make_cadence_rule,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY
from tests.test_services.test_credit_puts_the_row_on_the_card import _press
from tests.test_services.test_the_recurring_page_counts_a_card_bill_once import (
    _plain_transfer,
)

_AS_OF = date(2026, 3, 1)
_HORIZON = date(2026, 5, 21)
_LAST_DAY = date(2026, 7, 31)
_HUNDRED = Decimal("100.00")
_ZERO = Decimal("0.00")


def _bill_on_the_10th(seed_user, card):
    """A $100.00 bill on *card* on the 10th of each month, its saved rows generated."""
    phone = bare_expense_template(db.session, seed_user, name="Phone", account=card)
    state_template_price(phone, _HUNDRED)
    make_cadence_rule(phone, MONTHLY, fires_on_day=10)
    db.session.commit()
    return generated_on_a_fresh_pass(seed_user, generate_for_template, phone)


def _past_the_horizon(account):
    """Return ``{day: change}`` for every day past the horizon *account*'s balance moves on.

    Read on one pass held on Mar 1, from the horizon through Jul 31.
    """
    ctx = BalanceContext.build(account.user_id, _AS_OF)
    series = cash_daily_balance_series(account, ctx, _HORIZON, _LAST_DAY)
    days = list(series)
    return {
        today: series[today] - series[yesterday]
        for yesterday, today in zip(days, days[1:])
        if series[today] != series[yesterday]
    }


def _payments(account, template, ctx):
    """Return ``[(day, figure)]`` of *template*'s estimated occurrences, as *account* reads them.

    Read through Jul 31 on *ctx*.
    """
    return [
        (flow.attributed_on, flow.priced.cash)
        for flow in cash_estimated_flows(
            account, ctx, _HORIZON + timedelta(days=1), _LAST_DAY,
        )
        if flow.template.id == template.id
    ]


@pytest.mark.usefixtures("seed_periods")
class TestEachPaydayPaysWhatTheBillsLeft:
    """A payoff each payday and a $100.00 bill on the card on the 10th."""

    def test_the_card_owes_nothing_after_each_payday_that_follows_a_bill(
        self, seed_user,
    ):
        """Past May 21 the card is paid off the payday after each bill.

        The May 10 bill is saved and unpaid at the horizon, the May 8 payoff
        having paid the card's $0.00 of May 7.  May 22 pays what the card owes
        at the end of May 21, $100.00; Jun 5 pays $0.00; the Jun 10 bill is
        $100.00 owed, which Jun 19 pays; Jul 3 $0.00; the Jul 10 bill, paid Jul
        17; Jul 31 $0.00.  So the card (held, owed negative) moves +100 on May
        22, -100 on Jun 10, +100 on Jun 19, -100 on Jul 10 and +100 on Jul 17,
        and checking -100 on each of May 22, Jun 19 and Jul 17.  Every read
        here raised ``AmountUnresolvable`` until this task.
        """
        card = a_visa(seed_user)
        _bill_on_the_10th(seed_user, card)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        assert _past_the_horizon(card) == {
            date(2026, 5, 22): _HUNDRED,
            date(2026, 6, 10): -_HUNDRED,
            date(2026, 6, 19): _HUNDRED,
            date(2026, 7, 10): -_HUNDRED,
            date(2026, 7, 17): _HUNDRED,
        }
        assert _past_the_horizon(seed_user["account"]) == {
            date(2026, 5, 22): -_HUNDRED,
            date(2026, 6, 19): -_HUNDRED,
            date(2026, 7, 17): -_HUNDRED,
        }

    def test_checking_and_the_card_read_one_figure_for_each_payment(
        self, seed_user,
    ):
        """Each estimated payday's payment, as checking lists it and as the card does.

        The figures of the case above, $0.00 on the paydays after which no bill
        is owed: May 22 $100.00, Jun 5 $0.00, Jun 19 $100.00, Jul 3 $0.00, Jul 17
        $100.00, Jul 31 $0.00.  Checking is read first on its pass, so the card's
        walk runs for checking's ask and the card's list reads the same walk.
        """
        card = a_visa(seed_user)
        _bill_on_the_10th(seed_user, card)
        payment = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        expected = [
            (date(2026, 5, 22), _HUNDRED), (date(2026, 6, 5), _ZERO),
            (date(2026, 6, 19), _HUNDRED), (date(2026, 7, 3), _ZERO),
            (date(2026, 7, 17), _HUNDRED), (date(2026, 7, 31), _ZERO),
        ]
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

        assert _payments(seed_user["account"], payment, ctx) == expected
        assert _payments(card, payment, ctx) == expected

    def test_a_short_read_then_a_long_one_read_one_figure(
        self, seed_user,
    ):
        """Read through Jun 10 first, then through Jul 31: May 22 is $100.00 both times.

        The card's walk is held for the farthest day asked and walked again when
        a later reader asks further, so a payment's figure must not depend on how
        far the walk ran: May 22's reads the card at the end of May 21 and money
        dated in its own paycheck, none of which a longer walk adds.
        """
        card = a_visa(seed_user)
        _bill_on_the_10th(seed_user, card)
        payment = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)
        june_10 = date(2026, 6, 10)

        short = [
            (flow.attributed_on, flow.priced.cash)
            for flow in cash_estimated_flows(
                seed_user["account"], ctx, _HORIZON + timedelta(days=1), june_10,
            )
            if flow.template.id == payment.id
        ]

        assert short == [(date(2026, 5, 22), _HUNDRED), (date(2026, 6, 5), _ZERO)]
        assert _payments(seed_user["account"], payment, ctx)[:2] == short


@pytest.mark.usefixtures("seed_periods")
class TestOtherMoneyIntoTheCardIsCounted:
    """A fixed $30.00 sent to the card each payday beside its payoff."""

    def test_the_payoff_pays_what_is_left_after_the_fixed_payment(
        self, seed_user,
    ):
        """The payoff counts the fixed $30.00 in its own paycheck, so nothing is paid twice.

        The fixed payment has no saved row here (none is generated), so at the
        horizon the card owes the May 10 bill, $100.00.  May 22: $100.00 owed
        less the $30.00 sent that payday, so the payoff is $70.00, checking
        sends $100.00 in all and the card owes $0.00.  Jun 5: $0.00 owed,
        payoff $0.00, the $30.00 leaves the card $30.00 in credit; the Jun 10
        bill makes that $70.00 owed; Jun 19 pays $70.00 less $30.00, $40.00.
        Jul 3, Jul 10 and Jul 17 repeat Jun 5, Jun 10 and Jun 19, and Jul 31
        Jun 5.  Without the $30.00 counted, May 22's payoff would be $100.00
        and the card $30.00 in credit after it.
        """
        card = a_visa(seed_user)
        _bill_on_the_10th(seed_user, card)
        _plain_transfer(seed_user, card, "30.00", EVERY_PERIOD, "Thirty to the Visa")
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        seventy, thirty = Decimal("70.00"), Decimal("30.00")
        assert _past_the_horizon(seed_user["account"]) == {
            date(2026, 5, 22): -_HUNDRED,
            date(2026, 6, 5): -thirty,
            date(2026, 6, 19): -seventy,
            date(2026, 7, 3): -thirty,
            date(2026, 7, 17): -seventy,
            date(2026, 7, 31): -thirty,
        }
        assert _past_the_horizon(card) == {
            date(2026, 5, 22): _HUNDRED,
            date(2026, 6, 5): thirty,
            date(2026, 6, 10): -_HUNDRED,
            date(2026, 6, 19): seventy,
            date(2026, 7, 3): thirty,
            date(2026, 7, 10): -_HUNDRED,
            date(2026, 7, 17): seventy,
            date(2026, 7, 31): thirty,
        }


@pytest.mark.usefixtures("seed_periods")
class TestAPassDatedPastTheHorizon:
    """A pass held on Jun 10, past two projected paydays, as with rolling generation off."""

    def test_a_payment_reads_one_figure_however_far_the_first_read_asks(
        self, seed_user,
    ):
        """May 22's payoff is $40.00 read through Jun 1 first, and through Jul 31 after.

        The bill on the 10th, $30.00 sent each payday, the payoff each payday.
        On Jun 10 every unmarked row and every estimate dated by then lands Jun
        11 (ruling R-G), so May 22's payoff, overdue, counts the money dated by
        Jun 10 that its card has not yet taken in.  What it pays: A, the card
        at the end of May 21, owes the five bills, $500.00, less the four saved
        payoffs dated by then and not yet taken in ($100.00 each for the Jan,
        Feb, Mar and Apr bills; May 8's is $0.00), $100.00, and less the $30.00
        sent May 22 in its own paycheck: $70.00.  B, what is left now, is the
        same $500.00 less the $400.00, May 22's $30.00 and Jun 5's $30.00:
        $40.00.  So $40.00.  A first read through Jun 1 reaches only Jun 4, the
        end of its paycheck, which holds no Jun 5 money: a walk that stopped
        there would price May 22 at $70.00 and a later, longer read at $40.00,
        two figures on one pass.
        """
        card = a_visa(seed_user)
        _bill_on_the_10th(seed_user, card)
        _plain_transfer(seed_user, card, "30.00", EVERY_PERIOD, "Thirty to the Visa")
        payment = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        ctx = BalanceContext.build(seed_user["user"].id, date(2026, 6, 10))
        may_22 = date(2026, 5, 22)

        first = [
            (flow.attributed_on, flow.priced.cash)
            for flow in cash_estimated_flows(
                seed_user["account"], ctx, may_22, date(2026, 6, 1),
            )
            if flow.template.id == payment.id
        ]

        assert first == [(may_22, Decimal("40.00"))]
        assert _payments(seed_user["account"], payment, ctx)[0] == first[0]


@pytest.mark.usefixtures("seed_periods")
class TestADueDateRepeatPaysOnTheCardsDueDates:
    """The statement balance on each statement's due date (task#2787)."""

    def test_each_estimated_payment_falls_on_a_due_date_and_pays_its_statement(
        self, seed_user,
    ):
        """May 27, Jun 27 and Jul 27 each pay the statement the bill before its close is on.

        May 27 pays the May 5 statement: the card at the end of May 5 owes the
        Apr 10 bill, Apr 27 having paid the Apr 5 statement's Mar 10 bill, so
        $100.00.  Jun 27 pays Jun 5's, the May 10 bill, and Jul 27 Jul 5's, the
        Jun 10 bill: $100.00 each.  The occurrences are the card's due dates as
        the pass attaches them to the repeat (task#2787), each in the projected
        paycheck holding it.
        """
        card = a_visa(seed_user)
        _bill_on_the_10th(seed_user, card)
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )

        assert _past_the_horizon(seed_user["account"]) == {
            date(2026, 5, 27): -_HUNDRED,
            date(2026, 6, 27): -_HUNDRED,
            date(2026, 7, 27): -_HUNDRED,
        }
        assert _past_the_horizon(card) == {
            date(2026, 5, 27): _HUNDRED,
            date(2026, 6, 10): -_HUNDRED,
            date(2026, 6, 27): _HUNDRED,
            date(2026, 7, 10): -_HUNDRED,
            date(2026, 7, 27): _HUNDRED,
        }


class TestAWhatIfCardPricesItsOwn:
    """A left-out payment's what-if card works its estimated payments out from its own balance."""

    def test_the_card_without_a_swipe_pays_less_and_still_owes_nothing_after(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """ruling#4547's example: $300.00 owed at the horizon, $50.00 of it a swipe.

        A $250.00 purchase dated May 12 counts from its date, and $50.00 of
        groceries dated May 12 is put on the card by Credit on May 15, inside
        the last saved paycheck, a movement on the card by then.
        The real card owes $300.00 at the end of May 21, so May 22's payoff is
        $300.00 and the card owes $0.00 on May 22.  Without the swipe it owes
        $250.00, its own May 22 payoff works out $250.00, and it still owes
        $0.00 on May 22.  Read with the real card's $300.00 it would hold
        $50.00 in credit.
        """
        card = a_visa(seed_user)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        last_saved = seed_periods[9]
        may_12 = date(2026, 5, 12)
        plan_charge(seed_user, card, last_saved, "250.00", may_12)
        swipe = add_txn(
            db.session, seed_user, last_saved, "Groceries", Decimal("50.00"),
            due_date=may_12,
        )
        db.session.commit()
        freeze_today(monkeypatch, date(2026, 5, 15))
        swipe = _press(swipe)
        movement = payment_of(swipe)
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)
        may_22 = date(2026, 5, 22)

        assert [
            cash_balance_without_movement(card, ctx, day, movement.ref)
            for day in (_HORIZON, may_22)
        ] == [Decimal("-250.00"), _ZERO]
        assert [cash_balance_at(card, ctx, day) for day in (_HORIZON, may_22)] == [
            Decimal("-300.00"), _ZERO,
        ]
