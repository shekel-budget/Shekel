"""The figure reader's families of money: ledger lines, reports, loans, plans, bank, spending.

Each runs on seeded data here, as ``test_the_figure_reader.py`` says, and each expected amount is
worked by hand from :class:`tests.test_figures._world.World` or
:class:`tests.test_figures._records.Records`.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import balance_at
from app.utils.dates import days_in_range, display_today
from tests._events import paid_in_part
from tests._test_helpers import create_settled_cash_transaction, freeze_today
from tests.figures.families import FAMILIES, read_figures
from tests.figures.names import NothingMeasured
from tests.test_figures._world import family

_DAY = timedelta(days=1)


@pytest.fixture(name="read")
def _read(app):
    """Read one family of the owner's figures, by the rest of their names."""
    return lambda word: family(read_figures(app, {word: FAMILIES[word]}), word)


def _under(figures, *parts):
    """The figures whose names begin with *parts*, by the rest."""
    start = "/".join(str(part) for part in parts) + "/"
    return {
        name.removeprefix(start): value
        for name, value in figures.items() if name.startswith(start)
    }


def _paycheck_called(payday):
    """What a report calls the fourteen days from *payday*: ``Feb 21 - Mar 06, 2026``, or
    ``Dec 26, 2026 - Jan 08, 2027`` where they are in two years."""
    last = payday + 13 * _DAY
    opens = f"{payday:%b %d}" if payday.year == last.year else f"{payday:%b %d, %Y}"
    return f"{opens} - {last:%b %d, %Y}"


class TestRecordedMoney:
    """``cash/<account>/<grain>/<day>``."""

    def test_the_accounts_and_days_that_are_read(self, read, world, earner):
        """The three the grid can show, no archived account and no loan: every day ``balance`` is
        read on, the last of each of the ten paychecks, and that of each month and paycheck."""
        days = days_in_range(world.loan_opened - _DAY, world.last_day + 366 * _DAY)
        ends = [payday + 13 * _DAY for payday in world.paydays]
        assert set(read("cash")) == {
            f"{account}/{grain}"
            for account in (world.checking, world.savings, earner.account)
            for grain in (
                *(f"each-day/{day}" for day in days),
                *(f"paycheck-end/{day}" for day in ends),
                *(f"one-day/{day}" for day in days if day in ends or (day + _DAY).day == 1),
            )
        }

    def test_an_account_that_earns_is_read_without_what_it_earns(self, read, world, earner):
        """600.00; less the 40.00 paid out; and the 25.00 planned in: 560.00, then 585.00.

        At each grain, on each day it has from the one the 600.00 was typed.  With its interest it
        holds more by the last day.
        """
        held = _under(read("cash"), earner.account)
        typed_on, last = world.paydays[2], world.last_day + 366 * _DAY
        for name, amount in held.items():
            day = date.fromisoformat(name.partition("/")[2])
            if day >= typed_on:
                assert (name, amount) == (name, (
                    "600.00" if day < earner.paid_on
                    else "560.00" if day < earner.moves_on else "585.00"))
        assert Decimal(read("balance")[f"{earner.account}/{last}"]) > Decimal("585.00")

    @pytest.mark.parametrize(("function", "grain"), [
        ("cash_daily_balance_series", "each-day"), ("cash_balance_map", "paycheck-end"),
        ("cash_balance_at", "one-day"),
    ])
    def test_each_grain_is_its_own_function_s_answer(
        self, read, monkeypatch, world, function, grain,
    ):
        """One of the three says checking holds a cent more, and that grain alone moves."""
        before, answer = read("cash"), getattr(balance_at, function)

        def a_cent_more(account, *asked):
            """Its own answer, a cent more on checking."""
            held, more = answer(account, *asked), Decimal("0.01") * (account.id == world.checking)
            if isinstance(held, Decimal):
                return held + more
            return {key: amount + more for key, amount in held.items()}
        monkeypatch.setattr(balance_at, function, a_cent_more)
        after = read("cash")

        assert before.keys() == after.keys()
        assert {name for name in after if after[name] != before[name]} == {
            name for name in after if name.startswith(f"{world.checking}/{grain}/")}


class TestLedgerLines:
    """``line/<chart account>/<day>/<payday>``."""

    def test_a_purchase_books_both_its_sides(self, read, world, seed_user):
        """40.00 out of checking and into its category, on its day, in its paycheck."""
        lines = read("line")
        booked = f"{world.paydays[1] + 2 * _DAY}/{world.paydays[1]}"
        category = seed_user["categories"]["Groceries"].id
        assert lines[f"linked-Asset-{world.checking}/{booked}"] == "-40.00"
        assert lines[f"category-Expense-{category}/{booked}"] == "40.00"

    def test_an_opening_is_in_no_paycheck(self, read, world):
        """The loan's 12,000.00, owed from its first day, against what it opened with."""
        lines = read("line")
        opened = f"{world.loan}/{world.loan_opened}/no-paycheck"
        assert lines[f"linked-Liability-{opened}"] == "-12000.00"
        assert lines[f"equity_opening-Equity-{opened}"] == "12000.00"

    def test_lines_in_one_place_are_each_counted(self, read, world, seed_user, periods):
        """Two alike beside the 40.00, on its account, day and paycheck: all three are read."""
        for _ in range(2):
            create_settled_cash_transaction(
                seed_user, periods[1], Decimal("12.50"), name="Coffee",
                category=seed_user["categories"]["Groceries"],
                settled_on=world.paydays[1] + 2 * _DAY,
            )
        db.session.commit()
        booked = f"{world.paydays[1] + 2 * _DAY}/{world.paydays[1]}"
        assert read("line")[f"linked-Asset-{world.checking}/{booked}"] == (
            "-40.00, -12.50, -12.50"
        )


class TestIncomeStatements:
    """``income/<window>/<section>/<chart account>``."""

    def test_the_40_00_is_in_its_paycheck_its_month_and_its_year(self, read, world, seed_user):
        """Nothing else is earned or spent, so each window that holds it reads the same but for
        what it is called."""
        income = read("income")
        spent_on = world.paydays[1] + 2 * _DAY
        category = seed_user["categories"]["Groceries"].id
        for window, called in {
            f"paycheck-{world.paydays[1]}": _paycheck_called(world.paydays[1]),
            f"month-{spent_on:%Y-%m}": f"{spent_on:%B %Y}",
            f"year-{spent_on:%Y}": f"{spent_on:%Y}",
        }.items():
            assert _under(income, window) == {
                "called": called,
                "income/total": "0.00",
                f"expense/category-Expense-{category}": "40.00", "expense/total": "40.00",
                f"expense/category-Expense-{category}/called": "Family: Groceries",
                "unrealized/total": "0.00",
                "net_income": "-40.00", "comprehensive_income": "-40.00",
            }

    def test_every_paycheck_month_and_year_is_read(self, read, world):
        """All ten paychecks, and each month and year from the day before the loan opened to
        366 days past the last paycheck."""
        days = days_in_range(world.loan_opened - _DAY, world.last_day + 366 * _DAY)
        assert {name.partition("/")[0] for name in read("income")} == {
            *(f"paycheck-{payday}" for payday in world.paydays),
            *(f"month-{day:%Y-%m}" for day in days),
            *(f"year-{day:%Y}" for day in days),
        }


class TestBalanceSheets:
    """``sheet/<day>/<section>/<chart account>``."""

    def test_the_day_the_40_00_is_paid(self, read, world):
        """960.00, 500.00 and 25.00 held, 12,000.00 owed.

        What the accounts opened with is 1,525.00 - 12,000.00, and 40.00 has been spent since:
        -10,515.00 of equity, and 12,000.00 - 10,515.00 is the 1,485.00 held.
        """
        assert _under(read("sheet"), world.paydays[1] + 2 * _DAY) == {
            f"assets/linked-Asset-{world.checking}": "960.00",
            f"assets/linked-Asset-{world.savings}": "500.00",
            f"assets/linked-Asset-{world.archived}": "25.00",
            f"assets/linked-Asset-{world.checking}/called": "Checking",
            f"assets/linked-Asset-{world.savings}/called": "Savings",
            f"assets/linked-Asset-{world.archived}/called": "Old Savings",
            "assets/total": "1485.00",
            f"liabilities/linked-Liability-{world.loan}": "12000.00",
            f"liabilities/linked-Liability-{world.loan}/called": "Test Loan",
            "liabilities/total": "12000.00",
            f"equity/anchor_equity-Equity-{world.checking}": "1000.00",
            f"equity/anchor_equity-Equity-{world.savings}": "500.00",
            f"equity/anchor_equity-Equity-{world.archived}": "25.00",
            f"equity/equity_opening-Equity-{world.loan}": "-12000.00",
            f"equity/anchor_equity-Equity-{world.checking}/called": "Checking -- Opening",
            f"equity/anchor_equity-Equity-{world.savings}/called": "Savings -- Opening",
            f"equity/anchor_equity-Equity-{world.archived}/called": "Old Savings -- Opening",
            f"equity/equity_opening-Equity-{world.loan}/called": "Test Loan -- Opening",
            "equity/Retained Earnings": "-40.00",
            "equity/total": "-10515.00",
            "tie_out/assets": "1485.00", "tie_out/liabilities_plus_equity": "1485.00",
            "tie_out/ledger_net": "0.00", "tie_out/in_balance": "True",
        }

    def test_a_renamed_account_moves_its_names_alone(self, read, world):
        """Its own line and its opening's, on every day it is on the books; no amount and no line
        of another account."""
        before = read("sheet")
        db.session.get(Account, world.savings).name = "Rainy day"
        db.session.commit()
        after = read("sheet")
        on = [day for day in dict.fromkeys(name.partition("/")[0] for name in before)
              if f"{day}/assets/linked-Asset-{world.savings}" in before]
        assert before.keys() == after.keys() and on
        assert {name: after[name] for name in before if before[name] != after[name]} == {
            f"{day}/{line}/called": called for day in on for line, called in (
                (f"assets/linked-Asset-{world.savings}", "Rainy day"),
                (f"equity/anchor_equity-Equity-{world.savings}", "Rainy day -- Opening"),
            )
        }

    def test_the_days_that_are_read(self, read, world):
        """Every day from the day before the first paycheck to today, and the month ends before.

        The earliest is the day before the loan opened on the first of a month, so itself a
        month's last.
        """
        daily_from = world.paydays[0] - _DAY
        month_ends = {
            day - _DAY for day in days_in_range(world.loan_opened, daily_from) if day.day == 1
        }
        assert {name.partition("/")[0] for name in read("sheet")} == {
            str(day) for day in month_ends | set(days_in_range(daily_from, display_today()))
        }


class TestLoanPayments:
    """``loan/<account>/<installment>/<which>/<part>``."""

    def test_two_payments_of_one_installment(self, read, records):
        """The first clears the month's charges and the second is all principal.

        A month at 6% on 12,000.00 is 60.00 of interest, and a twelfth of 480.00 is 40.00 of
        escrow: 500.00 - 60.00 - 40.00 = 400.00.
        """
        paid = f"{records.car_loan}/{records.installment}"
        assert read("loan") == {
            f"{paid}/1/cash": "500.00", f"{paid}/1/principal": "400.00",
            f"{paid}/1/interest": "60.00", f"{paid}/1/escrow": "40.00",
            f"{paid}/2/cash": "100.00", f"{paid}/2/principal": "100.00",
            f"{paid}/2/interest": "0.00", f"{paid}/2/escrow": "0.00",
        }


class TestPlans:
    """``plan/<plan>/<figure>``."""

    def test_what_is_paid_and_what_is_still_planned(self, read, world):
        """Paid holds nothing back; planned holds its amount, signed for its account."""
        assert read("plan") == {
            f"{plan}/{figure}": amount
            for plan, amounts in {
                f"row-{world.groceries}": ("40.00", "40.00", "0.00"),
                f"row-{world.rent}": ("250.00", "250.00", "-250.00"),
                f"transfer-{world.transfer}-on-{world.checking}": (
                    "100.00", "100.00", "-100.00",
                ),
                f"transfer-{world.transfer}-on-{world.savings}": ("100.00", "100.00", "100.00"),
            }.items()
            for figure, amount in zip(("budgeted", "counts", "held"), amounts, strict=True)
        }

    def test_an_envelope_carried_forward(self, read, records):
        """The closed one spent 60.00 of 100.00, so the open one has 140.00, and 90.00 left."""
        plans = read("plan")
        assert _under(plans, f"row-{records.closed}") == {
            "budgeted": "100.00", "counts": "60.00", "held": "0.00",
            "spent": "60.00", "spent-on-cards": "0.00", "left": "40.00",
        }
        assert _under(plans, f"row-{records.open}") == {
            "budgeted": "140.00", "counts": "140.00", "held": "-90.00",
            f"carried-from-row-{records.closed}": "40.00",
            "spent": "50.00", "spent-on-cards": "0.00", "left": "90.00",
        }

    def test_a_bill_paid_in_part_in_another_paycheck(self, read, world):
        """100.00 of the 250.00 rent, paid on the payday of the paycheck before its own.

        The whole plan's are read, so 150.00 is left and held back, though none of the 100.00
        counts where the rest waits.
        """
        rent = db.session.get(Transaction, world.rent)
        paid_in_part(rent, Decimal("100.00"), on=world.paydays[4])
        db.session.commit()
        assert _under(read("plan"), f"row-{world.rent}") == {
            "budgeted": "250.00", "counts": "250.00", "held": "-150.00",
            "spent": "100.00", "spent-on-cards": "0.00", "left": "150.00",
        }

    def test_a_deleted_plan_is_not_read(self, read, world):
        """The rent goes; the other plans stay."""
        db.session.get(Transaction, world.rent).is_deleted = True
        db.session.commit()
        plans = read("plan")
        assert not _under(plans, f"row-{world.rent}")
        assert _under(plans, f"row-{world.groceries}")


class TestBankAgreement:
    """``bank/<account>/<day>/<figure>``."""

    def test_each_day_of_the_bank_file(self, read, records, world):
        """The day before the books open, the day they open, one that agrees, two that do not.

        The 7.00 only the bank has leaves the books 7.00 higher from its day on.
        """
        opened = world.paydays[2]
        figures = (
            "bank_lines", "recorded", "waiting", "asserted", "app_balance", "waiting_through",
            "bank_balance", "residue", "gap", "off_by", "early", "caught_up",
        )
        # The last two, ``early`` and ``caught_up``: no balance typed held money the bank
        # posted later (step#6768).
        days = {
            opened - _DAY: "0.00 None None None None None 2000.00 None None None None None",
            opened: "0.00 None None None 2000.00 0.00 2000.00 None 0.00 0.00 None None",
            opened + _DAY: "-30.00 -30.00 0.00 0.00 1970.00 0.00 1970.00 0.00 0.00 0.00 0.00 0.00",
            opened + 2 * _DAY:
                "-7.00 0.00 0.00 0.00 1970.00 0.00 1963.00 7.00 7.00 7.00 0.00 0.00",
            opened + 3 * _DAY: "0.00 0.00 0.00 0.00 1970.00 0.00 1963.00 0.00 7.00 7.00 0.00 0.00",
        }
        bank = read("bank")
        in_all = _under(bank, records.bills, "in-all")
        assert {name: value for name, value in bank.items() if "/in-all/" not in name} == {
            f"{records.bills}/{day}/{figure}": value
            for day, values in days.items()
            for figure, value in zip(figures, values.split(), strict=True)
        }
        assert in_all == {
            "app_ahead": "7.00", "bank_ahead": "0.00", "waiting_total": "0.00",
            "asserted_total": "0.00", "asserted_gross": "0.00", "unpriced_days": "0",
            "standing_gap": "7.00", "constant_offset": "None",
        }


class TestSpending:
    """``spending/<window>/<part>/...``."""

    @pytest.fixture(autouse=True)
    def _late_march(self, monkeypatch):
        """March 23, 2026: the first paycheck opens January 26 and the second February 9."""
        freeze_today(monkeypatch, date(2026, 3, 23))

    @pytest.fixture(name="spent")
    def _spent(self, read, world, seed_user, periods):
        """February's report, once 60.00 is paid in its paycheck on a plan of 50.00.

        Paid on its payday, when it was due.  The 40.00 was due that day too and paid two days
        late.  The new one's group holds the separator.
        """
        category = seed_user["categories"]["Rent"]
        category.group_name = "Home/Car"
        repair = create_settled_cash_transaction(
            seed_user, periods[1], Decimal("50.00"), settled_amount=Decimal("60.00"),
            name="Repair", category=category, settled_on=world.paydays[1],
        )
        db.session.commit()
        return _under(read("spending"), "month-2026-02"), repair.id

    def test_the_hero_and_the_windows_before_it(self, spent):
        """100.00, against a January that spent nothing, so no percent can be said.

        No month before January has a paycheck.

        One bill on time and one two days late: an average of a day late.
        """
        report, _ = spent
        assert _under(report, "hero") == {
            "spent_total": "100.00", "moved_total": "100.00",
            "vs_prior/baseline": "0.00", "vs_prior/delta": "100.00", "vs_prior/pct": "None",
            "vs_average/baseline": "0.00", "vs_average/delta": "100.00",
            "vs_average/pct": "None",
            "payment_timing/total_bills_paid": "2", "payment_timing/paid_on_time": "1",
            "payment_timing/paid_late": "1", "payment_timing/avg_days_before_due": "-1.00",
        }
        assert _under(report, "series") == {
            "0-back": "100.00", "1-back": "0.00",
            "0-back/window": "month-2026-02", "1-back/window": "month-2026-01",
            **{f"{back}-back": "None" for back in range(2, 12)},
            **{f"{back}-back/window": f"month-2025-{14 - back:02d}" for back in range(2, 12)},
        }

    @pytest.mark.usefixtures("world")
    def test_the_month_and_the_year_under_each_bar(self, read):
        """A chart ends with the month or the year it is of, and goes back one of them a bar:
        this month's begins with the month after this one, a year ago."""
        figures, year, month = read("spending"), display_today().year, display_today().month
        for bars in (
            [f"month-{year}-{of:02d}" for of in range(month, 0, -1)]
            + [f"month-{year - 1}-{of:02d}" for of in range(12, month, -1)],
            [f"year-{year - back}" for back in range(12)],
        ):
            assert [
                figures[f"{bars[0]}/series/{back}-back/window"] for back in range(12)
            ] == bars

    def test_where_it_went(self, spent, seed_user):
        """60.00 and 40.00 of 100.00, each new since the month before."""
        report, repair = spent
        rent, groceries = (seed_user["categories"][name].id for name in ("Rent", "Groceries"))
        assert _under(report, "breakdown") == {
            f"{about}/{figure}": value
            for about, amount, share in (
                ("group-Home%2FCar", "60.00", "0.60"), (f"category-{rent}", "60.00", "0.60"),
                ("group-Family", "40.00", "0.40"), (f"category-{groceries}", "40.00", "0.40"),
            )
            for figure, value in (
                ("amount", amount), ("share", share), ("delta", amount), ("is_new", "True"),
            )
        } | {
            f"category-{rent}/item_name": "Rent", f"category-{groceries}/item_name": "Groceries",
        }
        assert _under(report, "changes") == {
            f"category-{category}/{figure}": value
            for category, amount, group, item in (
                (rent, "60.00", "Home/Car", "Rent"), (groceries, "40.00", "Family", "Groceries"),
            )
            for figure, value in (
                ("current", amount), ("prior", "0.00"), ("delta", amount), ("is_new", "True"),
                ("group_name", group), ("item_name", item),
            )
        }
        assert _under(report, "surprises") == {
            f"row-{repair}/estimated": "50.00", f"row-{repair}/actual": "60.00",
            f"row-{repair}/delta": "10.00", "net": "10.00", f"row-{repair}/name": "Repair",
            f"row-{repair}/group_name": "Home/Car", f"row-{repair}/item_name": "Rent",
        }

    def test_what_the_report_says_it_is_of(self, spent, world):
        """The account the grid opens on and the month, of what is paid alone."""
        report, _ = spent
        assert _under(report, "scope") == {
            "account_id": str(world.checking), "account_name": "Checking",
            "beside_names": "none", "card_names": "none",
            "window_label": "February 2026",
        }

    def test_no_paycheck_has_a_report(self, spent, read):
        """Each window read is a month or a year."""
        assert spent
        assert {window.partition("-")[0] for window in read("spending")} == {"month", "year"}

    def test_an_owner_with_no_account_for_it_has_no_report(self, read, world):
        """Every account the grid can show is archived, so the family finds nothing, and ends."""
        for account_id in (world.checking, world.savings):
            db.session.get(Account, account_id).is_active = False
        db.session.commit()
        with pytest.raises(NothingMeasured, match="the family spending found no figure"):
            read("spending")
