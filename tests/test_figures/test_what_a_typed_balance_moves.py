"""What step#1226 says a balance typed for checking moves, worked by hand.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up records and a made-up
reading of the version before, taken on Feb 3.  Checking opened years before with 1,000.00, the
first balance typed for it:

* **Jan 5**, 100.00 posted: 900.00;
* **Jan 10**, 850.00 typed, which set the balance: from then on 50.00 short of the records;
* **Feb 2**, 40.00 posted: ``850 - 40 = 810``, and by the records ``1,000 - 100 - 40 = 860``.
  860.00 typed that noon, in New York, which set the balance to what the records come to;
* **Feb 2** too, 25.00 bought that the bank had not posted.  The bank should show 835.00.

So Jan 10 to Feb 1 move by 50.00 and no other day does.  Its paychecks are of Jan 2, Jan 16 and
Jan 30.
"""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatementSourceEnum
from app.models.statement_import import StatementImport
from app.models.user import UserSettings
from tests._events import bought, entered_at, event_of
from tests._test_helpers import (
    append_balance_assertion,
    create_envelope_txn,
    create_settled_cash_transaction,
    governing_opening_row,
)
from tests.test_figures._expecting import MODULES, amounts, expect

_AN_HOUR = timedelta(hours=1)
_CHECKS = MODULES / "a_typed_balance_checks_checking.py"
_JANUARY = [date(2026, 1, day) for day in range(1, 32)]
_FEBRUARY = [date(2026, 2, day) for day in range(1, 29)]
_ENDS = {"2026-01-02": "2026-01-15", "2026-01-16": "2026-01-29", "2026-01-30": "2026-02-12"}


def _noon(day):
    """Noon in New York on a winter's *day*, as the app stores a moment."""
    return datetime(day.year, day.month, day.day, 17, 0, tzinfo=timezone.utc)


_TYPED = _noon(date(2026, 2, 2))


@pytest.fixture(name="checking")
def _checking(db, seed_user, seed_periods):
    """Checking as the module describes it, but for the 25.00: its row, and that purchase's."""
    checking = seed_user["account"]
    db.session.query(UserSettings).filter_by(user_id=seed_user["user"].id).update(
        {"default_grid_account_id": checking.id, "grid_default_periods": 1})
    for period, day, amount in ((0, date(2026, 1, 5), "100.00"), (2, date(2026, 2, 2), "40.00")):
        spent = create_settled_cash_transaction(
            seed_user, seed_periods[period], Decimal(amount), settled_on=day)
        entered_at(event_of(spent), _noon(day) - _AN_HOUR)
    for day, amount in ((date(2026, 1, 10), "850.00"), (date(2026, 2, 2), "860.00")):
        append_balance_assertion(
            db.session, checking, Decimal(amount), _noon(day), recorded_at=_noon(day))
    db.session.commit()
    return checking


def _buys(db, seed_user, period, moment):
    """25.00 bought on Feb 2 and entered at *moment*, which the bank has not posted."""
    envelope = create_envelope_txn(
        seed_user, db.session, period, "Groceries", Decimal("300.00"))
    entered_at(bought(envelope, Decimal("25.00"), date(2026, 2, 2)), moment)
    db.session.commit()


def _shared(names, figures):
    """Each of *figures* under every one of *names*, a word in them replaced by it."""
    return {name.format(each): value for each in names for name, value in figures.items()}


def _closes(account, corrected):
    """Every figure that is Checking's balance on one day.

    *corrected* is what each day from Jan 10 to Feb 1 closed at: 850.00 before, 900.00 after.
    """
    def close(day):
        if day < date(2026, 1, 5):
            return "1000.00"
        if day < date(2026, 1, 10):
            return "900.00"
        if day < date(2026, 2, 2):
            return corrected
        return "860.00" if day < date(2026, 2, 4) else "835.00"

    return {
        **{f"{family}/{day}": close(day) for day in (*_JANUARY, *_FEBRUARY)
           for family in (f"balance/{account}", f"cash/{account}/each-day")},
        **{f"cash/{account}/paycheck-end/{end}": close(date.fromisoformat(end))
           for end in _ENDS.values()},
        # Asked from Jan 15, for the day after, its paycheck's end, today and the last of all.
        f"past/{account}/2026-01-15/next-day": corrected,
        f"past/{account}/2026-01-15/paycheck-end": corrected,
        f"past/{account}/2026-01-15/today": "860.00",
        f"past/{account}/2026-01-15/last-saved": "835.00",
        # A day no balance is known for stays so.
        f"past/{account}/2026-01-16/next-day": "None",
    }


def _paychecks(account, corrected, book_vs_bank):
    """Each paycheck's row of the grid, from what it held before to what it ends with.

    ``1,000 - 90 - 10 - 50 = 850``, then ``850 - 75 + 10 + 50 = 835``.
    """
    said = {
        "2026-01-02": ("-90.00", "-10.00", corrected), "2026-01-16": ("0.00", "0.00", corrected),
        "2026-01-30": ("-75.00", "10.00", "835.00"),
    }
    return {
        f"paycheck/{account}/{payday}/{total}": value
        for (payday, figures), gap in zip(said.items(), book_vs_bank, strict=True)
        for total, value in (*zip(("net", "period_timing", "balance"), figures, strict=True),
                             ("book_vs_bank", gap))
    }


def _sheet(account, assets, equity, holds, opened):
    """One balance sheet, beside 500.00 of savings and 200.00 of a loan.

    What it says of the assets, the equity, what Checking holds and what its books opened with.
    """
    return {
        "assets/total": assets, "equity/total": equity, "tie_out/assets": assets,
        "tie_out/liabilities_plus_equity": assets, "liabilities/total": "200.00",
        f"assets/linked-Asset-{account}": holds, "assets/linked-Asset-77": "500.00",
        f"equity/anchor_equity-Equity-{account}": opened, "equity/Retained Earnings": "-100.00",
    }


def _sheets(account, assets, equity, holds, opened):
    """The balance sheet of Jan 16, of which the four are told, and today's, which stays."""
    page = "page/analytics/balance-sheet"
    then = _sheet(account, assets, equity, holds, opened)
    today = _sheet(account, "1360.00", "1160.00", "860.00", "1000.00")
    return {
        **{f"sheet/2026-01-16/{name}": value for name, value in then.items()},
        **{f"sheet/2026-02-03/{name}": value for name, value in today.items()},
        f"{page}/2026-01-16": amounts(
            f"{assets}, 200.00, {equity}", f"{holds}, 500.00, {assets}", "200.00, 200.00",
            f"{opened}, -100.00, 500.00, -200.00, {equity}"),
        f"{page}/2026-02-03": "1360.00, 200.00, 1160.00, 860.00, 500.00, 1360.00",
        f"{page}/opens-on": "2026-02-03",
    }


def _bank(account, *moved):
    """What three days of the comparison with the bank say, and what it says in all.

    *moved* is Jan 10's balance and gap, what each later day corrected, and the gross of that
    and how far apart the two stay.
    """
    balance, gap, corrected, gross, constant = moved
    every = {
        "waiting": "0.00", "early": "0.00", "caught_up": "0.00", "residue": "0.00",
        "waiting_through": "0.00",
    }
    days = {
        # A day inside the opening balance states a balance and no movement.
        "2026-01-04": dict.fromkeys(("recorded", "asserted", *every), "None") | {
            "bank_lines": "0.00", "bank_balance": "1000.00", "app_balance": "1000.00",
            "gap": "0.00", "off_by": "0.00"},
        "2026-01-10": every | {
            "bank_lines": "0.00", "recorded": "0.00", "asserted": corrected[0],
            "bank_balance": "900.00", "app_balance": balance, "gap": gap, "off_by": gap},
        "2026-02-02": every | {
            "bank_lines": "-40.00", "recorded": "-40.00", "asserted": corrected[1],
            "bank_balance": "860.00", "app_balance": "860.00", "gap": "0.00", "off_by": "0.00"},
        "in-all": {
            "bank_ahead": "0.00", "app_ahead": "0.00", "asserted_total": "0.00",
            "asserted_gross": gross, "standing_gap": "0.00", "constant_offset": constant},
    }
    return {
        f"bank/{account}/{day}/{name}": value
        for day, figures in days.items() for name, value in figures.items()
    }


def _calendar(january, february):
    """The calendar's two months: a month gone by headed by its last close, and today's by 860.00.

    Each says what came in and went out, its lowest close, its chart, the 500.00 the chart is
    drawn against, then each day.  Jan 5 names its 100.00, and Feb 2 its 40.00.
    """
    def whole(closes):
        return [f"{Decimal(close):.0f}.00" for close in closes]

    ends, low = january[-1], min(january, key=Decimal)
    days = whole(january)
    gone = amounts(f"{ends}, 0.00, 100.00", low, *january, "500.00",
                   *days[:4], "100.00", *days[4:])
    days = whole(february)
    now = amounts("860.00, 0.00, 40.00, 0.00, 25.00, 835.00, 835.00", *february, "500.00",
                  days[0], "40.00", *days[1:])
    page = "page/analytics/calendar"
    return {page: now, f"{page}/month-2026-01": gone, f"{page}/month-2026-02": now,
            f"{page}/opens-on": "month-2026-02", f"{page}/year-2026": "0.00, 850.00"}


def _before(account, opened_on):
    """The whole of what the version before said."""
    closes = _closes(account, "850.00")
    page, its = "page/grid", f"page/accounts/{account}"
    history = "860.00, 810.00, 50.00, 850.00, 900.00, -50.00, 1000.00, 1000.00, 0.00, 1000.00"
    band = amounts("835.00, 835.00, 835.00", "5.00, -6.00", "850.00, 850.00, 835.00")
    compared = "860.00, 1000.00, 860.00, 0.00"
    plan = "0.00, 75.00, -75.00, 10.00, 50.00, 835.00"
    return {
        **closes,
        **_paychecks(account, "850.00", ("-50.00", "0.00", "50.00")),
        **_sheets(account, "1350.00", "1150.00", "850.00", "950.00"),
        **_bank(account, "850.00", "-50.00", ("-50.00", "50.00"), "100.00", "None"),
        **_calendar([closes[f"balance/{account}/{day}"] for day in _JANUARY],
                    [closes[f"balance/{account}/{day}"] for day in _FEBRUARY]),
        # What each balance typed was booked as, beside the opening and what was spent.
        f"line/linked-Asset-{account}/2026-01-10/no-paycheck": "-50.00",
        f"line/linked-Asset-{account}/2026-02-02/no-paycheck": "50.00",
        f"line/linked-Asset-{account}/{opened_on}/no-paycheck": "1000.00",
        f"line/anchor_equity-Equity-{account}/2026-01-10/no-paycheck": "50.00",
        f"line/anchor_equity-Equity-{account}/2026-02-02/no-paycheck": "-50.00",
        f"line/anchor_equity-Equity-{account}/{opened_on}/no-paycheck": "-1000.00",
        f"line/linked-Asset-{account}/2026-01-05/2026-01-02": "-100.00",
        f"{its}/anchor-display": "860.00, 860.00",
        f"{its}/anchor-form": "860.00",
        f"{its}/anchor-difference/typed-0.00": "860.00, 0.00, -860.00",
        f"{its}/outstanding-difference": compared,
        f"{its}/reconcile": "860.00, 25.00",
        f"{its}/balance-history": history,
        f"{its}/details/band": band,
        f"{its}/details": amounts(band, "860.00, 25.00", compared, history),
        f"{its}/statements/agreement": amounts(
            "0.00, 0.00", "0.00, 100.00", "0.00", "900.00", "0.00, 1000.00, 1000.00, 0.00",
            "0.00, 0.00, -50.00, 900.00, 850.00, -50.00", "-40.00, -40.00, 50.00, 860.00, 860.00",
            "0.00"),
        # The head, a cell, the table's rows, the phone's list, its first paycheck, its plan of
        # those from today's on, and an item of it.
        f"{page}/on-{account}": amounts(
            "860.00, 860.00", "3.00", "-10.00, 0.00, 10.00", "-50.00, 0.00, 50.00",
            "850.00, 850.00, 835.00", "7.00", "-90.00, -10.00, -50.00, 850.00", plan, "9.00"),
        page: amounts("860.00, 860.00", "3.00", "10.00", "50.00", "835.00", "7.00",
                      "-75.00, 10.00, 50.00, 835.00", plan, "9.00"),
        f"{page}/balance-row/on-{account}": (
            "-10.00, 0.00, 10.00, -50.00, 0.00, 50.00, 850.00, 850.00, 835.00"),
        f"{page}/balance-row": "10.00, 50.00, 835.00",
        f"{page}/this-period-summary/paycheck-2026-01-02": (
            "-90.00, -10.00, -50.00, 850.00, 0.00, 90.00"),
        f"{page}/this-period-summary/paycheck-2026-01-16": "0.00, 850.00, 0.00, 0.00",
        f"{page}/this-period-summary/paycheck-2026-01-30": (
            "-75.00, 10.00, 50.00, 835.00, 0.00, 75.00"),
        "page/dashboard": "835.00, 75.00, 4.00", "page/dashboard/pulse": "835.00, 75.00",
        "page/dashboard/balance": "835.00",
        # Today's four totals, the line, the assets' band and the debts'.
        **_shared(("page/savings", "page/savings/cockpit"), {"{}": amounts(
            "1135.00, 1335.00, 200.00, 1335.00", "1150.00, 1150.00, 1135.00",
            "1350.00, 1350.00, 1335.00", "200.00, 200.00, 200.00", "835.00")}),
        "plan/row-9/budgeted": "850.00",
    }


def _moved(account, cell, compared):
    """Every figure that moves, by its name, given the two the last balance typed decides.

    *cell* is what the grid says at its head: what the bank should show, twice, how far off the
    last check came out, and what is not posted.  *compared* is the account page's comparison.
    """
    closes = _closes(account, "900.00")
    page, its = "page/grid", f"page/accounts/{account}"
    shows, _, *check = cell.split(", ")
    history = "860.00, 850.00, 1000.00, 1000.00"
    band = amounts("835.00, 835.00, 835.00", *check, "5.00, -6.00", "900.00, 900.00, 835.00")
    plan = "0.00, 75.00, -75.00, 10.00, 835.00"
    return {
        **closes,
        **_paychecks(account, "900.00", ("0.00", "0.00", "0.00")),
        **_sheets(account, "1400.00", "1200.00", "900.00", "1000.00"),
        **_bank(account, "900.00", "0.00", ("0.00", "0.00"), "0.00", "0.00"),
        **_calendar([closes[f"balance/{account}/{day}"] for day in _JANUARY],
                    [closes[f"balance/{account}/{day}"] for day in _FEBRUARY]),
        f"{its}/anchor-display": cell,
        f"{its}/anchor-form": shows,
        f"{its}/anchor-difference/typed-0.00": "835.00, 0.00, -835.00, 25.00",
        f"{its}/outstanding-difference": compared,
        f"{its}/balance-history": history,
        f"{its}/details/band": band,
        f"{its}/details": amounts(
            band, "860.00, 25.00", compared.replace("no amount", ""), history),
        f"{its}/statements/agreement": amounts(
            "0.00, 0.00", "0.00", "900.00", "0.00, 1000.00, 1000.00, 0.00",
            "0.00, 0.00, 900.00, 900.00, 0.00", "-40.00, -40.00, 860.00, 860.00, 0.00"),
        f"{page}/on-{account}": amounts(
            cell, "3.00", "-10.00, 0.00, 10.00", "900.00, 900.00, 835.00", "7.00",
            "-90.00, -10.00, 900.00", plan, "9.00"),
        page: amounts(
            cell, "3.00", "10.00", "835.00", "7.00", "-75.00, 10.00, 835.00", plan, "9.00"),
        f"{page}/balance-row/on-{account}": "-10.00, 0.00, 10.00, 900.00, 900.00, 835.00",
        f"{page}/balance-row": "10.00, 835.00",
        f"{page}/this-period-summary/paycheck-2026-01-02": "-90.00, -10.00, 900.00, 0.00, 90.00",
        f"{page}/this-period-summary/paycheck-2026-01-16": "0.00, 900.00, 0.00, 0.00",
        f"{page}/this-period-summary/paycheck-2026-01-30": "-75.00, 10.00, 835.00, 0.00, 75.00",
        **_shared(("page/savings", "page/savings/cockpit"), {"{}": amounts(
            "1135.00, 1335.00, 200.00, 1335.00", "1200.00, 1200.00, 1135.00",
            "1400.00, 1400.00, 1335.00", "200.00, 200.00, 200.00", "835.00")}),
    }


def _asked(db, tmp_path, account):
    """The reading before, less what the ledger booked a balance typed as, and what it becomes."""
    before = _before(account.id, governing_opening_row(db.session, account).opened_on)
    done, written = expect(db, tmp_path, _CHECKS.read_text(encoding="utf-8"), before)
    assert done.returncode == 0, done.stderr
    stays = {
        name: value for name, value in before.items()
        if not name.startswith("line/") or value.lstrip("-") != "50.00"
    }
    assert len(stays) == len(before) - 4
    return stays, json.loads(written.read_text(encoding="utf-8"))


def test_what_was_bought_before_the_balance_was_typed_is_what_it_missed(
    db, seed_user, seed_periods, tmp_path, checking,
):
    """860.00 typed at noon over 860.00 posted, less the 25.00 he entered at 11: 25.00 apart.

    The bank should show 835.00, so the grid opens with it, 25.00 more at the bank and 25.00 not
    posted yet, and the dashboard says the first of the two.
    """
    _buys(db, seed_user, seed_periods[2], _TYPED - _AN_HOUR)

    stays, said = _asked(db, tmp_path, checking)

    assert said == {
        **stays, **_moved(checking.id, "835.00, 835.00, 25.00, 25.00",
                          "860.00, 1000.00, 835.00, 25.00, 25.00"),
        "page/dashboard": "835.00, 25.00, 75.00, 4.00",
        "page/dashboard/pulse": "835.00, 25.00, 75.00",
    }


def test_what_was_bought_after_the_two_matched_is_new(
    db, seed_user, seed_periods, tmp_path, checking,
):
    """Entered at 1 PM, the 25.00 came after 860.00 had matched: the check stays matched."""
    _buys(db, seed_user, seed_periods[2], _TYPED + _AN_HOUR)

    stays, said = _asked(db, tmp_path, checking)

    assert said == {
        **stays,
        **_moved(checking.id, "835.00, 835.00, 25.00", "860.00, 1000.00, 860.00, 0.00"),
    }


def test_a_bank_file_imported_since_ends_the_question(
    db, seed_user, seed_periods, tmp_path, checking,
):
    """A file covering Feb 2, imported after the 860.00 was typed, answers it: nothing is apart."""
    _buys(db, seed_user, seed_periods[2], _TYPED - _AN_HOUR)
    db.session.add(StatementImport(
        account_id=checking.id, user_id=seed_user["user"].id, file_name="february.csv",
        source_id=ref_cache.statement_source_id(StatementSourceEnum.SECU_CHECKING_CSV),
        file_digest="f" * 64, declared_start=date(2026, 2, 1), declared_end=date(2026, 2, 3),
    ))
    db.session.commit()

    stays, said = _asked(db, tmp_path, checking)

    assert said == {**stays, **_moved(checking.id, "835.00, 835.00, 25.00", "no amount")}
