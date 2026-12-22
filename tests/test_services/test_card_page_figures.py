"""
Shekel Budget App -- the figures of a card's own page, as one value

Step#1035's task#5548, rulings #5541, #5542 and #5543: what the card owes and
the day it is as of, its next payment, its latest statement until the next one
closes (close, balance, due date, minimum, what is left, grace kept, what
true-ups lowered it by), the next close, the credit used, and the day-by-day
path from the latest statement to its due date.  Each figure is computed by
hand in the test that asserts it.

**The calendar** is ``seed_periods``': ten paychecks from Fri Jan 2 2026,
paydays Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24
and May 8, the last ending May 21.  **The card** opens owing $0.00 on Jan 2,
closes on the 5th and falls due on the 27th, its minimum 2% of the balance with
a $25.00 floor, unless a test states other terms.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    NextCardPayment,
    statement_closed_on,
    statements_to_fall_due,
)
from app.services.card_figures import CardNextPayment, CreditUsed
from app.services.card_page import card_page_figures
from app.services.card_terms import set_terms
from tests._test_helpers import add_txn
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
    return card_page_figures(card, BalanceContext.build(card.user_id, as_of=as_of))


def _left(statement):
    """*statement*'s still to pay, by amount."""
    return {mode: statement.still_to_pay[mode] for mode in (_MINIMUM, _STATEMENT, _CARD)}


def _bought(seed_user, card, seed_periods):
    """$800 on *card* Jan 3 and $100 Jan 12, both in the Jan 2 paycheck."""
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    _spend(seed_user, card, seed_periods[0], "100.00", _JAN_12)


def _terms_from(card, effective_date, close_day, due_day, credit_limit=None):
    """State *card*'s terms in force from *effective_date*, flushed."""
    set_terms(card.id, card.user_id, effective_date, {
        **_terms(close_day, due_day), "credit_limit": credit_limit,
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
        """Payoff rows each payday: the next is Jan 16 at $900.00, from checking.

        Jan 16's row pays what the card owes at the end of Jan 15, the
        headline's own figure: $800 + $100 = $900.00.  Jan 2's row is dated
        before the pass's day, so it is not next.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)

        figures = _figures(card, _JAN_8)

        assert figures.owed == Decimal("900.00")
        assert figures.next_payment == CardNextPayment(
            dated_on=_JAN_16, amount=Decimal("900.00"),
            leaves=seed_user["account"].name,
        )

    def test_no_payment_has_no_next(self, seed_user, seed_periods):
        """A card no payment names has no next payment; the rest still stands."""
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)

        figures = _figures(card, _JAN_8)

        assert figures.next_payment is None
        assert figures.statement is not None


class TestTheLatestStatement:
    """The statement that closed last, until the next one closes."""

    def test_before_its_due_date_it_is_the_listings(self, seed_user, seed_periods):
        """Read Jan 8: the Jan 5 statement, $800.00, $25.00 minimum, due Jan 27, all paid.

        Balance: the end of Jan 4, the $800 of Jan 3.  Minimum: 2% of $800 is
        $16.00, below the $25.00 floor.  Jan 16's payoff row pays $900.00, dated
        after Jan 4 and by Jan 27, so nothing is left three ways ($800 - $900 is
        below zero) and grace is kept.  It is the listing's Jan 27 entry, field
        for field: one body prices both.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)
        ctx = BalanceContext.build(card.user_id, as_of=_JAN_8)

        latest = card_page_figures(card, ctx).statement.latest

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
        assert figures.statement.next_close == date(2026, 2, 5)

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
        """Close 5 due 27, then close 20 due 15 from Jan 10; read Jan 22.

        The latest statement is the short transitional cycle ``[Jan 5, Jan
        20)``, due Feb 15 under the terms in force at its close.  It holds the
        Jan 5 statement's unpaid $800 and the $100 of Jan 12: $900.00, its
        minimum 2% of $900 = $18.00, below the $25.00 floor.  Nothing is paid,
        so all of it is left and grace is lost.  The next close is Feb 20.
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), close_day=20, due_day=15)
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
        assert statement.next_close == date(2026, 2, 20)

    def test_a_later_statement_due_the_same_day_holds_it(
        self, seed_user, seed_periods,
    ):
        """Close 20 due 15, then close 5 from Mar 1; read Mar 3, before Mar 5 closes.

        Feb 20 and Mar 5 both fall due Mar 15, and the listing names Mar 15
        once, for the Mar 5 statement that holds Feb 20's.  The page names the
        Feb 20 statement by its close: $800.00 (bought Feb 10), its minimum
        $25.00 (2% is $16.00), due Mar 15.  What is left by Mar 15 is what a
        payment that day pays, the Mar 5 statement: $800 + $100 (Feb 25) =
        $900.00, its minimum 2% of $900 = $18.00, so $25.00.
        """
        card = _card(seed_user, close_day=20, due_day=15)
        _terms_from(card, date(2026, 3, 1), close_day=5, due_day=15)
        _spend(seed_user, card, seed_periods[2], "800.00", date(2026, 2, 10))
        _spend(seed_user, card, seed_periods[3], "100.00", date(2026, 2, 25))
        ctx = BalanceContext.build(card.user_id, as_of=date(2026, 3, 3))

        statement = card_page_figures(card, ctx).statement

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
        assert statement.next_close == date(2026, 3, 5)

    @pytest.mark.usefixtures("seed_periods")
    def test_an_account_that_is_not_a_card_is_refused(self, seed_user):
        """Checking has no statement: the door says so rather than pricing one."""
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_8)

        with pytest.raises(ValueError, match="is not a credit card"):
            statement_closed_on(seed_user["account"], ctx, _JAN_5)


class TestCreditUsed:
    """What is owed over the credit limit in force, and what is left."""

    def test_owed_over_the_limit(self, seed_user, seed_periods):
        """$900.00 owed of a $5,000.00 limit: $4,100.00 left, 18.00% used.

        900 / 5,000 = 0.18.
        """
        card = _dormant_card(seed_user)
        _terms_from(card, _TERMS_FROM, 5, 27, credit_limit=Decimal("5000.00"))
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
        _terms_from(card, _TERMS_FROM, 5, 27, credit_limit=Decimal("5000.00"))
        _terms_from(card, date(2026, 1, 10), 5, 27, credit_limit=Decimal("2000.00"))
        _bought(seed_user, card, seed_periods)

        used = _figures(card, _JAN_8).statement.credit_used

        assert (used.limit, used.left, used.percent) == (
            Decimal("2000.00"), Decimal("1100.00"), Decimal("45.00"),
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_in_credit_uses_none(self, seed_user):
        """Trued up to a $50.00 credit: $5,050.00 left, 0% used."""
        card = _dormant_card(seed_user)
        _terms_from(card, _TERMS_FROM, 5, 27, credit_limit=Decimal("5000.00"))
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
    """What is owed each day, from the latest statement's balance to a due date."""

    def test_from_the_close_to_its_due_date(self, seed_user, seed_periods):
        """Read Jan 8: Jan 4 to Jan 27, the Jan 5 close and the Jan 27 due date marked.

        $800 from Jan 3, $900 from Jan 12, and Jan 16's payoff row pays the
        $900, so $0.00 from Jan 16.  Jan 4's point is the Jan 5 statement's
        balance.
        """
        card = _card(seed_user)
        _bought(seed_user, card, seed_periods)
        _payoff(seed_user, card)

        path = _figures(card, _JAN_8).statement.day_path

        expected = (
            [(date(2026, 1, day), Decimal("800.00")) for day in range(4, 12)]
            + [(date(2026, 1, day), Decimal("900.00")) for day in range(12, 16)]
            + [(date(2026, 1, day), _ZERO) for day in range(16, 28)]
        )
        assert path.owed_by_day == tuple(expected)
        assert path.closes == (_JAN_5,)
        assert path.due_dates == (_JAN_27,)

    def test_past_its_due_date_to_the_next(self, seed_user, seed_periods):
        """Read Jan 30, Jan 27 passed: Jan 4 to Feb 27, both closes and due dates marked.

        $800 from Jan 3; the $300 and $200 sent Jan 20 and Jan 29, unmarked,
        reach the card tomorrow, Jan 31: $800 - $500 = $300.00 from then.
        Jan 4 to Jan 31 is 28 days and Feb 1 to Feb 27 is 27: 55 points.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _one_off(seed_user, card, seed_periods[1], "300.00", date(2026, 1, 20))
        _one_off(seed_user, card, seed_periods[1], "200.00", date(2026, 1, 29))

        path = _figures(card, _JAN_30).statement.day_path

        owed_by_day = dict(path.owed_by_day)
        assert len(path.owed_by_day) == 55
        assert path.owed_by_day[0] == (_JAN_4, Decimal("800.00"))
        assert owed_by_day[_JAN_30] == Decimal("800.00")
        assert owed_by_day[date(2026, 1, 31)] == Decimal("300.00")
        assert path.owed_by_day[-1] == (date(2026, 2, 27), Decimal("300.00"))
        assert path.closes == (_JAN_5, date(2026, 2, 5))
        assert path.due_dates == (_JAN_27, date(2026, 2, 27))

    def test_an_earlier_statement_due_after_the_close_is_marked(
        self, seed_user, seed_periods,
    ):
        """Close 5 due 27, then close 20 due 15 from Jan 10; read Jan 22.

        The latest statement closed Jan 20, due Feb 15, and the Jan 5 one is
        still due Jan 27: the path runs Jan 19 to Feb 15 and marks both.
        """
        card = _card(seed_user)
        _terms_from(card, date(2026, 1, 10), close_day=20, due_day=15)
        _bought(seed_user, card, seed_periods)

        path = _figures(card, date(2026, 1, 22)).statement.day_path

        assert path.owed_by_day[0] == (date(2026, 1, 19), Decimal("900.00"))
        assert path.owed_by_day[-1][0] == date(2026, 2, 15)
        assert path.closes == (date(2026, 1, 20),)
        assert path.due_dates == (_JAN_27, date(2026, 2, 15))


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
        assert figures.next_payment.amount == Decimal("800.00")

    def test_no_saved_paycheck(self, seed_user):
        """No paycheck saved, the card trued up to $250 owed Jan 3; read Jan 8.

        No paycheck holds Jan 8, so the figure is the day's own, $250.00 as of
        Jan 8.  The Jan 5 statement holds it: $250.00, minimum $25.00 (2% is
        $5.00), due Jan 27, all of it left.  No row exists to be the next
        payment.
        """
        card = _card(seed_user)
        _payoff(seed_user, card)
        _true_up(card, "250.00", _JAN_3)

        figures = _figures(card, _JAN_8)

        assert (figures.owed, figures.owed_on) == (Decimal("250.00"), _JAN_8)
        assert figures.next_payment is None
        latest = figures.statement.latest
        assert (latest.closes, latest.balance, latest.minimum, latest.due_on) == (
            _JAN_5, Decimal("250.00"), Decimal("25.00"), _JAN_27,
        )
        assert _left(latest)[_STATEMENT] == Decimal("250.00")
        assert figures.statement.day_path.owed_by_day[0] == (
            _JAN_4, Decimal("250.00"),
        )
