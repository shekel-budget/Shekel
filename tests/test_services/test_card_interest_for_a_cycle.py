"""
Shekel Budget App -- the interest a card charges for a cycle, read off its balance

Step#1246's task#6122, ruling#6125 (the card's agreement decides) and the card's
Decision 10: which part of the balance accrues on each day, by whether the two
statements before the cycle's close were paid in full on time.  The walk of the
days is ``test_card_interest.py``'s.

**The card** opens owing $0.00, closes on the 5th and falls due on the
27th, at 29%, unless a test says so.  $800.00 is bought on Jan 3 and posted.  The
cycle closing Feb 5 is Jan 6 to Feb 5, 31 days; the one closing Mar 5 is Feb 6
to Mar 5, 28 days.  Read on Apr 6, all of it past, unless a test says so.

**What a close charges is owed from that day** (step#1247), so a later cycle accrues
it: $800.00 unpaid is charged $19.94 on Feb 5, and the Feb 5 statement is $819.94.

**Every figure is worked by hand** from ``n`` days' growth of one balance at a
day rate of ``0.29 / 365``, to the digits shown:

====  ===========
days  growth
====  ===========
1     0.000794521
2     0.001589672
4     0.003181872
7     0.005574918
8     0.006373868
9     0.007173453
10    0.007973673
11    0.008774528
12    0.009576020
13    0.010378149
14    0.011180916
19    0.015204324
20    0.016010925
23    0.018434574
24    0.019243741
28    0.022486844
29    0.023299231
30    0.024112263
31    0.024925941
====  ===========
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.balance_at._card_cycle_doors import card_interest
from app.services.balance_at._card_interest import StatementNotKnown
from app.services.card_apr import set_apr
from app.services.card_interest import AprNotStated
from app.services.card_terms import set_terms
from tests._test_helpers import create_account_of_type, restate_account_opening
from tests.test_services.test_card_page_figures import (
    _envelope,
    _Item,
    _swipe,
    _terms_from,
)
from tests.test_services.test_card_payment_dates import _bought_and_refunded
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import (
    _card,
    _one_off,
    _settle,
    _spent,
    _works_out,
)
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM, _terms

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_8 = date(2026, 1, 8)
_JAN_20 = date(2026, 1, 20)
_JAN_26 = date(2026, 1, 26)
_JAN_27 = date(2026, 1, 27)
_FEB_5 = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_MAR_5 = date(2026, 3, 5)
_APR_5 = date(2026, 4, 5)
_APR_6 = date(2026, 4, 6)


def _at_29(card):
    """*card*, its APR 29% from before its books open, flushed."""
    set_apr(card.id, date(2025, 1, 1), Decimal("0.29000"))
    db.session.flush()
    return card


def _bought(seed_user, seed_periods, card=None):
    """The card at 29%, $800.00 bought on it Jan 3 and posted that day."""
    card = _at_29(card or _card(seed_user))
    _spent(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


def _opened_owing(seed_user, amount, opened_on):
    """The card at 29%, its books opened on *opened_on* owing *amount*, flushed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=-Decimal(amount), observed_on=opened_on,
    )
    db.session.flush()
    # The factory opens books early, so that any row fits after them.
    restate_account_opening(db.session, card, opened_on)
    set_terms(card.id, card.user_id, _TERMS_FROM, _terms(27, 22))
    return _at_29(card)


def _paid(seed_user, card, period, payment):
    """A *payment* into *card*: ``(amount, the day it is dated, the day it moved)``."""
    amount, dated, moved = payment
    _settle(_one_off(seed_user, card, period, amount, dated), moved)


def _charge(card, closes, as_of=_APR_6):
    """What a fresh pass held at *as_of* says the cycle closing on *closes* is charged."""
    return card_interest(
        card, BalanceContext.build(card.user_id, as_of=as_of), closes,
    )


class TestTheFirstMissedStatement:
    """The one before it was paid: only what was unpaid at the due date accrues, from day one."""

    def test_nothing_paid(self, seed_user, seed_periods):
        """$800.00 on all 31 days: x 0.024925941 = 19.940753."""
        card = _bought(seed_user, seed_periods)

        assert _charge(card, _FEB_5) == Decimal("19.94")

    def test_what_was_repaid_in_time_never_accrues(self, seed_user, seed_periods):
        """$500 paid Jan 20: $300.00 on all 31 days, 7.477782, not $800 until Jan 20."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("500.00", _JAN_20, _JAN_20))

        assert _charge(card, _FEB_5) == Decimal("7.48")

    def test_a_payment_not_marked_counts_from_its_own_day(self, seed_user, seed_periods):
        """The same $500 dated Jan 20, unmarked and read Feb 2: still $7.48.

        The card's balance takes it in on Feb 3, the day after the read; counted
        then, all $800.00 would have been unpaid at the due date.
        """
        card = _bought(seed_user, seed_periods)
        _one_off(seed_user, card, seed_periods[1], "500.00", _JAN_20)

        assert _charge(card, _FEB_5, date(2026, 2, 2)) == Decimal("7.48")

    def test_a_worked_out_payment_not_marked_counts_at_its_price(
        self, seed_user, seed_periods,
    ):
        """The minimum scheduled on due dates, Jan 27's row unmarked and read Feb 2: $19.32.

        It asks $25.00 on the due date, so $775.00 accrues on all 31 days:
        775 x 0.024925941 = 19.317604.  Left out, it would be $800.00.
        """
        card = _bought(seed_user, seed_periods)
        _works_out(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT, on_due_dates=True)

        assert _charge(card, _FEB_5, date(2026, 2, 2)) == Decimal("19.32")

    def test_paid_in_full_late(self, seed_user, seed_periods):
        """$800 dated Jan 27, moved Jan 30 (finding#6106): 24 days of $800.00, Jan 6 to 29.

        x 0.019243741 = 15.394993, and that interest for the 7 days left:
        x 0.005574918 = 0.085826.  Together 15.480819.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_27, date(2026, 1, 30)))

        assert _charge(card, _FEB_5) == Decimal("15.48")

    @pytest.mark.parametrize("posted_on", [_JAN_8, date(2026, 1, 11)])
    def test_a_new_purchase_accrues_from_the_day_it_was_bought(
        self, seed_user, seed_periods, posted_on,
    ):
        """$100 bought Jan 8, whichever day it posts: 2 days of $800.00, then 29 of $900.00.

        800 x 0.001589672 = 1.271738; 901.271738 x 0.023299231 = 20.998938.
        Together 22.270676.  From Jan 11, the later posting day, it is 22.03.
        """
        card = _bought(seed_user, seed_periods)
        groceries = _envelope(seed_user, seed_periods[0], "200.00")
        _swipe(
            seed_user, groceries, card, _Item("Kroger", "100.00", _JAN_8),
            posted_on=posted_on,
        )

        assert _charge(card, _FEB_5) == Decimal("22.27")

    def test_never_before_the_cycle_opened(self, seed_user, seed_periods):
        """$100 bought Jan 4 and posted Jan 7 is this cycle's: $900.00 all 31 days, 22.433347."""
        card = _bought(seed_user, seed_periods)
        groceries = _envelope(seed_user, seed_periods[0], "200.00")
        _swipe(
            seed_user, groceries, card, _Item("Kroger", "100.00", date(2026, 1, 4)),
            posted_on=date(2026, 1, 7),
        )

        assert _charge(card, _FEB_5) == Decimal("22.43")

    def test_a_balance_update_by_the_due_date_counts_from_the_first_day(
        self, seed_user, seed_periods,
    ):
        """Nothing recorded paid, the card updated to $300.00 owed on Jan 20: $7.48."""
        card = _bought(seed_user, seed_periods)
        _true_up(card, "300.00", _JAN_20)

        assert _charge(card, _FEB_5) == Decimal("7.48")


class TestABalanceUpdateThatRaisesTheCard:
    """The updates since the cycle opened, added up: a net rise is a new charge on its day."""

    def test_it_accrues_from_the_day_of_the_update(self, seed_user, seed_periods):
        """$800.00 updated to $1,300.00 Jan 26: 20 days of $800.00, then 11 of $1,300.00.

        800 x 0.016010925 = 12.808740; 1312.808740 x 0.008774528 = 11.519277.
        Together 24.328017.  As old debt it would be $1,300.00 all 31 days, $32.40.
        """
        card = _bought(seed_user, seed_periods)
        _true_up(card, "1300.00", _JAN_26)

        assert _charge(card, _FEB_5) == Decimal("24.33")

    def test_after_the_due_date_too(self, seed_user, seed_periods):
        """Updated Jan 29 instead: 23 days of $800.00, then 8 of $1,300.00.

        800 x 0.018434574 = 14.747659; 1314.747659 x 0.006373868 = 8.380028.
        Together 23.127687.
        """
        card = _bought(seed_user, seed_periods)
        _true_up(card, "1300.00", date(2026, 1, 29))

        assert _charge(card, _FEB_5) == Decimal("23.13")

    def test_what_was_left_of_the_statement_keeps_its_own_days(
        self, seed_user, seed_periods,
    ):
        """$700 paid Jan 20, then $100.00 owed updated to $600.00 Jan 26.

        $100.00 for 20 days, then $600.00 for 11: 100 x 0.016010925 = 1.601093;
        601.601093 x 0.008774528 = 5.278766.  Together 6.879858.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("700.00", _JAN_20, _JAN_20))
        _true_up(card, "600.00", _JAN_26)

        assert _charge(card, _FEB_5) == Decimal("6.88")

    def test_it_stays_out_where_new_purchases_do(self, seed_user, seed_periods):
        """Missed, then $819.94 paid Feb 20 and $500.00 owed typed Feb 21: $9.27 all the same.

        The Feb 5 statement was paid in full, so its cycle is charged for the 14
        days of $819.94 alone, as beside a $100 purchase.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[3], ("819.94", _FEB_20, _FEB_20))
        _true_up(card, "500.00", date(2026, 2, 21))

        assert _charge(card, _MAR_5) == Decimal("9.27")

    @pytest.mark.parametrize("typed", ["1300.00", "300.00"])
    def test_one_put_right_by_the_due_date_changes_nothing(
        self, seed_user, seed_periods, typed,
    ):
        """*typed* by mistake on Jan 10 and put right to $800.00 on Jan 20: $19.94."""
        card = _bought(seed_user, seed_periods)
        _true_up(card, typed, date(2026, 1, 10))
        _true_up(card, "800.00", _JAN_20)

        assert _charge(card, _FEB_5) == Decimal("19.94")


class TestABalanceTypedOnTheClosingDay:
    """It holds the interest charged at that close, so a rise is no purchase of that day."""

    @pytest.mark.parametrize("typed", ["800.00", "819.94", "919.94"])
    def test_a_rise_accrues_nothing_for_that_close(self, seed_user, seed_periods, typed):
        """$19.94 whatever is typed on Feb 5: read as a purchase, $819.94 made it $19.96."""
        card = _bought(seed_user, seed_periods)
        _true_up(card, typed, _FEB_5)

        assert _charge(card, _FEB_5) == Decimal("19.94")

    def test_it_accrues_from_the_day_after(self, seed_user, seed_periods):
        """$919.94 typed Feb 5: Mar 5 charges 919.94 x 0.022486844 = 20.686547."""
        card = _bought(seed_user, seed_periods)
        _true_up(card, "919.94", _FEB_5)

        assert _charge(card, _MAR_5) == Decimal("20.69")

    def test_nor_does_one_after_a_drop(self, seed_user, seed_periods):
        """$500.00 typed Jan 20 and $512.46 on Feb 5: 500 x 0.024925941 = 12.462971.

        With the $12.46 accruing on Feb 5 it is 12.472870, $12.47.
        """
        card = _bought(seed_user, seed_periods)
        _true_up(card, "500.00", _JAN_20)
        _true_up(card, "512.46", _FEB_5)

        assert _charge(card, _FEB_5) == Decimal("12.46")

    def test_a_drop_is_a_payment_by_the_close(self, seed_user, seed_periods):
        """$500.00 typed Feb 5: 30 days of $800.00, then one of $500.00.

        800 x 0.024112263 = 19.289810; 519.289810 x 0.000794521 = 0.412586.
        Together 19.702397.
        """
        card = _bought(seed_user, seed_periods)
        _true_up(card, "500.00", _FEB_5)

        assert _charge(card, _FEB_5) == Decimal("19.70")


class TestAfterAMissedStatement:
    """The Jan 5 statement missed: the cycle closing Mar 5 accrues what is owed each day."""

    def test_missed_again(self, seed_user, seed_periods):
        """$819.94 on all 28 days: x 0.022486844 = 18.437863."""
        card = _bought(seed_user, seed_periods)

        assert _charge(card, _MAR_5) == Decimal("18.44")

    def test_what_is_repaid_in_time_accrued_until_then(self, seed_user, seed_periods):
        """$500 paid Feb 20: 14 days of $819.94, then 14 of $319.94.

        819.94 x 0.011180916 = 9.167680; 329.107680 x 0.011180916 = 3.679725.
        Together 12.847405, where a first miss would be $319.94 throughout, 7.19.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[3], ("500.00", _FEB_20, _FEB_20))

        assert _charge(card, _MAR_5) == Decimal("12.85")

    def test_paid_in_full_it_is_charged_until_paid_and_purchases_are_not(
        self, seed_user, seed_periods,
    ):
        """$819.94 paid Feb 20, $100 bought Feb 10: 14 days of $819.94 and its interest alone.

        819.94 x 0.011180916 = 9.167680; that x 0.011180916 = 0.102503.  Together
        9.270183.  The $100 accruing too would make it $11.19.
        """
        card = _bought(seed_user, seed_periods)
        _spent(seed_user, card, seed_periods[2], "100.00", _FEB_10)
        _paid(seed_user, card, seed_periods[3], ("819.94", _FEB_20, _FEB_20))

        assert _charge(card, _MAR_5) == Decimal("9.27")

    def test_paid_short_by_the_interest_it_was_not_paid_in_full(
        self, seed_user, seed_periods,
    ):
        """The same with $800.00 paid: $19.94 of the statement is missed, so the $100 accrues too.

        4 days of $819.94: x 0.003181872 = 2.608944; 10 of $919.94: 922.548944 x
        0.007973673 = 7.356103; 14 of $119.94: 129.905047 x 0.011180916 = 1.452457.
        Together 11.417504.
        """
        card = _bought(seed_user, seed_periods)
        _spent(seed_user, card, seed_periods[2], "100.00", _FEB_10)
        _paid(seed_user, card, seed_periods[3], ("800.00", _FEB_20, _FEB_20))

        assert _charge(card, _MAR_5) == Decimal("11.42")

    def test_two_in_a_row_paid_in_full_stop_it(self, seed_user, seed_periods):
        """Feb 5's $819.94 paid Feb 20 and Mar 5's $109.27 paid Mar 10: Apr 5 charges $0.00.

        Mar 5's statement is the $100 bought Feb 10 and the $9.27 charged that day.
        """
        card = _bought(seed_user, seed_periods)
        _spent(seed_user, card, seed_periods[2], "100.00", _FEB_10)
        _paid(seed_user, card, seed_periods[3], ("819.94", _FEB_20, _FEB_20))
        mar_10 = date(2026, 3, 10)
        _paid(seed_user, card, seed_periods[4], ("109.27", mar_10, mar_10))

        assert _charge(card, _APR_5) == _ZERO


class TestARefund:
    """It counts from the day it was made, as a purchase does from the day it was bought."""

    @pytest.mark.parametrize("posted_on", [None, date(2026, 1, 30)])
    def test_made_by_the_due_date_it_keeps_grace(
        self, seed_user, seed_periods, posted_on,
    ):
        """$700 paid and $100 refunded Jan 20, in flight or posted Jan 30: $0.00.

        Counted from the day it posted, $100.00 would have been unpaid at the
        due date, and would accrue until Jan 30: $1.94.
        """
        card = _at_29(_card(seed_user))
        _bought_and_refunded(
            seed_user, card, seed_periods[0],
            bought=("800.00", _JAN_3), refund=("100.00", _JAN_20, posted_on),
        )
        _paid(seed_user, card, seed_periods[1], ("700.00", _JAN_20, _JAN_20))

        assert _charge(card, _FEB_5) == _ZERO

    def test_a_new_purchases_refund_comes_off_the_statement(
        self, seed_user, seed_periods,
    ):
        """$500 bought Jan 8 and returned Jan 9, posted Jan 26, $800.00 missed: $19.13.

        A refund by the due date counts toward the statement whatever it
        returns, so $300.00 of it accrues from the first day and the $500 from
        Jan 8: 2 days of $300.00, then 29 of $800.00.  300 x 0.001589672 =
        0.476902; 800.476902 x 0.023299231 = 18.650496.  Together 19.127398.
        """
        card = _bought(seed_user, seed_periods)
        _bought_and_refunded(
            seed_user, card, seed_periods[0],
            bought=("500.00", _JAN_8),
            refund=("500.00", date(2026, 1, 9), _JAN_26),
        )

        assert _charge(card, _FEB_5) == Decimal("19.13")


class TestACardInGrace:
    """Paid in full on time, twice: nothing accrues, and nothing else is asked."""

    def test_no_rate_is_needed(self, seed_user, seed_periods):
        """No APR stated and the $800 paid Jan 20: $0.00."""
        card = _card(seed_user)
        _spent(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_20, _JAN_20))

        assert _charge(card, _FEB_5) == _ZERO

    def test_missed_with_no_rate_it_is_not_worked_out(self, seed_user, seed_periods):
        """No APR stated and nothing paid: the first day that accrued is named, Jan 6."""
        card = _card(seed_user)
        _spent(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        assert _charge(card, _FEB_5) == AprNotStated(on=date(2026, 1, 6))


class TestAStatementFromBeforeTheBooks:
    """Not known, so a charge resting on one is not worked out."""

    def test_the_charge_waits_for_two_known_statements(self, seed_user, seed_periods):
        """Opened Jan 10 owing $532.33, paid Jan 27: Feb 5 and Mar 5 not known, Apr 5 $0.00.

        Feb 5's rests on the Dec 5 and Jan 5 statements and Mar 5's on Jan 5's
        and Feb 5's; Dec 5 and Jan 5 closed before Jan 10.
        """
        card = _opened_owing(seed_user, "532.33", date(2026, 1, 10))
        _paid(seed_user, card, seed_periods[1], ("532.33", _JAN_27, _JAN_27))

        assert _charge(card, _FEB_5) == StatementNotKnown(closes=date(2025, 12, 5))
        assert _charge(card, _MAR_5) == StatementNotKnown(closes=date(2026, 1, 5))
        assert _charge(card, _APR_5) == _ZERO

    @pytest.mark.usefixtures("seed_periods")
    def test_one_closing_the_day_they_open_is_known(self, seed_user):
        """Opened Jan 5 owing $800.00 and nothing paid: Jan 5's was missed, so Mar 5 is $17.99.

        28 days of $800.00: Feb 5's charge rests on Dec 5's statement, which is not
        known, so it added nothing.
        """
        card = _opened_owing(seed_user, "800.00", date(2026, 1, 5))

        assert _charge(card, _MAR_5) == Decimal("17.99")


class TestACycleCutShort:
    """Due the 15th, closing 23 days before, then 10 days from Mar 1: Feb 20, then Mar 5.

    Both fall due on Mar 15.  The one before them closed Jan 23, due Feb 15.
    """

    @staticmethod
    def _card(seed_user):
        """The card at 29% on those terms."""
        card = _card(seed_user, due_day=15, days=23)
        _terms_from(card, date(2026, 3, 1), due_day=15, days=10)
        return _at_29(card)

    def test_a_statement_not_due_by_the_close_starts_no_charge(
        self, seed_user, seed_periods,
    ):
        """$800 bought Feb 10 and unpaid: Feb 20's is not due until after Mar 5, so $0.00."""
        card = self._card(seed_user)
        _spent(seed_user, card, seed_periods[2], "800.00", _FEB_10)

        assert _charge(card, _MAR_5) == _ZERO

    def test_nor_does_it_read_as_missed_before_the_next(self, seed_user, seed_periods):
        """$500 paid Mar 10: a first miss, $300.00 on all 31 days to Apr 5, 7.477782.

        Read as missed before Mar 5, Feb 20's would charge $800.00 until Mar 10,
        $9.10.
        """
        card = self._card(seed_user)
        _spent(seed_user, card, seed_periods[2], "800.00", _FEB_10)
        mar_10 = date(2026, 3, 10)
        _paid(seed_user, card, seed_periods[4], ("500.00", mar_10, mar_10))

        assert _charge(card, _APR_5) == Decimal("7.48")

    def test_after_one_already_missed_what_is_owed_accrues(self, seed_user, seed_periods):
        """$800 bought Jan 10, Jan 23's statement missed Feb 15: 13 days of $817.99 to Mar 5.

        Feb 20's close charged 28 days of the $800.00, 17.989475.  Feb 21 to Mar 5:
        817.99 x 0.010378149 = 8.489222.
        """
        card = self._card(seed_user)
        _spent(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 10))

        assert _charge(card, _MAR_5) == Decimal("8.49")

    @pytest.mark.parametrize("paid", [None, "1300.00"])
    def test_what_is_paid_after_the_close_never_moves_its_charge(
        self, seed_user, seed_periods, paid,
    ):
        """finding#6671: $800 bought Jan 10 and missed, $500 on Feb 21: $13.68 either way.

        At Mar 5's close Feb 20's $817.99 is unpaid, so the new $500.00 accrues
        too: 13 days of $1,317.99, x 0.010378149 = 13.678297.  $1,300.00 paid on
        Mar 10, by its Mar 15 due date, would make it $8.49, the $817.99 alone.
        """
        card = self._card(seed_user)
        _spent(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 10))
        _spent(seed_user, card, seed_periods[3], "500.00", date(2026, 2, 21))
        if paid is not None:
            mar_10 = date(2026, 3, 10)
            _paid(seed_user, card, seed_periods[4], (paid, mar_10, mar_10))

        assert _charge(card, _MAR_5) == Decimal("13.68")

    def test_paid_by_the_close_new_purchases_accrue_nothing(
        self, seed_user, seed_periods,
    ):
        """The same, $817.99 paid Feb 25: the statement is paid, so only what was owed accrues.

        Feb 21 to 24, 4 days of $817.99: x 0.003181872 = 2.602739, then 9 days on that
        interest alone: x 0.007173453 = 0.018671.  Together 2.621410; the $500.00
        accruing 13 days would add 5.19.
        """
        card = self._card(seed_user)
        _spent(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 10))
        _spent(seed_user, card, seed_periods[3], "500.00", date(2026, 2, 21))
        feb_25 = date(2026, 2, 25)
        _paid(seed_user, card, seed_periods[3], ("817.99", feb_25, feb_25))

        assert _charge(card, _MAR_5) == Decimal("2.62")


class TestADueDateThatIsTheClosingDay:
    """Due the 31st, 28 days: Jan 3's statement falls due Jan 31, the next close."""

    def test_missed_it_is_charged_from_the_next_cycle(self, seed_user, seed_periods):
        """$800.00 unpaid: $0.00 at Jan 31, then Feb 1 to Mar 3, 31 days, 19.940753."""
        card = _bought(seed_user, seed_periods, _card(seed_user, due_day=31, days=28))

        assert _charge(card, date(2026, 1, 31)) == _ZERO
        assert _charge(card, date(2026, 3, 3)) == Decimal("19.94")

    def test_due_on_the_day_the_cycle_opened_on_it_was_already_missed(
        self, seed_user, seed_periods,
    ):
        """$500 paid Feb 20: 19 days of $800.00, then 12 of $300.00, to Mar 3.

        Jan 3's statement fell due Jan 31, the close this cycle opened on, so
        grace was already lost and the $500 accrued until it was paid.
        800 x 0.015204324 = 12.163459; 312.163459 x 0.009576020 = 2.989284.
        Together 15.152743; a first miss would charge $300.00 throughout, $7.48.
        """
        card = _bought(seed_user, seed_periods, _card(seed_user, due_day=31, days=28))
        _paid(seed_user, card, seed_periods[3], ("500.00", _FEB_20, _FEB_20))

        assert _charge(card, date(2026, 3, 3)) == Decimal("15.15")


class TestWhatIsRefused:
    """No cycle to charge for is an error, never $0.00."""

    def test_a_day_that_is_no_close(self, seed_user, seed_periods):
        """Feb 6 is no closing date of the card's."""
        card = _bought(seed_user, seed_periods)

        with pytest.raises(ValueError, match="no cycle to charge interest for"):
            _charge(card, date(2026, 2, 6))

    @pytest.mark.usefixtures("seed_periods")
    def test_an_account_that_is_not_a_card(self, seed_user):
        """Checking charges no interest: the door says so."""
        with pytest.raises(ValueError, match="is not a credit card"):
            _charge(seed_user["account"], _FEB_5)
