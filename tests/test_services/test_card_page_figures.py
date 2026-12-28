"""
Shekel Budget App -- the figures of a card's own page, as one value

Step#1035's task#5548, rulings #5541, #5542 and #5543: what the card owes and
the day it is as of, the payment that pays it (the split at that day is
``test_the_card_pages_payment_lines.py``'s), its latest statement until the next one
closes (close, balance, due date, minimum, what is left, grace kept, what
true-ups lowered it by), the next close, the credit used, and the day-by-day
path from the latest statement to its due date.  And task#5609's purchases of
the open cycle, each on the day the card's balance takes it in.  Each figure is
computed by hand in the test that asserts it.

**The calendar** is ``seed_periods``': ten paychecks from Fri Jan 2 2026,
paydays Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24
and May 8, the last ending May 21.  **The card** opens owing $0.00 on Jan 2,
closes on the 5th and falls due on the 27th, its minimum 2% of the balance with
a $25.00 floor, unless a test states other terms.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.enums import CardPaymentModeEnum, StatusEnum
from app.extensions import db
from app.services import entry_service
from app.services.balance_at import (
    BalanceContext,
    CardCharge,
    NextCardPayment,
    StatementShortfall,
    TrueUpDrop,
    statement_closed_on,
    statements_to_fall_due,
)
from app.services.card_figures import CardNextPayment, CardPaymentLines, CreditUsed
from app.services.card_page import card_page_figures
from app.services.card_statement import CycleWindow
from app.services.card_terms import load_card_term_versions, set_terms
from tests._empty import EMPTY_TUPLE
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    generate_row_of,
    make_expense_template,
    typed,
)
from tests.test_services.test_balance_at.test_a_card_payment_past_the_horizon import (
    _bill_on_the_10th,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import (
    _card,
    _dormant_card,
    _one_off,
    _spend,
)
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM, _terms

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_5 = date(2026, 1, 5)
_JAN_8 = date(2026, 1, 8)
_JAN_12 = date(2026, 1, 12)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _figures(card, as_of):
    """What a fresh pass held at *as_of* states on *card*'s page."""
    return _figures_off(card, BalanceContext.build(card.user_id, as_of=as_of))


def _figures_off(card, ctx):
    """What *ctx* states on *card*'s page, its terms read once, as the page reads them."""
    return card_page_figures(card, ctx, load_card_term_versions(card.id))


def _left(statement):
    """*statement*'s still to pay, by amount."""
    return {mode: statement.still_to_pay[mode] for mode in (_MINIMUM, _STATEMENT, _CARD)}


def _bought(seed_user, card, seed_periods):
    """$800 on *card* Jan 3 and $100 Jan 12, both in the Jan 2 paycheck."""
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    _spend(seed_user, card, seed_periods[0], "100.00", _JAN_12)


def _terms_from(card, effective_date, due_day, days, credit_limit=None):
    """State *card*'s terms in force from *effective_date*, flushed."""
    set_terms(card.id, card.user_id, effective_date, {
        **_terms(due_day, days), "credit_limit": credit_limit,
    })
    db.session.flush()


class TestWhatItOwes:
    """The tile's figure (ruling R-CC88), owed, and the day it is as of."""

    def test_the_end_of_the_paycheck_holding_the_day(self, seed_user, seed_periods):
        """Read Jan 8, it owes $900.00 as of Jan 15, the Jan 2 paycheck's last day.

        $800 (Jan 3) + $100 (Jan 12) = $900.00: the Jan 12 purchase is later in
        the paycheck than the pass's day, and inside the figure, as on the tile
        and the grid's column.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)

        figures = _figures(card, _JAN_8)

        assert figures.owed == Decimal("900.00")
        assert figures.owed_on == _JAN_15

    def test_the_payday_after_pays_the_figure(self, seed_user, seed_periods):
        """Payoff rows each payday: Jan 16 pays it, $900.00 from checking, a payday.

        Jan 16's row pays what the card owes at the end of Jan 15, the
        headline's own figure: $800 + $100 = $900.00.  The card takes it in on
        Jan 16, after the figure's day, so no line is above it.  Jan 2's row is
        dated before the pass's day, so it is no line at all.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)

        figures = _figures(card, _JAN_8)

        assert figures.owed == Decimal("900.00")
        assert figures.payments == CardPaymentLines(
            taken_off=(),
            pays_it=CardNextPayment(
                dated_on=_JAN_16, amount=Decimal("900.00"),
                leaves=seed_user["account"].name, on_paydays=True,
            ),
        )

    def test_no_payment_has_no_line(self, seed_user, seed_periods):
        """A card no payment names has no payment line; the rest still stands."""
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)

        figures = _figures(card, _JAN_8)

        assert figures.payments == CardPaymentLines(taken_off=(), pays_it=None)
        assert figures.statement is not None


class TestTheLatestStatement:
    """The statement that closed last, until the next one closes."""

    def test_before_its_due_date_it_is_the_listings(self, seed_user, seed_periods):
        """Read Jan 8: the Jan 5 statement, $800.00, $25.00 minimum, due Jan 27, all paid.

        Balance: the end of Jan 5, the $800 of Jan 3.  Minimum: 2% of $800 is
        $16.00, below the $25.00 floor.  Jan 16's payoff row pays $900.00, dated
        after Jan 5 and by Jan 27, so nothing is left three ways ($800 - $900 is
        below zero) and grace is kept.  It is the listing's Jan 27 entry, field
        for field: one body prices both.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)
        ctx = BalanceContext.build(card.user_id, as_of=_JAN_8)

        latest = _figures_off(card, ctx).statement.latest

        assert (latest.closes, latest.due_on) == (_JAN_5, _JAN_27)
        assert (latest.balance, latest.minimum) == (
            Decimal("800.00"), Decimal("25.00"),
        )
        assert latest.paid_with.payments == Decimal("900.00")
        assert _left(latest) == {_MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: _ZERO}
        assert latest.grace_kept is True
        assert latest == statements_to_fall_due(card, ctx)[0]

    def test_a_refund_by_the_due_date_helps_keep_grace(self, seed_user, seed_periods):
        """$800 owed at the close, a $100 refund Jan 10 and $700 paid Jan 20: grace kept.

        A refund is no payment toward the minimum (ruling#4258), but it lowers
        what is owed, so with it the statement is paid in full by Jan 27:
        $700 + $100 = $800, not below the $800 balance.  The payments alone,
        $700, would leave grace lost.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        add_txn(
            db.session, seed_user, seed_periods[0], "Visa refund",
            Decimal("100.00"), is_income=True, due_date=date(2026, 1, 10),
            account=card,
        )
        db.session.commit()
        _one_off(seed_user, card, seed_periods[1], "700.00", date(2026, 1, 20))

        latest = _figures(card, _JAN_8).statement.latest

        assert (latest.paid_with.payments, latest.paid_with.credits) == (
            Decimal("700.00"), Decimal("100.00"),
        )
        assert latest.grace_kept is True

    def test_after_its_due_date_a_late_payment_lowers_what_is_left(
        self, seed_user, seed_periods,
    ):
        """Read Jan 30: $300 by Jan 27 and $200 Jan 29 leave $300.00, grace lost.

        $800 bought Jan 3, $300 into the card dated Jan 20 and $200 dated Jan
        29, neither marked.  By the due date $300 was paid, below $800, so
        grace is lost.  Left of the statement: $800 - $300 - $200 = $300.00,
        the late payment counted; the minimum, $25.00, was met by Jan 20's
        $300; and everything on the card is $300.00 too.  The first payment
        after Jan 27 is Jan 29's $200.00.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _one_off(seed_user, card, seed_periods[1], "300.00", date(2026, 1, 20))
        _one_off(seed_user, card, seed_periods[1], "200.00", date(2026, 1, 29))

        figures = _figures(card, _JAN_30)
        latest = figures.statement.latest

        assert (latest.closes, latest.due_on, latest.balance) == (
            _JAN_5, _JAN_27, Decimal("800.00"),
        )
        assert latest.paid_with.payments == Decimal("300.00")
        assert latest.grace_kept is False
        assert _left(latest) == {
            _MINIMUM: _ZERO,
            _STATEMENT: Decimal("300.00"),
            _CARD: Decimal("300.00"),
        }
        assert latest.paid_with.next_payment == NextCardPayment(
            dated_on=date(2026, 1, 29), amount=Decimal("200.00"),
        )
        assert latest.lowered_by_true_ups is None
        assert figures.statement.purchases.cycle == CycleWindow(_JAN_5, date(2026, 2, 5))

    def test_a_true_up_since_the_close_is_named(self, seed_user, seed_periods):
        """Trued up to $300 owed Jan 20, read Jan 30: the Jan 5 statement names $500.00 lowered.

        $800 bought Jan 3, nothing recorded paid: the true-up's correction is
        $300 - $800, a $500.00 drop, dated Jan 20 (ruling#4159).  Its minimum
        stands, $25.00 left; the statement is capped at what is owed now,
        $300.00.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _true_up(card, "300.00", date(2026, 1, 20))

        latest = _figures(card, _JAN_30).statement.latest

        assert latest.lowered_by_true_ups.on == date(2026, 1, 20)
        assert latest.lowered_by_true_ups.by == Decimal("500.00")
        assert _left(latest)[_MINIMUM] == Decimal("25.00")
        assert _left(latest)[_STATEMENT] == Decimal("300.00")
        assert latest.grace_kept is False

    def test_the_transitional_cycle(self, seed_user, seed_periods):
        """Due the 27th, 22 days, then the 15th, 26 days, from Jan 10; read Jan 22.

        The latest statement is the short transitional cycle, Jan 6 to Jan 20
        (Feb 15 less 26), due Feb 15 under the terms in force at its close.  It
        holds the Jan 5 statement's unpaid $800 and the $100 of Jan 12: $900.00,
        its minimum 2% of $900 = $18.00, below the $25.00 floor.  Nothing is
        paid, so all of it is left and grace is lost.  The next close is Feb 17
        (Mar 15 less 26).
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), due_day=15, days=26)
        _bought(seed_user, card, seed_periods)

        statement = _figures(card, date(2026, 1, 22)).statement

        latest = statement.latest
        assert (latest.closes, latest.due_on) == (date(2026, 1, 20), date(2026, 2, 15))
        assert (latest.balance, latest.minimum) == (
            Decimal("900.00"), Decimal("25.00"),
        )
        assert _left(latest) == {
            _MINIMUM: Decimal("25.00"),
            _STATEMENT: Decimal("900.00"),
            _CARD: Decimal("900.00"),
        }
        assert latest.grace_kept is False
        assert statement.purchases.cycle == CycleWindow(date(2026, 1, 20), date(2026, 2, 17))

    def test_a_later_statement_due_the_same_day_holds_it(
        self, seed_user, seed_periods,
    ):
        """Due the 15th, 23 days then 10 from Mar 1; read Mar 3, before Mar 5 closes.

        Feb 20 and Mar 5 both fall due Mar 15, and the listing names Mar 15
        once, for the Mar 5 statement that holds Feb 20's.  The page names the
        Feb 20 statement by its close: $800.00 (bought Feb 10), its minimum
        $25.00 (2% is $16.00), due Mar 15.  What is left by Mar 15 is what a
        payment that day pays, the Mar 5 statement: $800 + $100 (Feb 25) =
        $900.00, its minimum 2% of $900 = $18.00, so $25.00.
        """
        card = _card(seed_user, due_day=15, days=23)
        _terms_from(card, date(2026, 3, 1), due_day=15, days=10)
        _spend(seed_user, card, seed_periods[2], "800.00", date(2026, 2, 10))
        _spend(seed_user, card, seed_periods[3], "100.00", date(2026, 2, 25))
        ctx = BalanceContext.build(card.user_id, as_of=date(2026, 3, 3))

        statement = _figures_off(card, ctx).statement

        latest = statement.latest
        assert (latest.closes, latest.due_on) == (date(2026, 2, 20), date(2026, 3, 15))
        assert (latest.balance, latest.minimum) == (
            Decimal("800.00"), Decimal("25.00"),
        )
        assert _left(latest) == {
            _MINIMUM: Decimal("25.00"),
            _STATEMENT: Decimal("900.00"),
            _CARD: Decimal("900.00"),
        }
        assert [
            (listed.closes, listed.due_on)
            for listed in statements_to_fall_due(card, ctx)
        ][0] == (date(2026, 3, 5), date(2026, 3, 15))
        assert statement.purchases.cycle == CycleWindow(date(2026, 2, 20), date(2026, 3, 5))

    @pytest.mark.usefixtures("seed_periods")
    def test_an_account_that_is_not_a_card_is_refused(self, seed_user):
        """Checking has no statement: the door says so rather than pricing one."""
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_8)

        with pytest.raises(ValueError, match="is not a credit card"):
            statement_closed_on(seed_user["account"], ctx, _JAN_5)


class TestWhatWasLeftAtTheDueDate:
    """The minimum and grace judge what was left at the due date's end (ruling#5785).

    Payments, refunds and true-ups dated by the due date count; money dated
    later never does.  What is left to pay now is a second read, which counts
    a late payment.
    """

    def test_a_payment_made_late_meets_nothing(self, seed_user, seed_periods):
        """$800 bought Jan 3 and $800 paid Jan 29, read Jan 30: the minimum missed, grace lost.

        By the end of Jan 27 nothing was paid: $25.00 of the minimum and all
        $800.00 were left, and everything on the card at the end of Jan 26,
        $800.00.  Now Jan 29's $800 counts: $800 - $800 = $0.00 left three
        ways.  The first payment after the due date is Jan 29's $800.00.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _one_off(seed_user, card, seed_periods[1], "800.00", date(2026, 1, 29))

        latest = _figures(card, _JAN_30).statement.latest

        assert latest.left_by_due_date == {
            _MINIMUM: Decimal("25.00"),
            _STATEMENT: Decimal("800.00"),
            _CARD: Decimal("800.00"),
        }
        assert _left(latest) == {_MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: _ZERO}
        assert latest.minimum_met is False
        assert latest.grace_kept is False
        assert latest.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert latest.paid_with.next_payment == NextCardPayment(
            dated_on=date(2026, 1, 29), amount=Decimal("800.00"),
        )

    def test_a_true_up_that_cleared_the_card_keeps_grace(self, seed_user, seed_periods):
        """Payoff rows, $800 Jan 3 and $100 Jan 12, trued up to $0.00 Jan 17 unmarked; read Jan 18.

        The true-up restates what is owed, so Jan 16's unmarked row pays
        $0.00 (ruling#2887) and no payment is recorded.  At the end of Jan 27
        the card owes $0.00, capping all three amounts at $0.00: the minimum
        met and grace kept (ruling#5785), where counting payments alone,
        $0.00 against $800.00, lost it.  The true-up lowered the card by $0 -
        $900 owed: $900.00 on Jan 17 (ruling#5786 states it).
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)
        _true_up(card, "0.00", date(2026, 1, 17))

        latest = _figures(card, date(2026, 1, 18)).statement.latest

        assert latest.paid_with.payments == _ZERO
        assert latest.left_by_due_date == {
            _MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: _ZERO,
        }
        assert latest.minimum_met is True
        assert latest.grace_kept is True
        assert latest.shortfall is None
        assert latest.lowered_by_true_ups == TrueUpDrop(
            on=date(2026, 1, 17), by=Decimal("900.00"),
        )

    @pytest.mark.parametrize(("trued_up_on", "left", "judged"), [
        (
            _JAN_27,
            {_MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: _ZERO},
            (True, True),
        ),
        (
            date(2026, 1, 28),
            {
                _MINIMUM: Decimal("25.00"),
                _STATEMENT: Decimal("800.00"),
                _CARD: Decimal("800.00"),
            },
            (False, False),
        ),
    ])
    def test_a_true_up_counts_dated_by_the_due_date(
        self, seed_user, seed_periods, trued_up_on, left, judged,
    ):
        """$800 bought Jan 3, nothing paid, trued up to $0.00; read Jan 30.

        Dated Jan 27, the due date itself, the true-up is inside what was owed
        at its end, $0.00: the minimum met and grace kept.  Dated Jan 28, the
        end of Jan 27 still owed $800.00, so $25.00 and $800.00 were left
        (everything on the card at the end of Jan 26 is $800.00 too).
        Either way nothing is left now, and the drop is $800.00 on its day.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _true_up(card, "0.00", trued_up_on)

        latest = _figures(card, _JAN_30).statement.latest

        assert latest.left_by_due_date == left
        assert (latest.minimum_met, latest.grace_kept) == judged
        assert _left(latest) == {_MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: _ZERO}
        assert latest.lowered_by_true_ups == TrueUpDrop(
            on=trued_up_on, by=Decimal("800.00"),
        )

    def test_a_cent_short_loses_grace(self, seed_user, seed_periods):
        """$800 owed at the close, $799.99 paid Jan 20, read Jan 8: one cent left, grace lost.

        $800.00 - $799.99 = $0.01 of the statement left by Jan 27, so it is
        paid in part; the $25.00 minimum is met by the $799.99.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _one_off(seed_user, card, seed_periods[1], "799.99", date(2026, 1, 20))

        latest = _figures(card, _JAN_8).statement.latest

        assert latest.left_by_due_date[_STATEMENT] == Decimal("0.01")
        assert latest.minimum_met is True
        assert latest.grace_kept is False
        assert latest.shortfall is StatementShortfall.PAID_IN_PART


class TestCreditUsed:
    """What is owed over the credit limit in force, and what is left."""

    def test_owed_over_the_limit(self, seed_user, seed_periods):
        """$900.00 owed of a $5,000.00 limit: $4,100.00 left, 18.00% used.

        900 / 5,000 = 0.18.
        """
        card = _dormant_card(seed_user)
        _terms_from(card, _TERMS_FROM, 27, 22, credit_limit=Decimal("5000.00"))
        _bought(seed_user, card, seed_periods)

        assert _figures(card, _JAN_8).statement.credit_used == CreditUsed(
            limit=Decimal("5000.00"), owed=Decimal("900.00"),
            left=Decimal("4100.00"), percent=Decimal("18.00"),
        )

    def test_the_limit_in_force_on_the_figures_day(self, seed_user, seed_periods):
        """The limit drops to $2,000 from Jan 10; read Jan 8, the figure is Jan 15's.

        The $900.00 is as of Jan 15, under the $2,000.00 limit: $1,100.00 left,
        900 / 2,000 = 45.00% used.
        """
        card = _dormant_card(seed_user)
        _terms_from(card, _TERMS_FROM, 27, 22, credit_limit=Decimal("5000.00"))
        _terms_from(card, date(2026, 1, 10), 27, 22, credit_limit=Decimal("2000.00"))
        _bought(seed_user, card, seed_periods)

        used = _figures(card, _JAN_8).statement.credit_used

        assert (used.limit, used.left, used.percent) == (
            Decimal("2000.00"), Decimal("1100.00"), Decimal("45.00"),
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_in_credit_uses_none(self, seed_user):
        """Trued up to a $50.00 credit: $5,050.00 left, 0% used."""
        card = _dormant_card(seed_user)
        _terms_from(card, _TERMS_FROM, 27, 22, credit_limit=Decimal("5000.00"))
        _true_up(card, "-50.00", _JAN_4)

        used = _figures(card, _JAN_8).statement.credit_used

        assert (used.owed, used.left, used.percent) == (
            Decimal("-50.00"), Decimal("5050.00"), _ZERO,
        )

    def test_no_limit_stated_has_none(self, seed_user, seed_periods):
        """Terms with no credit limit: no credit used, the statement all the same."""
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)

        statement = _figures(card, _JAN_8).statement

        assert statement.credit_used is None
        assert statement.latest.balance == Decimal("800.00")


class TestTheDayPath:
    """What is owed each day, from the latest statement's close to a due date."""

    def test_from_the_close_to_its_due_date(self, seed_user, seed_periods):
        """Read Jan 8: Jan 5 to Jan 27, the Jan 5 close and the Jan 27 due date marked.

        $800 from Jan 3, $900 from Jan 12, and Jan 16's payoff row pays the
        $900, so $0.00 from Jan 16.  Jan 5 is the last day the Jan 5
        statement covers.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)

        path = _figures(card, _JAN_8).statement.day_path

        expected = (
            [(date(2026, 1, day), Decimal("800.00")) for day in range(5, 12)]
            + [(date(2026, 1, day), Decimal("900.00")) for day in range(12, 16)]
            + [(date(2026, 1, day), _ZERO) for day in range(16, 28)]
        )
        assert path.owed_by_day == tuple(expected)
        assert path.closes == (_JAN_5,)
        assert path.due_dates == (_JAN_27,)

    def test_past_its_due_date_to_the_next(self, seed_user, seed_periods):
        """Read Jan 30, Jan 27 passed: Jan 5 to Feb 27, both closes and due dates marked.

        $800 from Jan 3; the $300 and $200 sent Jan 20 and Jan 29, unmarked,
        reach the card tomorrow, Jan 31: $800 - $500 = $300.00 from then.
        Jan 5 to Jan 31 is 27 days and Feb 1 to Feb 27 is 27: 54 points.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _one_off(seed_user, card, seed_periods[1], "300.00", date(2026, 1, 20))
        _one_off(seed_user, card, seed_periods[1], "200.00", date(2026, 1, 29))

        path = _figures(card, _JAN_30).statement.day_path

        owed_by_day = dict(path.owed_by_day)
        assert len(path.owed_by_day) == 54
        assert path.owed_by_day[0] == (_JAN_5, Decimal("800.00"))
        assert owed_by_day[_JAN_30] == Decimal("800.00")
        assert owed_by_day[date(2026, 1, 31)] == Decimal("300.00")
        assert path.owed_by_day[-1] == (date(2026, 2, 27), Decimal("300.00"))
        assert path.closes == (_JAN_5, date(2026, 2, 5))
        assert path.due_dates == (_JAN_27, date(2026, 2, 27))

    def test_an_earlier_statement_due_after_the_close_is_marked(
        self, seed_user, seed_periods,
    ):
        """Due the 27th, 22 days, then the 15th, 26 days, from Jan 10; read Jan 22.

        The latest statement closed Jan 20, due Feb 15, and the Jan 5 one is
        still due Jan 27: the path runs Jan 20 to Feb 15 and marks both.
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), due_day=15, days=26)
        _bought(seed_user, card, seed_periods)

        path = _figures(card, date(2026, 1, 22)).statement.day_path

        assert path.owed_by_day[0] == (date(2026, 1, 20), Decimal("900.00"))
        assert path.owed_by_day[-1][0] == date(2026, 2, 15)
        assert path.closes == (date(2026, 1, 20),)
        assert path.due_dates == (_JAN_27, date(2026, 2, 15))


class _Item(NamedTuple):
    """Money out of a card as a test places it: what it is called, its figure, its day."""

    name: str
    amount: str
    on: date


def _bill(seed_user, card, period, item, **settled):
    """A row of *item* on *card*, dated its day, committed.

    Projected unless *settled* lays a settled state on it (:func:`add_txn`).
    """
    add_txn(
        db.session, seed_user, period, item.name, Decimal(item.amount),
        due_date=item.on, account=card, **settled,
    )
    db.session.commit()


def _swipe(seed_user, envelope, card, item, posted_on=None):
    """*item*, bought on its day under *envelope*, put on *card* by the add door's CC tick.

    Posted on *posted_on* where given, the day the owner typed the bank took
    it; else nobody has seen it post.  Committed.
    """
    entry_service.create_entry(
        envelope.id, seed_user["user"].id, entry_service.EntryDetails(
            figure=typed(Decimal(item.amount)), description=item.name,
            purchased_on=item.on, on_card=True, card_account_id=card.id,
            settle_day=(
                None if posted_on is None
                else an_entered_day(posted_on)
            ),
        ),
    )
    db.session.commit()


def _envelope(seed_user, period, amount, account=None):
    """A Groceries envelope of *amount* in *period*, on *account* or checking, committed."""
    template = make_expense_template(
        db.session, seed_user, amount=amount, name="Groceries",
        category_key="Groceries", is_envelope=True,
        **({"account": account} if account is not None else {}),
    )
    row = generate_row_of(template, period)
    db.session.commit()
    return row


def _bought_this_cycle(seed_user, seed_periods):
    """task#5609's example: three charges this cycle, and what is not one.

    $800 Jan 3 (the Jan 5 statement's); Gas, $40, recorded as moved Jan 6;
    Groceries, $100 Jan 12, and Books, $20 Feb 5, the closing day, planned; a
    $15 refund Jan 10 (no charge); Dinner, $30 on Feb 6, the day after the close
    (the next cycle's).

    Returns:
        The card.
    """
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    _bill(
        seed_user, card, seed_periods[0], _Item("Gas", "40.00", date(2026, 1, 6)),
        status_enum=StatusEnum.DONE, settled_amount=Decimal("40.00"),
        settled_on=date(2026, 1, 6),
    )
    _spend(seed_user, card, seed_periods[0], "100.00", _JAN_12)
    add_txn(
        db.session, seed_user, seed_periods[0], "Visa refund",
        Decimal("15.00"), is_income=True, due_date=date(2026, 1, 10),
        account=card,
    )
    db.session.commit()
    _bill(seed_user, card, seed_periods[2], _Item("Books", "20.00", date(2026, 2, 5)))
    _bill(seed_user, card, seed_periods[2], _Item("Dinner", "30.00", date(2026, 2, 6)))
    return card


class TestThisCyclesPurchases:
    """The charges the card's balance takes in during the open cycle (task#5609).

    A dormant card has none, having no statement (:class:`TestWhatACardCannotAnswer`).
    """

    def test_recorded_and_planned_by_day_to_the_close(self, seed_user, seed_periods):
        """Read Jan 8, the cycle is Jan 6 to Feb 5: Gas, Groceries and Books.

        Jan 3's $800 is the Jan 5 statement's, and Feb 6's $30 Dinner, the day
        after the close, the next cycle's.  Gas, $40.00, is recorded as moved Jan
        6; Groceries ($100.00, Jan 12) and Books ($20.00, Feb 5, the closing
        day) are planned bills the card counts from their dates.  The $15
        refund Jan 10 is no charge.  The Jan 5 statement is $800.00 and the Feb
        5 one $800 + $40 + $100 + $20 - $15 = $945.00: the charges listed,
        $160.00, are what it took in beyond the Jan 5 one, less the refund.
        """
        card = _bought_this_cycle(seed_user, seed_periods)
        ctx = BalanceContext.build(card.user_id, as_of=_JAN_8)

        this_cycle = _figures_off(card, ctx).statement.purchases.charges

        assert this_cycle == (
            CardCharge(
                on=date(2026, 1, 6), bought_on=date(2026, 1, 6),
                name="Gas", owed=Decimal("40.00"),
                posted_on=date(2026, 1, 6),
            ),
            CardCharge(
                on=_JAN_12, bought_on=_JAN_12,
                name="Groceries", owed=Decimal("100.00"),
            ),
            CardCharge(
                on=date(2026, 2, 5), bought_on=date(2026, 2, 5),
                name="Books", owed=Decimal("20.00"),
            ),
        )
        listed = statements_to_fall_due(card, ctx)
        assert [(statement.closes, statement.balance) for statement in listed[:2]] == [
            (_JAN_5, Decimal("800.00")), (date(2026, 2, 5), Decimal("945.00")),
        ]
        assert sum(charge.owed for charge in this_cycle) == Decimal("160.00")

    def test_a_purchase_is_dated_by_the_day_it_posted(self, seed_user, seed_periods):
        """Kroger, $55 bought Jan 3 and posted Jan 6, is this cycle's; Shell is on its day.

        Posted after the Jan 5 close, the Kroger purchase is outside the Jan 5
        statement, $0.00, and inside the Feb 5 one, $55 + $25 = $80.00; it is
        listed Jan 6, recorded.  Shell, $25 bought Jan 7 and not seen to post,
        is listed Jan 7, not recorded.
        """
        card = _card(seed_user)
        groceries = _envelope(seed_user, seed_periods[0], "200.00")
        _swipe(
            seed_user, groceries, card, _Item("Kroger", "55.00", _JAN_3),
            posted_on=date(2026, 1, 6),
        )
        _swipe(seed_user, groceries, card, _Item("Shell", "25.00", date(2026, 1, 7)))
        ctx = BalanceContext.build(card.user_id, as_of=_JAN_8)

        statement = _figures_off(card, ctx).statement

        assert statement.latest.balance == _ZERO
        assert statements_to_fall_due(card, ctx)[1].balance == Decimal("80.00")
        assert statement.purchases.charges == (
            CardCharge(
                on=date(2026, 1, 6), bought_on=_JAN_3,
                name="Kroger", owed=Decimal("55.00"),
                posted_on=date(2026, 1, 6),
            ),
            CardCharge(
                on=date(2026, 1, 7), bought_on=date(2026, 1, 7),
                name="Shell", owed=Decimal("25.00"),
            ),
        )

    def test_a_purchase_posted_on_the_closing_day_is_on_that_statement(
        self, seed_user, seed_periods,
    ):
        """Kroger, $55 bought Jan 3 and posted Jan 5, the close: the Jan 5 statement's.

        The day it posted decides, and the closing day is the statement's last:
        the Jan 5 statement is $55.00 and the cycle after it lists nothing.
        """
        card = _card(seed_user)
        groceries = _envelope(seed_user, seed_periods[0], "200.00")
        _swipe(
            seed_user, groceries, card, _Item("Kroger", "55.00", _JAN_3),
            posted_on=_JAN_5,
        )

        statement = _figures(card, _JAN_8).statement

        assert (statement.latest.closes, statement.latest.balance) == (
            _JAN_5, Decimal("55.00"),
        )
        assert statement.purchases.charges == EMPTY_TUPLE

    @pytest.mark.parametrize(
        ("read_on", "latest_closed"),
        [(date(2026, 2, 5), _JAN_5), (date(2026, 2, 6), date(2026, 2, 5))],
        ids=["the-closing-day", "the-day-after"],
    )
    @pytest.mark.usefixtures("seed_periods")
    def test_on_the_closing_day_its_statement_is_still_open(
        self, seed_user, read_on, latest_closed,
    ):
        """Read Feb 5 the latest statement is Jan 5's, its last day not over; Feb 6, Feb 5's."""
        card = _card(seed_user)

        statement = _figures(card, read_on).statement

        assert statement.latest.closes == latest_closed
        assert statement.purchases.cycle.previous_close == latest_closed

    def test_an_envelopes_budget_is_where_the_card_takes_it_in(
        self, seed_user, seed_periods,
    ):
        """$800 of Groceries on the card in the Jan 2 paycheck, nothing spent; read Jan 8.

        Its row is dated Jan 2, in the cycle the Jan 5 statement closed, but
        money not yet spent lands no earlier than tomorrow (ruling R-G), so the
        card takes it in Jan 9: the Jan 5 statement is $0.00 and the Feb 5 one
        $800.00.  The list puts it Jan 9, in the cycle that statement ends.
        """
        card = _card(seed_user)
        row = _envelope(seed_user, seed_periods[0], "800.00", account=card)
        ctx = BalanceContext.build(card.user_id, as_of=_JAN_8)

        statement = _figures_off(card, ctx).statement

        assert row.due_date == date(2026, 1, 2)
        assert statement.purchases.charges == (
            CardCharge(
                on=date(2026, 1, 9), bought_on=date(2026, 1, 9),
                name="Groceries", owed=Decimal("800.00"),
            ),
        )
        assert statement.latest.balance == _ZERO
        assert [
            (listed.closes, listed.balance)
            for listed in statements_to_fall_due(card, ctx)[:2]
        ] == [(_JAN_5, _ZERO), (date(2026, 2, 5), Decimal("800.00"))]

    def test_the_transitional_cycle(self, seed_user, seed_periods):
        """Due the 27th, 22 days, then the 15th, 26 days, from Jan 10; read Jan 12.

        The open cycle is the short one from Jan 6 to Jan 20: Groceries, $100
        Jan 12, and Books, $20 Jan 20, its closing day.  Dinner, $30 on Jan 21,
        is the next cycle's, and Jan 3's $800 the last one's.
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), due_day=15, days=26)
        _bought(seed_user, card, seed_periods)
        _bill(seed_user, card, seed_periods[1], _Item("Books", "20.00", date(2026, 1, 20)))
        _bill(seed_user, card, seed_periods[1], _Item("Dinner", "30.00", date(2026, 1, 21)))

        statement = _figures(card, _JAN_12).statement

        assert statement.purchases.cycle == CycleWindow(_JAN_5, date(2026, 1, 20))
        assert statement.purchases.charges == (
            CardCharge(
                on=_JAN_12, bought_on=_JAN_12,
                name="Groceries", owed=Decimal("100.00"),
            ),
            CardCharge(
                on=date(2026, 1, 20), bought_on=date(2026, 1, 20),
                name="Books", owed=Decimal("20.00"),
            ),
        )


    @pytest.mark.usefixtures("seed_periods")
    def test_past_the_last_saved_paycheck_the_estimate(self, seed_user):
        """Due the 15th, 26 days, a $100 Phone bill on the 10th; read May 21, the last saved day.

        The latest statement closed May 20 (Jun 15 less 26) and the next closes
        Jun 19 (Jul 15 less 26).
        The open cycle runs May 21 to Jun 19, past the last saved paycheck (May
        21), and no row answers Jun 10's Phone yet: it is listed from the
        estimate, on Jun 10, not recorded.  The day path steps on it too: $500.00
        owed Jun 9 (the saved Jan 10 to May 10 bills, 5 x $100), $600.00 Jun 10.
        """
        card = _card(seed_user, due_day=15, days=26)
        _bill_on_the_10th(seed_user, card)

        statement = _figures(card, date(2026, 5, 21)).statement

        assert statement.purchases.charges == (
            CardCharge(
                on=date(2026, 6, 10), bought_on=date(2026, 6, 10),
                name="Phone", owed=Decimal("100.00"),
            ),
        )
        owed_by_day = dict(statement.day_path.owed_by_day)
        assert (owed_by_day[date(2026, 6, 9)], owed_by_day[date(2026, 6, 10)]) == (
            Decimal("500.00"), Decimal("600.00"),
        )


class TestWhatACardCannotAnswer:
    """A dormant card and an owner with no saved paycheck: the figures that exist."""

    def test_a_dormant_card_has_no_statement(self, seed_user, seed_periods):
        """No terms: no statement, close, limit or path; what it owes and its payment stand.

        $800 bought Jan 3, payoff rows each payday, which read no terms: owed
        $800.00 as of Jan 15, and Jan 16's row pays it.
        """
        card = _dormant_card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _payoff(seed_user, card)

        figures = _figures(card, _JAN_8)

        assert figures.statement is None
        assert (figures.owed, figures.owed_on) == (Decimal("800.00"), _JAN_15)
        assert figures.payments.taken_off == EMPTY_TUPLE
        assert figures.payments.pays_it.amount == Decimal("800.00")

    def test_no_saved_paycheck(self, seed_user):
        """No paycheck saved since Jan 5 2024, the card trued up to $250 owed Jan 3; read Jan 8.

        No paycheck holds Jan 8, so the figure is the day's own, $250.00 as of
        Jan 8.  The Jan 5 statement holds it: $250.00, minimum $25.00 (2% is
        $5.00), due Jan 27, all of it left.  No saved row is left to be the next
        payment, so the next payday's estimated one is it (step#4601): Jan 5 2024
        and 53 fortnights is Jan 16 2026, which pays the $250.00.  No line was
        drawn until then.
        """
        card = _card(seed_user)
        _payoff(seed_user, card)
        _true_up(card, "250.00", _JAN_3)

        figures = _figures(card, _JAN_8)

        assert (figures.owed, figures.owed_on) == (Decimal("250.00"), _JAN_8)
        assert figures.payments == CardPaymentLines(taken_off=(), pays_it=CardNextPayment(
            dated_on=_JAN_16, amount=Decimal("250.00"),
            leaves=seed_user["account"].name, on_paydays=True,
        ))
        latest = figures.statement.latest
        assert (latest.closes, latest.balance, latest.minimum, latest.due_on) == (
            _JAN_5, Decimal("250.00"), Decimal("25.00"), _JAN_27,
        )
        assert _left(latest)[_STATEMENT] == Decimal("250.00")
        assert figures.statement.day_path.owed_by_day[0] == (
            _JAN_5, Decimal("250.00"),
        )
