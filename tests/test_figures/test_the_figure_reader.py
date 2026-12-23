"""The figure reader (``tests/figures/``) reads every figure of a seeded owner, by name.

Every family runs on seeded data, here or in ``test_the_money_families.py``, so a step that
breaks one fails the suite before a run on a production copy would (step#6228).  Each expected
amount is worked by hand from :class:`tests.test_figures._world.World`.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.pay_schedule import PaySchedule
from app.utils.dates import days_in_range
from tests._test_helpers import rebuild_calendar
from tests.figures import balances, grid_cells
from tests.figures.families import FAMILIES, read_figures
from tests.figures.names import NothingMeasured
from tests.figures.page import parsed
from tests.test_figures._world import LOAN_OPENED, family

#: The families this file works by hand; ``test_the_money_families.py`` has the others.
_DAILY = {word: FAMILIES[word] for word in ("balance", "paycheck", "cell")}

#: The totals of one paycheck's column on the grid.
_TOTALS = {
    "balance", "income", "expense", "net", "period_timing", "book_vs_bank", "contribution",
    "accrual",
}


@pytest.fixture(name="figures")
def _figures(app, world):  # pylint: disable=unused-argument
    """The small owner's daily balances, paycheck totals and grid cells.

    Pylint: ``unused-argument`` -- ``world`` is asked for so its rows are there to read.
    """
    return read_figures(app, _DAILY)


class TestDailyBalances:
    """``balance/<account>/<day>``."""

    def test_every_account_is_read_on_every_day(self, figures, world):
        """Four accounts, archived and loan too, on every day of one range.

        It opens the day before the loan's origination, the earliest day any account opened,
        and closes 366 days past the last saved paycheck's last day.
        """
        days = days_in_range(
            LOAN_OPENED - timedelta(days=1), world.last_day + timedelta(days=366),
        )
        assert set(family(figures, "balance")) == {
            f"{account}/{day}"
            for account in (world.checking, world.savings, world.archived, world.loan)
            for day in days
        }

    def test_checking_moves_on_the_day_each_thing_moves(self, figures, world):
        """1,000.00; less 40.00 paid; less 250.00 planned; less 100.00 transferred."""
        paid_on = world.paydays[1] + timedelta(days=2)
        rent_on = world.paydays[5]
        day = timedelta(days=1)
        balance = family(figures, "balance")
        assert [
            balance[f"{world.checking}/{on}"] for on in (
                LOAN_OPENED, paid_on - day, paid_on, rent_on - day, rent_on,
                world.moves_on - day, world.moves_on, world.last_day + 366 * day,
            )
        ] == [
            "1000.00", "1000.00", "960.00", "960.00", "710.00", "710.00", "610.00", "610.00",
        ]

    def test_the_transfers_other_side_arrives_that_day(self, figures, world):
        """Savings holds 500.00, and 600.00 from the day the 100.00 moves."""
        balance = family(figures, "balance")
        before = world.moves_on - timedelta(days=1)
        assert balance[f"{world.savings}/{before}"] == "500.00"
        assert balance[f"{world.savings}/{world.moves_on}"] == "600.00"

    def test_a_loan_is_read_from_before_it_opened(self, figures, world):
        """Nothing is owed the day before; the 12,000.00 is, as a negative, on the day."""
        balance = family(figures, "balance")
        assert balance[f"{world.loan}/{LOAN_OPENED - timedelta(days=1)}"] == "0.00"
        assert balance[f"{world.loan}/{LOAN_OPENED}"] == "-12000.00"


class TestPaycheckTotals:
    """``paycheck/<account>/<payday>/<total>``."""

    def test_every_total_of_every_paycheck_is_read(self, figures, world):
        """Ten paychecks of the two accounts the grid shows: no archived account, no loan."""
        assert set(family(figures, "paycheck")) == {
            f"{account}/{payday}/{total}"
            for account in (world.checking, world.savings)
            for payday in world.paydays for total in _TOTALS
        }

    @pytest.mark.parametrize("index, expense, balance", [
        (0, "0.00", "1000.00"),
        (1, "40.00", "960.00"),
        (5, "250.00", "710.00"),
        (6, "100.00", "610.00"),
        (9, "0.00", "610.00"),
    ])
    def test_the_columns_of_checking(self, figures, world, index, expense, balance):
        """Each paycheck's expense is what leaves in it; nothing else explains its change."""
        paycheck = family(figures, "paycheck")
        column = {
            total: paycheck[f"{world.checking}/{world.paydays[index]}/{total}"]
            for total in _TOTALS
        }
        assert column == {
            "balance": balance, "income": "0.00", "expense": expense,
            "net": expense if expense == "0.00" else f"-{expense}",
            "period_timing": "0.00", "book_vs_bank": "0.00", "contribution": "0.00",
            "accrual": "0.00",
        }


class TestGridCells:
    """``cell/<account>/<payday>/<plan>/<part>``."""

    def test_every_plan_the_grid_draws_is_read_where_it_is_drawn(self, figures, world):
        """Two rows and the transfer from checking's side; on savings' grid, its other side."""
        checking, savings = world.checking, world.savings
        assert set(family(figures, "cell")) == {
            f"{plan}/{part}" for part in ("says", "shows", "filed") for plan in (
                f"{checking}/{world.paydays[1]}/row-{world.groceries}",
                f"{checking}/{world.paydays[5]}/row-{world.rent}",
                f"{checking}/{world.paydays[6]}/transfer-{world.transfer}-on-{checking}",
                f"{savings}/{world.paydays[6]}/transfer-{world.transfer}-on-{savings}",
            )
        }

    def test_what_a_cell_says(self, figures, world):
        """The name, the amount to the cent and the status."""
        cell = family(figures, "cell")
        checking, savings = world.checking, world.savings
        assert cell[f"{checking}/{world.paydays[1]}/row-{world.groceries}/says"] == (
            "Weekly shop: $40.00 -- Paid"
        )
        assert cell[f"{checking}/{world.paydays[5]}/row-{world.rent}/says"] == (
            "December rent: $250.00 -- Projected"
        )
        side = f"{world.paydays[6]}/transfer-{world.transfer}-on"
        assert cell[f"{checking}/{side}-{checking}/says"] == (
            "Transfer to Savings: $100.00 -- Projected"
        )
        assert cell[f"{savings}/{side}-{savings}/says"] == (
            "Transfer from Checking: $100.00 -- Projected"
        )

    def test_what_a_cell_shows_and_where_it_is_filed(self, figures, world):
        """The words in it, its due date among them, and its row's category and name."""
        cell = family(figures, "cell")
        rent = f"{world.checking}/{world.paydays[5]}/row-{world.rent}"
        assert cell[f"{rent}/filed"] == "Home: Rent / December rent"
        assert cell[f"{rent}/shows"].startswith("$250 ")
        moved = f"{world.paydays[6]}/transfer-{world.transfer}-on-{world.checking}"
        due = f"{world.moves_on.month}/{world.moves_on.day}"
        assert cell[f"{world.checking}/{moved}/shows"].endswith(f"Due: {due}")


class TestWhoIsRead:
    """``owner/<user>/scenario``: a user without a scenario is recorded, never caught."""

    @pytest.mark.usefixtures("world")
    def test_a_companion_is_recorded_and_not_read(self, app, seed_user, seed_companion):
        """The companion holds none, so says so; the owner's figures are read as before."""
        figures = read_figures(app, {"balance": balances.read})
        assert family(figures, "owner") == {
            f"{seed_user['user'].id}/scenario": "held",
            f"{seed_companion['user'].id}/scenario": "none",
        }

    @pytest.mark.usefixtures("bare_user")
    def test_a_database_where_nobody_holds_one_measures_nothing(self, app):
        """No owner, no figure: the run ends."""
        with pytest.raises(NothingMeasured, match="no user holds a scenario"):
            read_figures(app, FAMILIES)

    def test_a_rolling_schedule_is_filled_before_any_family_reads(self, app, db, world):
        """The app adds missing paychecks when the grid opens, so the balances span them too.

        Today is in the fifth of ten paychecks, so six are current or to come.  A target of
        eight adds two, whose last day is 28 days past the tenth's.
        """
        schedule = db.session.query(PaySchedule).filter_by(user_id=world.user_id).one()
        schedule.rolling_enabled, schedule.rolling_target_periods = True, 8
        db.session.commit()

        figures = read_figures(app, _DAILY)

        paydays = {name.split("/")[1] for name in family(figures, "paycheck")}
        assert len(paydays) == 12
        last = max(name.split("/")[1] for name in family(figures, "balance"))
        assert last == (world.last_day + timedelta(days=28 + 366)).isoformat()


class TestARunThatCannotReadEnds:
    """A figure that cannot be read is raised, never written down as a value."""

    @pytest.mark.usefixtures("world")
    def test_what_a_producer_raises_is_raised(self, app, monkeypatch):
        """The balance seam failing on one day ends the whole read."""
        def _refuses(_account, _ctx, day):
            """Answer every day but one."""
            if day == date(2024, 2, 29):
                raise ZeroDivisionError("a producer that fails")
            return Decimal("1.00")

        monkeypatch.setattr(balances.balance_at, "balance_at", _refuses)
        with pytest.raises(ZeroDivisionError, match="a producer that fails"):
            read_figures(app, FAMILIES)

    @pytest.mark.usefixtures("world")
    def test_a_family_that_finds_nothing_ends_it(self, app):
        """An empty family would agree with any other empty family."""
        with pytest.raises(NothingMeasured, match="the family quiet found no figure"):
            read_figures(app, {"balance": balances.read, "quiet": lambda owner: ()})

    @pytest.mark.usefixtures("world")
    def test_two_figures_of_one_name_end_it(self, app):
        """The second would replace the first, unseen."""
        def _twice(owner):
            """Two amounts under one name."""
            yield (owner.user_id,), Decimal("1.00")
            yield (owner.user_id,), Decimal("2.00")

        with pytest.raises(NothingMeasured, match="two figures are named twice/"):
            read_figures(app, {"twice": _twice})

    @pytest.mark.usefixtures("db")
    def test_an_owner_whose_paychecks_ended_has_no_grid_to_read(self, app, seed_user):
        """The grid draws no table for them, so its cells are not taken for none."""
        rebuild_calendar(seed_user["user"].id, date(2024, 1, 19), 3, 14)
        with pytest.raises(NothingMeasured, match="no saved paycheck of user"):
            read_figures(app, {"cell": grid_cells.read})

    @pytest.mark.usefixtures("world")
    def test_a_grid_that_draws_fewer_paychecks_ends_it(self, app, monkeypatch):
        """A page a column short would file every cell after it under the wrong payday."""
        monkeypatch.setattr(
            grid_cells, "parsed",
            lambda html: parsed(html.replace("period-header", "no-header", 1)),
        )
        with pytest.raises(NothingMeasured, match="drew 9 paychecks, not the 10 saved"):
            read_figures(app, {"cell": grid_cells.read})
