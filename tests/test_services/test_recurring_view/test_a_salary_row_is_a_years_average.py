"""The salary row's monthly and per-paycheck figures are a year's average, and it says so.

step#3129, ruling#7125.  Amount stays the paycheck of the day (ruling#625).

``seed_periods`` saves ten paydays every 14 days from Friday 2026-01-02, the last on 2026-05-08.
January's third payday is 2026-01-30 and July's is 2026-07-31, past the saved schedule; a line
taken twice a month skips both.  Every figure is made up, and no tax is withheld.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.services import pay_era_write, recurring_view
from tests._test_helpers import (
    NO_TAX_LAW,
    counting_calls,
    era_of,
    make_flat_paycheck_line,
    make_line_cadence_rule,
    make_salary_profile,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_services.test_income_service._helpers import _make_salary_template

from ._helpers import _create_expense, _create_income, _ctx

#: The words the page puts under an averaged figure.
_WORDS = "average over a year"

#: The one producer of a year's paydays: counted, it says a year was priced.
_YEAR = ("app.services.pay_calendar._rhythm", "rhythm_held_at")


@pytest.fixture(autouse=True)
def _no_tax(tax_law):
    """Every paycheck is its pay and its lines, so each figure is worked by hand."""
    tax_law(NO_TAX_LAW)


def _salary(seed_user, *, line="120.00", per_year=24):
    """A $2,000.00 job with a *line* before tax, taken *per_year* times (``None``: every paycheck).

    Returns:
        The income definition its paychecks are generated from.
    """
    profile = make_salary_profile(seed_user, db.session, pay=Decimal("2000.00"))
    deduction = make_flat_paycheck_line(
        profile, "Before tax", line, PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
    )
    if per_year is not None:
        make_line_cadence_rule(db.session, deduction, per_year)
    template = _make_salary_template(seed_user, profile)
    db.session.commit()
    return template


def _view_on(seed_user, day, income, expenses=()):
    """The Recurring page's model on *day*."""
    return recurring_view.build_view(
        list(income), list(expenses), [], _ctx(seed_user, as_of=day),
    )


@pytest.mark.usefixtures("seed_periods")
class TestTheRowHoldsAcrossAThirdPaycheck:
    """$2,000.00 every two weeks with $120.00 before tax twice a month: $49,120.00 a year."""

    @pytest.mark.parametrize(("day", "paycheck"), [
        (date(2026, 1, 16), "1880.00"),
        (date(2026, 1, 30), "2000.00"),
        (date(2026, 2, 13), "1880.00"),
        (date(2026, 7, 17), "1880.00"),
        (date(2026, 7, 31), "2000.00"),
        (date(2026, 8, 14), "1880.00"),
    ])
    def test_only_the_amount_moves(self, seed_user, day, paycheck):
        """49,120.00 / 12 = $4,093.33 a month and / 26 = $1,889.23 a paycheck, every day.

        The page's totals with them: a $300.00 bill every paycheck is $650.00
        a month, so $3,443.33 is left and expenses are 15.9% of income.  Read
        from the paycheck of the day, the row was 1,880.00 x 26 / 12 =
        $4,073.33 a month, and $4,333.33 on the third paycheck.
        """
        salary = _salary(seed_user)
        bill = _create_expense(seed_user, EVERY_PERIOD, "300.00")
        db.session.commit()

        view = _view_on(seed_user, day, [salary], [bill])

        [row] = view.income.rows
        assert row.amount == Decimal(paycheck)
        assert (row.equivalent.monthly, row.equivalent.per_paycheck) == (
            Decimal("4093.33"), Decimal("1889.23"),
        )
        assert row.is_a_years_average is True
        assert view.income.subtotal == row.equivalent
        assert view.band.net.monthly == Decimal("3443.33")
        assert view.band.expenses_pct_of_income == Decimal("15.9")

    def test_before_the_first_payday_it_is_the_first_paychecks_year(self, seed_user):
        """On 2025-12-20: Amount $1,880.00 (ruling R-SAL79) and $4,093.33 a month."""
        [row] = _view_on(seed_user, date(2025, 12, 20), [_salary(seed_user)]).income.rows

        assert (row.amount, row.equivalent.monthly) == (Decimal("1880.00"), Decimal("4093.33"))


@pytest.mark.usefixtures("seed_periods")
class TestAChangeOfRhythmStillMovesIt:
    """$50.00 before tax every paycheck, paid weekly from Friday 2026-09-11.

    A biweekly year is 26 x 1,950.00 = $50,700.00; the same $52,000.00 of pay
    weekly is 52 x (1,000.00 - 50.00) = $49,400.00.
    """

    @pytest.mark.parametrize(("day", "amount", "monthly", "per_paycheck"), [
        (date(2026, 8, 28), "1950.00", "4225.00", "975.00"),
        (date(2026, 9, 10), "1950.00", "4225.00", "975.00"),
        (date(2026, 9, 11), "950.00", "4116.67", "950.00"),
        (date(2026, 9, 18), "950.00", "4116.67", "950.00"),
    ])
    def test_on_the_day_it_starts(
        self, seed_user, day, amount, monthly, per_paycheck,
    ):
        """50,700.00 / 12 = $4,225.00 until then, 49,400.00 / 12 = $4,116.67 from then.

        The per-paycheck unit is the page's one, a paycheck at the latest
        rhythm (ruling R-SAL73): 4,225.00 x 12 / 52 = $975.00, then $950.00.
        """
        salary = _salary(seed_user, line="50.00", per_year=None)
        pay_era_write.mint_era(seed_user["user"].id, era_of(date(2026, 9, 11), 7))
        db.session.commit()

        [row] = _view_on(seed_user, day, [salary]).income.rows

        assert (row.amount, row.equivalent.monthly, row.equivalent.per_paycheck) == (
            Decimal(amount), Decimal(monthly), Decimal(per_paycheck),
        )


@pytest.mark.usefixtures("seed_periods")
class TestWhichRowsAreAverages:
    """Only a job's own definition, and only while it has a figure."""

    def test_other_income_is_its_price_converted(self, seed_user):
        """$100.00 of other income every paycheck: 100.00 x 26 / 12 = $216.67, no average."""
        salary = _salary(seed_user)
        other = _create_income(seed_user, EVERY_PERIOD, "100.00", name="Other")
        db.session.commit()

        rows = _view_on(seed_user, date(2026, 1, 30), [salary, other]).income.rows

        assert [
            (row.template.name, row.equivalent.monthly, row.is_a_years_average) for row in rows
        ] == [
            (salary.name, Decimal("4093.33"), True), ("Other", Decimal("216.67"), False),
        ]

    def test_a_salary_that_does_not_repeat_has_no_figure_to_call_an_average(self, seed_user):
        """Its rule taken away, the row keeps its Amount and shows neither figure nor words."""
        salary = _salary(seed_user)
        db.session.delete(salary.recurrence_rule)
        db.session.commit()
        db.session.refresh(salary)

        [row] = _view_on(seed_user, date(2026, 1, 30), [salary]).income.rows

        assert (row.amount, row.equivalent.monthly, row.is_a_years_average) == (
            Decimal("2000.00"), None, False,
        )

    def test_a_reader_of_the_amount_alone_prices_one_paycheck(self, seed_user):
        """The Archived drawer shows today's $2,000.00 and prices no year; the page prices one."""
        salary = _salary(seed_user)

        with counting_calls(_YEAR) as counts:
            archived = recurring_view.build_archived_rows(
                [salary], _ctx(seed_user, as_of=date(2026, 1, 30)),
            )
            assert [row.amount for row in archived] == [Decimal("2000.00")]
            assert counts["rhythm_held_at"] == 0

            _view_on(seed_user, date(2026, 1, 30), [salary])
            assert counts["rhythm_held_at"] == 1


@pytest.mark.usefixtures("seed_periods_today")
class TestThePageSaysSo:
    """The words under the salary row's figure, in both units, and under no other row's."""

    def test_the_words_are_on_the_salary_row_alone(self, auth_client, seed_user):
        """$4,093.33 a month, then $1,889.23 a paycheck, each with its words once.

        Two rows beside it have none: $100.00 of other income and a $300.00
        bill, each its price converted.
        """
        _salary(seed_user)
        _create_income(seed_user, EVERY_PERIOD, "100.00", name="Other")
        _create_expense(seed_user, EVERY_PERIOD, "300.00", name="Bill")
        db.session.commit()

        monthly = auth_client.get("/templates").get_data(as_text=True)
        per_paycheck = auth_client.post(
            "/templates/unit-preference", data={"unit": "per_paycheck"},
            headers={"HX-Request": "true"},
        ).get_data(as_text=True)

        for page, figure in ((monthly, "$4,093.33"), (per_paycheck, "$1,889.23")):
            assert page.count(_WORDS) == 1
            [row] = [part for part in page.split("<tr") if _WORDS in part]
            assert figure in row
            assert "Paycheck" in row
