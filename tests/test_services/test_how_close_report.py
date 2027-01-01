"""Which finished paychecks the How close tab answers for, and what stands around the one shown.

:mod:`app.services.how_close_report`, step#7101.  What one paycheck came to and why is
``test_forecast_comparison.py``'s.

**The schedule**, ``seed_periods``: ten biweekly paychecks from 2026-01-02, ending January 15 and
29, February 12 and 26, March 12 and 26, April 9 and 23, May 7 and 21.  Forecasts are written
January 17, in the second, and February 14, in the fourth.  Read on March 20, five have ended, and
the first was over before anything was written.  Checking holds $1,000.00 throughout.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.services import how_close_report as report_module
from app.services.balance_at import BalanceContext
from app.services.how_close_report import (
    how_close_report,
    paychecks_that_open_it,
    still_to_come,
)
from tests._empty import EMPTY_LIST
from tests._kept_forecasts import settings_of, write_down
from tests._recurring_items import empty_savings
from tests._test_helpers import add_txn

_JAN_17 = date(2026, 1, 17)
_FEB_14 = date(2026, 2, 14)
_MAR_20 = date(2026, 3, 20)

#: The last day of each paycheck with an answer on March 20.
_ANSWERED = [date(2026, 1, 29), date(2026, 2, 12), date(2026, 2, 26), date(2026, 3, 12)]


def _pass(seed_user, as_of=_MAR_20):
    """A read of the owner's records on *as_of*."""
    db.session.commit()
    return BalanceContext.build(seed_user["user"].id, as_of=as_of)


def _report(seed_user, period_id=None, forecasts_back=None, as_of=_MAR_20):
    """What the tab shows on *as_of*."""
    return how_close_report(
        _pass(seed_user, as_of), settings_of(seed_user), period_id, forecasts_back,
    )


def _ends(report):
    """The last day of each paycheck set side by side in *report*."""
    return [one.paycheck.end_date for one in report.beside]


@pytest.fixture(name="two_forecasts")
def _two_forecasts(request, seed_user):
    """January 17's forecast, and February 14's."""
    request.getfixturevalue("seed_periods")
    write_down(seed_user, _JAN_17)
    write_down(seed_user, _FEB_14)


@pytest.mark.usefixtures("two_forecasts")
class TestWhatStandsAroundThePaycheck:
    """The one shown, those beside it, and where the arrows go."""

    def test_it_opens_on_the_last_one_that_ended(self, seed_user):
        """March 12's, beside every other with an answer, with an arrow back and none on."""
        report = _report(seed_user)

        assert _ends(report) == _ANSWERED
        assert report.chosen.paycheck.end_date == date(2026, 3, 12)
        assert report.before.end_date == date(2026, 2, 26)
        assert report.after is None

    def test_the_first_with_an_answer_has_no_arrow_back(self, seed_user, seed_periods):
        """January 15's was over two days before the first forecast was written."""
        report = _report(seed_user, seed_periods[1].id)

        assert report.chosen.paycheck.end_date == date(2026, 1, 29)
        assert report.before is None
        assert report.after.end_date == date(2026, 2, 12)

    def test_a_paycheck_with_no_answer_has_no_report(self, seed_user, seed_periods):
        """One that ended before the first forecast, one under way, and one of nobody's."""
        for period_id in (seed_periods[0].id, seed_periods[5].id, 0):
            assert _report(seed_user, period_id) is None

    def test_a_paycheck_is_finished_the_day_after_its_last(self, seed_user):
        """On March 12 the paycheck through March 12 is not over, and on the 13th it is."""
        assert _ends(_report(seed_user, as_of=date(2026, 3, 12))) == _ANSWERED[:-1]
        assert _ends(_report(seed_user, as_of=date(2026, 3, 13))) == _ANSWERED

    def test_no_more_stand_side_by_side_than_the_tab_draws(
        self, monkeypatch, seed_user, seed_periods,
    ):
        """Four have an answer, and room is made for three: the last, or from an older one on."""
        monkeypatch.setattr(report_module, "PAYCHECKS_BESIDE", 3)

        for period, ends, place in (
            (seed_periods[4], _ANSWERED[1:], 2),
            (seed_periods[2], _ANSWERED[1:], 0),
            (seed_periods[1], _ANSWERED[:3], 0),
        ):
            report = _report(seed_user, period.id)
            assert (_ends(report), report.place) == (ends, place)

    @pytest.mark.parametrize(("forecasts_back", "kept_on"), [
        # None was written three months before any of them, so each is by the oldest it has.
        (None, [_JAN_17] * 4),
        (0, [_JAN_17, _JAN_17, _FEB_14, _FEB_14]),
        (1, [_JAN_17] * 4),
    ])
    def test_each_is_compared_with_the_forecast_asked_for(
        self, seed_user, forecasts_back, kept_on,
    ):
        """The newest of each is its own: February 14 came after two of the four had ended."""
        report = _report(seed_user, forecasts_back=forecasts_back)

        assert [one.close.compared.kept_on for one in report.beside] == kept_on

    def test_each_is_judged_by_the_owners_settings(self, seed_user, seed_periods):
        """$35.00 nobody planned left checking February 20: close, until he says $20.00."""
        add_txn(
            db.session, seed_user, seed_periods[3], "Shoes", "35.00",
            status_enum=StatusEnum.DONE, due_date=date(2026, 2, 20), settled_on=date(2026, 2, 20),
        )
        assert [one.judged.is_close for one in _report(seed_user).beside] == [True] * 4

        settings_of(seed_user).close_within_amount = Decimal("20.00")

        assert [one.judged.is_close for one in _report(seed_user).beside] == [
            True, True, False, False,
        ]


@pytest.mark.usefixtures("two_forecasts")
class TestWhichEndBalancesOpenIt:
    """Budget's links and the tab's arrows name the same paychecks."""

    def test_each_paycheck_the_tab_answers_for(self, seed_user, seed_periods):
        """The four that ended after January 17, on the account Budget opens on."""
        opened_by = paychecks_that_open_it(
            _pass(seed_user), settings_of(seed_user), seed_user["account"],
        )

        assert opened_by == {period.id for period in seed_periods[1:5]}

    def test_none_on_another_account(self, seed_user):
        """Savings' balance is not what the tab is about."""
        savings = empty_savings(seed_user)

        opened_by = paychecks_that_open_it(_pass(seed_user), settings_of(seed_user), savings)

        assert opened_by == frozenset()

    def test_none_with_no_account(self, seed_user):
        """An owner whose last account is gone sees no balance to press."""
        opened_by = paychecks_that_open_it(_pass(seed_user), settings_of(seed_user), None)

        assert opened_by == frozenset()


@pytest.mark.usefixtures("seed_periods")
class TestBeforeThereIsAnAnswer:
    """From the release to the end of the paycheck it lands in, and before the first night."""

    def test_nothing_is_written_down_yet(self, seed_user):
        """No report, and no day to say but the present paycheck's last."""
        assert _report(seed_user) is None

        to_come = still_to_come(_pass(seed_user), settings_of(seed_user))

        assert to_come == (None, date(2026, 3, 26))

    def test_the_first_forecast_is_of_a_paycheck_not_over(self, seed_user):
        """Written March 14, and the paycheck it was written in ends the 26th."""
        write_down(seed_user, date(2026, 3, 14))
        assert _report(seed_user) is None

        to_come = still_to_come(_pass(seed_user), settings_of(seed_user))

        assert to_come == (date(2026, 3, 14), date(2026, 3, 26))

    def test_past_the_last_paycheck_he_has_there_is_no_day_to_say(self, seed_user):
        """The schedule ends May 21."""
        ctx = _pass(seed_user, date(2026, 5, 22))
        assert [one for one in ctx.reported_periods() if one.end_date > ctx.as_of] == EMPTY_LIST

        assert still_to_come(ctx, settings_of(seed_user)) == (None, None)
