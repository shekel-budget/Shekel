"""Writing down what Shekel shows for the paychecks ahead: :mod:`app.services.forecast_keeping`.

step#7101's task#7883.  When one is due and for which accounts, what is written of each item,
and that it adds up to the balance the Budget screen shows for every saved paycheck ahead.

**The schedule**, ``seed_periods``: ten biweekly paychecks from 2026-01-02, so the paydays read
here are January 16 and 30, and the last paycheck ends 2026-05-21.  Every figure is invented.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import ItemlessMoneyEnum
from app.extensions import db
from app.models.kept_forecast import KeptForecast
from app.models.user import UserSettings
from app.services.balance_at import BalanceContext, grid_balance_view
from app.services.forecast_keeping import keep_forecasts_due
from app.services.unpaid_item import key_of
from app.utils.log_events import EVT_FORECAST_KEPT
from tests._card_charges import groceries_envelope, swipe_card, visa_at_29_owing_800
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import bought, paid
from tests._recurring_items import empty_savings, monthly_bill, monthly_transfer, row_answering
from tests._test_helpers import (
    LogCapture,
    create_hysa_account,
    freeze_today,
    set_default_grid_account,
)

_PAYDAY = date(2026, 1, 16)
_DAY_AFTER_IT = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_NEXT_PAYDAY = date(2026, 1, 30)
_DAY_AFTER_THAT = date(2026, 1, 31)
_FEB_10 = date(2026, 2, 10)
_LAST_SAVED_DAY = date(2026, 5, 21)


def _write_down(seed_user, day):
    """What is due on *day*, written down and committed; returns the forecasts."""
    db.session.commit()
    user_id = seed_user["user"].id
    kept = keep_forecasts_due(
        BalanceContext.build(user_id, as_of=day),
        db.session.query(UserSettings).filter_by(user_id=user_id).one(),
    )
    db.session.commit()
    return kept


def _accounts_written(seed_user, day):
    """The ids of the accounts a forecast is written for on *day*, in the order written."""
    return [forecast.account_id for forecast in _write_down(seed_user, day)]


def _kinds_moved(forecast):
    """``{kind: what it had moved}`` of the money no item holds in *forecast*."""
    return {
        ref_cache.itemless_money_kind_member(item.money_kind_id): item.moved
        for item in forecast.items if item.money_kind_id is not None
    }


def _items(forecast):
    """Each item of *forecast*, by its name: which it is, what it had moved, what is to come.

    Which it is, as ``(bill, repeating transfer, one transfer)``, and what is to come as
    ``{(place, row, day): amount}``.
    """
    return {
        item.name: (
            (item.transaction_template_id, item.transfer_template_id, item.transfer_id),
            item.moved,
            {
                (move.place_in_line, move.record_id, move.lands_on): move.amount
                for move in item.moves
            },
        )
        for item in forecast.items if item.name is not None
    }


@pytest.mark.usefixtures("seed_periods")
class TestWhenOneIsDue:
    """The day after a payday, or the first day after that; one a paycheck an account."""

    def test_the_day_after_a_payday_checking_and_its_card(self, seed_user):
        """Nothing on Jan 16 itself; on Jan 17 one each, checking first, reaching May 21."""
        checking = seed_user["account"].id
        card = a_visa(seed_user).id

        assert _accounts_written(seed_user, _PAYDAY) == EMPTY_LIST
        assert [
            (kept.account_id, kept.kept_on, kept.reaches_to)
            for kept in _write_down(seed_user, _DAY_AFTER_IT)
        ] == [(checking, _DAY_AFTER_IT, _LAST_SAVED_DAY), (card, _DAY_AFTER_IT, _LAST_SAVED_DAY)]

    def test_one_a_paycheck(self, seed_user):
        """Written Jan 17: none again that day, nor through Jan 30, and one on Jan 31."""
        checking = seed_user["account"].id

        assert _accounts_written(seed_user, _DAY_AFTER_IT) == [checking]
        for day in (_DAY_AFTER_IT, _JAN_18, date(2026, 1, 29), _NEXT_PAYDAY):
            assert _accounts_written(seed_user, day) == EMPTY_LIST, day
        assert _accounts_written(seed_user, _DAY_AFTER_THAT) == [checking]

    def test_one_missed_is_written_under_the_day_it_is_written(self, seed_user):
        """Not asked until Jan 29, thirteen days late: dated Jan 29, and the next on Jan 31."""
        jan_29 = date(2026, 1, 29)

        assert [kept.kept_on for kept in _write_down(seed_user, jan_29)] == [jan_29]
        assert [
            kept.kept_on for kept in _write_down(seed_user, _DAY_AFTER_THAT)
        ] == [_DAY_AFTER_THAT]

    def test_a_card_added_in_the_middle_of_a_paycheck_gets_its_own(self, seed_user):
        """Checking's was written Jan 17.  On Jan 20 the new card's is, and checking's is not."""
        _write_down(seed_user, _DAY_AFTER_IT)
        card = a_visa(seed_user).id

        assert _accounts_written(seed_user, _JAN_20) == [card]

    @pytest.mark.parametrize("day", [date(2025, 12, 31), date(2026, 5, 22)])
    def test_none_outside_the_saved_paychecks(self, seed_user, day):
        """Two days before the first payday, and the day after the last paycheck ends."""
        assert _accounts_written(seed_user, day) == EMPTY_LIST

    def test_none_while_the_budget_screen_opens_on_savings_that_earn_interest(
        self, seed_user, seed_periods,
    ):
        """$5,000.00 at 5%: a balance ahead that is more than its items is not one they can say.

        None for the card either, whose spending is compared together with that balance.
        """
        a_visa(seed_user)
        savings = create_hysa_account(
            seed_user, db.session, seed_periods[0], Decimal("5000.00"),
        )
        set_default_grid_account(db.session, seed_user["user"].id, savings.id)

        assert _accounts_written(seed_user, _DAY_AFTER_IT) == EMPTY_LIST


class TestWhatIsWritten:
    """Each item once: what it has moved, and each amount still to come with its day."""

    def test_checking_and_its_card(self, monkeypatch, seed_user, seed_periods):
        """Written Jan 17, the opening $1,000.00 apart.

        On checking: Streaming, $100.00 on the 10th of each month, January's paid; $200.00 to
        savings on the 20th of each month, none gone yet; $25.00 to savings once, on Feb 10; and
        $160.00 for groceries, of which $30.00 has left, $20.00 was bought today and has not,
        and $60.00 was put on the card, so 160 - 30 - 20 - 60 = $50.00 is still to spend.  The
        20.00 and the 50.00 both land tomorrow, so they are one amount of $70.00.

        On the card: the $60.00 of groceries, which counts from the day it was bought.
        """
        freeze_today(monkeypatch, _DAY_AFTER_IT)
        savings = empty_savings(seed_user)
        card = a_visa(seed_user)
        streaming = monthly_bill(seed_user, seed_user["account"], date(2026, 1, 10))
        paid(row_answering(streaming, date(2026, 1, 10)), on=date(2026, 1, 12))
        saving = monthly_transfer(seed_user, savings, date(2026, 1, 20))
        once = one_off_payment(seed_user, savings, seed_periods[2], "25.00", _FEB_10)
        groceries = groceries_envelope(seed_user, seed_periods[1], "160.00")
        bought(groceries, Decimal("30.00"), _PAYDAY, bank_day=_DAY_AFTER_IT)
        bought(groceries, Decimal("20.00"), _DAY_AFTER_IT)
        swipe_card(seed_user, groceries, card, "60.00", _DAY_AFTER_IT)

        checking_s, card_s = _write_down(seed_user, _DAY_AFTER_IT)

        its_groceries = (groceries.template_id, None, None)
        assert _items(checking_s) == {
            "Streaming": ((streaming.id, None, None), Decimal("-100.00"), {
                (2, None, _FEB_10): Decimal("-100.00"),
                (3, None, date(2026, 3, 10)): Decimal("-100.00"),
                (4, None, date(2026, 4, 10)): Decimal("-100.00"),
                (5, None, date(2026, 5, 10)): Decimal("-100.00"),
            }),
            "Extra to the card": ((None, saving.id, None), Decimal("0.00"), {
                (1, None, _JAN_20): Decimal("-200.00"),
                (2, None, date(2026, 2, 20)): Decimal("-200.00"),
                (3, None, date(2026, 3, 20)): Decimal("-200.00"),
                (4, None, date(2026, 4, 20)): Decimal("-200.00"),
                (5, None, date(2026, 5, 20)): Decimal("-200.00"),
            }),
            "Extra to the Visa": ((None, None, once.id), Decimal("0.00"), {
                (None, None, _FEB_10): Decimal("-25.00"),
            }),
            "Groceries": (its_groceries, Decimal("-30.00"), {
                (key_of(groceries).place, key_of(groceries).record_id, _JAN_18):
                    Decimal("-70.00"),
            }),
        }
        assert _items(card_s) == {
            "Groceries": (its_groceries, Decimal("-60.00"), EMPTY_DICT),
        }
        assert _kinds_moved(checking_s) == {ItemlessMoneyEnum.OPENING: Decimal("1000.00")}
        assert _kinds_moved(card_s)[ItemlessMoneyEnum.OPENING] == Decimal("0.00")

    def test_money_no_item_holds_names_no_occurrence(self, seed_user, seed_periods):
        """The interest the four closes ahead will charge a card owing $800.00 at 29%.

        Its figures are worked by hand in ``test_what_a_balance_is_made_of.py``.
        """
        visa_at_29_owing_800(seed_user, seed_periods)

        _checking_s, card_s = _write_down(seed_user, _DAY_AFTER_THAT)

        interest = ref_cache.itemless_money_kind_id(ItemlessMoneyEnum.CARD_INTEREST)
        [charged] = [item for item in card_s.items if item.money_kind_id == interest]
        assert (charged.name, charged.moved) == (None, Decimal("0.00"))
        assert [
            (move.place_in_line, move.record_id, move.lands_on, move.amount)
            for move in sorted(charged.moves, key=lambda move: move.lands_on)
        ] == [
            (None, None, date(2026, 2, 5), Decimal("-19.94")),
            (None, None, date(2026, 3, 5), Decimal("-18.44")),
            (None, None, date(2026, 4, 5), Decimal("-20.90")),
            (None, None, date(2026, 5, 5), Decimal("-20.72")),
        ]

    def test_it_adds_up_to_the_balance_the_budget_screen_shows(self, seed_user, seed_periods):
        """What every item had moved, and each amount planned by a paycheck's last day.

        For checking and the card, for each of the nine paychecks from the one Jan 17 is in.
        """
        accounts = (seed_user["account"], visa_at_29_owing_800(seed_user, seed_periods))
        monthly_bill(seed_user, seed_user["account"], date(2026, 1, 10))
        monthly_transfer(seed_user, empty_savings(seed_user), date(2026, 1, 20))
        kept = _write_down(seed_user, _DAY_AFTER_IT)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_DAY_AFTER_IT)
        ahead = [period for period in ctx.reported_periods() if period.end_date >= _DAY_AFTER_IT]

        assert len(ahead) == 9
        for account, forecast in zip(accounts, kept, strict=True):
            shown = grid_balance_view(account, ctx).columns
            for period in ahead:
                assert sum(
                    (item.moved for item in forecast.items), Decimal("0.00"),
                ) + sum(
                    (
                        move.amount for item in forecast.items for move in item.moves
                        if move.lands_on <= period.end_date
                    ),
                    Decimal("0.00"),
                ) == shown[period.period_id].balance, (account.name, period.end_date)


@pytest.mark.usefixtures("seed_periods")
class TestTheUnitOfWorkIsTheCallers:
    """It is written with whatever else its caller does, and logged."""

    def test_a_caller_that_takes_it_back_leaves_none(self, seed_user):
        """Flushed and rolled back: nothing is stored, and the next caller writes it."""
        user_id = seed_user["user"].id
        settings = db.session.query(UserSettings).filter_by(user_id=user_id).one()
        kept = keep_forecasts_due(BalanceContext.build(user_id, as_of=_DAY_AFTER_IT), settings)
        assert len(kept) == 1
        db.session.rollback()

        assert db.session.query(KeptForecast).count() == 0
        assert _accounts_written(seed_user, _DAY_AFTER_IT) == [seed_user["account"].id]

    def test_the_log_says_which_and_when(self, seed_user):
        """One line an account: whose, which, the day written and the last it reaches."""
        with LogCapture("app.services.forecast_keeping") as log:
            [kept] = _write_down(seed_user, _DAY_AFTER_IT)

        [line] = log.find_all(EVT_FORECAST_KEPT)
        assert (
            line.user_id, line.account_id, line.forecast_id, line.kept_on, line.reaches_to,
        ) == (
            seed_user["user"].id, seed_user["account"].id, kept.id, "2026-01-17", "2026-05-21",
        )
