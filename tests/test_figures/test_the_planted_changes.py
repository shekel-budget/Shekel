"""Each planted change (``tests/figures/controls/``) on made-up data: what it says moves, moves.

Every case reads the figures, makes the change as the runner makes it (``plant.py``, its movements
renumbered with it), and reads them again.  Two things are held: the second reading is the one the
module says, and what it says is what is worked by hand here.
"""

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import psycopg
import pytest

from app import ref_cache
from app.enums import TxnTypeEnum, WithholdingKindEnum
from app.extensions import db
from app.models.account import Account
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import balance_at, transaction_service
from app.services.card_terms import set_terms
from app.services.statement_match import accept_match
from app.utils.business_days import bank_day
from app.utils.dates import CALENDAR_DATE_MAX, days_in_range, display_today
from tests._card_terms import TERMS_FROM, card_terms
from tests._events import bought, event_of, matched
from tests._match_submission import a_submission
from tests._repo_root import REPO_ROOT
from tests._review_pass import a_scope
from tests._statement_rows import seed_import
from tests._test_helpers import (
    add_test_pay_stub,
    build_pay_stub_world,
    create_account_of_type,
    create_account_via_service,
    create_settled_cash_transaction,
    create_settled_transfer,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    record_test_pay_stub_year_to_date,
)
from tests.figures import pages, past_days, plant, spending
from tests.figures.controls import paid_estimate, pay_stub
from tests.figures.families import FAMILIES, read_figures
from tests.figures.report_days import windows

_DAY = timedelta(days=1)
_CONTROLS = REPO_ROOT / "tests" / "figures" / "controls"
#: The families a purchase's bank day moves, ``past`` apart.
_BY_ITS_DAY = ("balance", "cash", "line", "sheet", "bank")


@dataclass(frozen=True)
class _Planted:
    """The figures before a change, what its module says they become, and what was read after."""

    before: "dict[str, str]"
    must: "dict[str, str] | None"
    after: "dict[str, str]"

    @property
    def read(self) -> "dict[str, str]":
        """What the module says of the families that were read again."""
        again = {name.partition("/")[0] for name in self.after}
        return {name: value for name, value in self.must.items()
                if name.partition("/")[0] in again}

    @property
    def moves(self) -> "dict[str, tuple[str | None, str | None]]":
        """Each figure the module says moves, in the families it speaks for: before and after."""
        speaks_for = {name.partition("/")[0] for name in self.must}
        return {
            name: (self.before.get(name), self.must.get(name))
            for name in self.before.keys() | self.must.keys()
            if name.partition("/")[0] in speaks_for
            and self.before.get(name) != self.must.get(name)
        }


@pytest.fixture(name="plant_and_read")
def _plant_and_read(app, monkeypatch, tmp_path):
    """Read *families*, make one control's change, and read those it speaks for again.

    ``beside`` holds figures of families not read, worked by hand: a change is stated from them
    as from the rest, so one that speaks for many families is held to them a few at a time.  A
    page is always among them, as in the whole reading the runner hands over: no other family has
    a name as short.
    """
    def planted(control, *families, beside=()):
        """The three readings, the last none where nothing was planted."""
        before = {} if "page" in families else {"page/grid": "1.00"}
        before |= dict(beside) | read_figures(app, {word: FAMILIES[word] for word in families})
        reading, written = tmp_path / "reading.json", tmp_path / "must.json"
        reading.write_text(json.dumps(before), encoding="utf-8")
        monkeypatch.setenv(
            "DATABASE_URL", db.engine.url.set(drivername="postgresql").render_as_string(
                hide_password=False),
        )
        db.session.commit()
        plant.main(_CONTROLS / f"{control}.py", reading, written)
        must = json.loads(written.read_text(encoding="utf-8"))
        after = {} if must is None else read_figures(app, {
            word: FAMILIES[word] for word in families
            if any(name.startswith(f"{word}/") for name in must)
        })
        return _Planted(before, must, after)
    return planted


@pytest.fixture(name="read_near")
def _read_near(monkeypatch):
    """Read the past days within a week of a day, and the spending of windows within a month.

    Each reading is made twice here, and every past day and window is most of what one takes.
    ``test_the_page_families.py`` and ``test_the_money_families.py`` read them all.
    """
    def near(on):
        """Leave out every other past day and window."""
        named = {
            f"{kind}-{day:{form}}" for day in days_in_range(on - 31 * _DAY, on + 31 * _DAY)
            for kind, form in (("paycheck", "%Y-%m-%d"), ("month", "%Y-%m"), ("year", "%Y"))
        }
        monkeypatch.setattr(spending, "windows", lambda ctx: [
            window for window in windows(ctx) if window[0] in named])
        monkeypatch.setattr(past_days, "days_in_range", lambda first, last: [
            day for day in days_in_range(first, last) if abs(day - on) <= 7 * _DAY])
    return near


@dataclass(frozen=True)
class _Shop:
    """A purchase the bank took on :attr:`day`, on an account of 1,000.00 its file covers.

    5.00 of an envelope of 20.00, paid.  The bank says 7.00 left that day, so the books stood
    2.00 above it from then on.
    """

    account: int
    category: int
    day: date
    payday: date


@pytest.fixture(name="shop")
def _shop(request, seed_user, periods):
    """The purchase, its day and the next in one month, beside ``world``.

    ``world`` is asked for so its rows are there to read.
    """
    request.getfixturevalue("world")
    return _open_the_shop(seed_user, periods[2], bank=("7.00", "993.00"))


@pytest.fixture(
    name="level_shop", params=[False, True], ids=["unmatched", "matched to its line"],
)
def _level_shop(request, seed_user, periods):
    """The same with the bank taking the 5.00 the books say, its line matched or not."""
    return _open_the_shop(
        seed_user, periods[2], bank=("5.00", "995.00"), matches=request.param,
    )


def _open_the_shop(seed_user, period, *, bank, matches=False):
    """Make the shop's account, its purchase and the bank's file.

    *bank* is what the file says it took that day, and what it held four days after.
    *matches*: the file's line is matched to the purchase, which takes the bank's amount.
    """
    bank_took, bank_holds = bank
    opened = period.start_date
    account = create_account_via_service(
        seed_user, db.session, "Checking", "Shop", Decimal("1000.00"), observed_on=opened,
    )
    day = opened + 2 * _DAY
    if (day + _DAY).month != day.month:
        day += _DAY
    envelope = generate_row_of(make_expense_template(
        db.session, seed_user, amount="20.00", name="Errands", category_key="Groceries",
        is_envelope=True, account=account,
    ), period)
    purchase = bought(envelope, Decimal("5.00"), day, bank_day=day)
    db.session.refresh(envelope)
    transaction_service.settle_from_entries(envelope)
    seed_import(
        account, stated=bank_holds, effective_on=opened + 6 * _DAY,
        lines=[(day, f"-{bank_took}")], period=(opened - _DAY, opened + 6 * _DAY),
    )
    db.session.commit()
    if matches:
        matched(
            BankStatementLine.query.filter_by(account_id=account.id).one(), purchase,
            difference=None if bank_took == "5.00" else Decimal("5.00") - Decimal(bank_took),
        )
        db.session.commit()
    return _Shop(
        account=account.id, category=seed_user["categories"]["Groceries"].id, day=day,
        payday=opened,
    )


@pytest.mark.parametrize("families", [
    _BY_ITS_DAY, ("past",),
    tuple(word for word in FAMILIES
          if word not in (*_BY_ITS_DAY, "past", "page", "loan", "card")),
], ids=["what its day moves", "what a past day said", "what it leaves alone"])
def test_a_purchase_the_bank_took_a_day_later(plant_and_read, read_near, shop, families):
    """995.00 that day becomes 1,000.00, and the day after is 995.00 still.

    Held that day: 960.00, 500.00, 25.00 and the shop's 995.00, so 2,480.00, against 12,000.00
    owed: equity of -9,520.00, 40.00 and 5.00 of it spent.  The books were 2.00 above the bank;
    with the 5.00 still in them they are 7.00 above, and the day after it is the books' alone,
    which end that day 2.00 above the bank either way.  They agreed until that day, so no one
    offset holds before the change or after it.
    """
    account, day, later = shop.account, shop.day, shop.day + _DAY
    books = f"line/linked-Asset-{account}", f"line/category-Expense-{shop.category}"
    moves = {
        f"balance/{account}/{day}": ("995.00", "1000.00"),
        f"cash/{account}/each-day/{day}": ("995.00", "1000.00"),
        f"{books[0]}/{day}/{shop.payday}": ("-5.00", None),
        f"{books[0]}/{later}/{shop.payday}": (None, "-5.00"),
        f"{books[1]}/{day}/{shop.payday}": ("5.00", None),
        f"{books[1]}/{later}/{shop.payday}": (None, "5.00"),
        f"sheet/{day}/assets/linked-Asset-{account}": ("995.00", "1000.00"),
        f"sheet/{day}/assets/total": ("2480.00", "2485.00"),
        f"sheet/{day}/equity/Retained Earnings": ("-45.00", "-40.00"),
        f"sheet/{day}/equity/total": ("-9520.00", "-9515.00"),
        f"sheet/{day}/tie_out/assets": ("2480.00", "2485.00"),
        f"sheet/{day}/tie_out/liabilities_plus_equity": ("2480.00", "2485.00"),
        f"bank/{account}/{day}/recorded": ("-5.00", "0.00"),
        f"bank/{account}/{day}/residue": ("2.00", "7.00"),
        f"bank/{account}/{day}/app_balance": ("995.00", "1000.00"),
        f"bank/{account}/{day}/gap": ("2.00", "7.00"),
        f"bank/{account}/{day}/off_by": ("2.00", "7.00"),
        f"bank/{account}/{later}/recorded": ("0.00", "-5.00"),
        f"bank/{account}/{later}/residue": ("0.00", "-5.00"),
        f"bank/{account}/in-all/app_ahead": ("2.00", "7.00"),
        f"bank/{account}/in-all/bank_ahead": ("0.00", "5.00"),
        f"past/{account}/{day - _DAY}/next-day": ("995.00", "1000.00"),
    }
    worked = {name: before for name, (before, _) in moves.items() if before is not None} | {
        f"bank/{account}/{later}/{figure}": value for figure, value in (
            ("app_balance", "995.00"), ("gap", "2.00"), ("off_by", "2.00"))
    } | {f"bank/{account}/in-all/constant_offset": "None"}
    read_near(day)
    planted = plant_and_read("purchase_bank_day", *families, beside=worked)
    assert worked.items() <= planted.before.items()
    assert planted.moves == moves
    assert planted.after == planted.read
    assert {name.partition("/")[0] for name in planted.after} == {"owner", *families}


def test_a_purchase_a_day_later_ends_an_offset_that_held(plant_and_read, read_near, level_shop):
    """The bank took the 5.00 the books say, so they agree on every day: a constant 0.00.

    With the 5.00 in the books a day longer they are 5.00 above it that day and level on every
    other, so no one offset holds.  Matched, the purchase has its day from its line, and the
    change is read all the same.
    """
    shop = level_shop
    read_near(shop.day)

    planted = plant_and_read("purchase_bank_day", *_BY_ITS_DAY, "past")

    assert planted.moves[f"bank/{shop.account}/{shop.day}/off_by"] == ("0.00", "5.00")
    assert planted.moves[f"bank/{shop.account}/in-all/constant_offset"] == ("0.00", "None")
    assert planted.after == planted.read


@pytest.mark.usefixtures("world")
def test_a_matched_amount_is_the_banks_after_the_renumbering(
    plant_and_read, seed_user, periods,
):
    """He entered 5.00 and the line it is matched to says 7.00, so 7.00 is what is read.

    The match names the purchase that takes what its line comes to, by a key to its own list
    of members and not to the purchase: left at the old number, it names none, and 5.00 is read.
    """
    shop = _open_the_shop(seed_user, periods[2], bank=("7.00", "993.00"), matches=True)

    planted = plant_and_read("planned_bill", "balance", "paycheck", "cell", "plan", "sheet")

    held = f"balance/{shop.account}/{shop.day}"
    assert (planted.before[held], planted.after[held]) == ("993.00", "993.00")
    assert planted.after == planted.read


@pytest.mark.usefixtures("world")
def test_a_purchase_its_line_says_otherwise_of_is_passed_over(
    plant_and_read, read_near, seed_user, periods,
):
    """Undoing its match would give back the 5.00 he entered for the line's 7.00.

    That moves its account 2.00 beside the day, so it is not taken, and no other purchase has a
    bank file to be held to.
    """
    shop = _open_the_shop(seed_user, periods[2], bank=("7.00", "993.00"), matches=True)
    read_near(shop.day)

    planted = plant_and_read("purchase_bank_day", *_BY_ITS_DAY)

    assert f"balance/{shop.account}/{shop.day}" in planted.before
    assert planted.must is None


def test_a_planned_bill_a_dollar_more(plant_and_read, world):
    """The rent becomes 251.00: 709.00 is left from its day and 609.00 from the transfer's."""
    planted = plant_and_read("planned_bill", "balance", "paycheck", "cell", "plan", "sheet")
    checking, rent_on = world.checking, world.paydays[5]
    cell = f"cell/{checking}/{rent_on}/row-{world.rent}"
    shown = planted.before[f"{cell}/shows"]
    left = [
        (f"balance/{checking}/{day}", ("710.00", "709.00") if day < world.moves_on
         else ("610.00", "609.00"))
        for day in days_in_range(rent_on, world.last_day + 366 * _DAY)
    ]
    assert planted.moves == {
        **dict(left),
        f"plan/row-{world.rent}/budgeted": ("250.00", "251.00"),
        f"plan/row-{world.rent}/counts": ("250.00", "251.00"),
        f"plan/row-{world.rent}/held": ("-250.00", "-251.00"),
        f"{cell}/says": (
            "December rent: $250.00 -- Projected", "December rent: $251.00 -- Projected"),
        f"{cell}/shows": (shown, f"$251{shown.removeprefix('$250')}"),
        f"paycheck/{checking}/{rent_on}/expense": ("250.00", "251.00"),
        f"paycheck/{checking}/{rent_on}/net": ("-250.00", "-251.00"),
        f"paycheck/{checking}/{rent_on}/balance": ("710.00", "709.00"),
        **{f"paycheck/{checking}/{payday}/balance": ("610.00", "609.00")
           for payday in world.paydays[6:]},
    }
    assert planted.after == planted.must


def test_a_bill_due_while_its_bank_is_closed_is_passed_over(
    plant_and_read, seed_user, world, periods,
):
    """Rent due on a Saturday leaves checking on another day, so its due day says nothing of when.

    The next bill the bank takes on its due day is the one a dollar more: Water, 40.00 becomes
    41.00, and checking holds a dollar less from that day on.
    """
    checking, eighth = world.checking, periods[7].start_date
    db.session.get(Transaction, world.rent).stated_due_date = next(
        day for day in days_in_range(world.paydays[5], world.paydays[6]) if day.weekday() == 5)
    due = bank_day(eighth, before=False)
    water = one_off_row_of(
        periods[7], name="Water", amount="40.00", user_id=world.user_id, account_id=checking,
        scenario_id=seed_user["scenario"].id, due_date=due,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"]["Rent"].id,
    ).id
    db.session.commit()

    planted = plant_and_read("planned_bill", "balance", "paycheck", "cell", "plan", "sheet")

    assert planted.moves[f"plan/row-{water}/budgeted"] == ("40.00", "41.00")
    assert f"plan/row-{world.rent}/budgeted" not in planted.moves
    assert min(name for name in planted.moves if name.startswith("balance/")) == (
        f"balance/{checking}/{due}")
    assert planted.moves[f"balance/{checking}/{due}"] == ("570.00", "569.00")
    assert planted.after == planted.must


def test_a_purchase_on_an_account_the_grid_cannot_show_is_passed_over(
    plant_and_read, read_near, shop,
):
    """Archived, the shop's money is in no figure of ``cash``, and no other purchase has a bank
    file to be held to."""
    db.session.get(Account, shop.account).is_active = False
    db.session.commit()
    read_near(shop.day)
    planted = plant_and_read("purchase_bank_day", *_BY_ITS_DAY)
    assert f"balance/{shop.account}/{shop.day}" in planted.before
    assert planted.must is None


def _read_today():
    """The figure a reading says its own day by, for a case that reads no balance sheet."""
    return {f"sheet/{display_today()}/assets/total": "0.00"}


def _an_envelope(seed_user, period, category, account=None):
    """Plan 150.00 of an envelope in *period*, on checking where no *account* is given."""
    return generate_row_of(make_expense_template(
        db.session, seed_user, amount="150.00", name=f"{category} from {period.start_date}",
        category_key=category, is_envelope=True, account=account,
    ), period)


class TestABalanceTyped:
    """A dollar above what is recorded today, for an account that earns interest."""

    def test_its_recorded_money_is_a_dollar_higher_from_today(self, plant_and_read, world, earner):
        """560.00 becomes 561.00, and the 585.00 it holds from the transfer's day 586.00.

        Every day's close moves so, and what is held at the end of each paycheck and month.
        Checking and savings, read first, earn nothing and are left.
        """
        planted = plant_and_read("typed_balance", "cash", beside=_read_today())
        moves = {}
        for day in days_in_range(display_today(), world.last_day + 366 * _DAY):
            moved = ("585.00", "586.00") if day >= earner.moves_on else ("560.00", "561.00")
            moves[f"cash/{earner.account}/each-day/{day}"] = moved
            ends_a_paycheck = day + _DAY in {*world.paydays, world.last_day + _DAY}
            if ends_a_paycheck:
                moves[f"cash/{earner.account}/paycheck-end/{day}"] = moved
            if ends_a_paycheck or (day + _DAY).day == 1:
                moves[f"cash/{earner.account}/one-day/{day}"] = moved
        assert planted.moves == moves
        assert planted.after == planted.must

    def test_a_reader_that_takes_the_balance_with_growth_is_shown(
        self, plant_and_read, monkeypatch, world, earner,
    ):
        """The dollar earns too there, so by the last day it is more than a dollar."""
        def grown(account, ctx, first, last):
            """Each day's balance, the interest in it."""
            return {day: balance_at.balance_at(account, ctx, day)
                    for day in days_in_range(first, last)}
        monkeypatch.setattr(balance_at, "cash_daily_balance_series", grown)
        planted = plant_and_read("typed_balance", "cash", beside=_read_today())
        by_the_last = f"cash/{earner.account}/each-day/{world.last_day + 366 * _DAY}"
        assert Decimal(planted.after[by_the_last]) > Decimal(planted.must[by_the_last])

    @pytest.mark.parametrize("left", ["no rate", "archived"])
    def test_an_account_that_cannot_show_it_is_left(self, plant_and_read, earner, left):
        """Nothing is typed where the one account that earns has a rate of 0, or is archived."""
        account = db.session.get(Account, earner.account)
        if left == "archived":
            account.is_active = False
        else:
            account.interest_params.apy = Decimal("0")
        db.session.commit()
        assert plant_and_read("typed_balance", "cash", beside=_read_today()).must is None


class TestACard:
    """A card typed as owing nothing on the fourth payday, two weeks or more before today.

    100.00 was spent on it that day out of an open envelope on checking.
    """

    @pytest.fixture(name="charged")
    def _charged(self, seed_user, periods):
        """The card."""
        day = periods[3].start_date
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa", anchor_balance=Decimal("0.00"),
            observed_on=day,
        )
        bought(
            _an_envelope(seed_user, periods[3], "Rent"), Decimal("100.00"), day,
            account=card,
        )
        db.session.commit()
        return card

    @pytest.mark.parametrize("category, in_all", [
        ("Rent", ("100.00", "101.00")), ("Groceries", (None, "1.00")),
    ], ids=["spent in already", "first spent in"])
    def test_a_dollar_spent(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, plant_and_read, charged, seed_user, periods, category, in_all,
    ):
        """1.00 of the sixth paycheck's envelope, beside 100.00: the card owes and lists 101.00.

        It is spent the day the card's balance was typed, not the later one a bank file states.
        That day's month and year held the 100.00 and spend 101.00; the sixth paycheck held
        nothing and spends 1.00.  Where the category had no line it gains one, with its name.  The
        seventh's envelope, and one of the card's own, are left.

        Pylint: ``too-many-arguments`` / ``too-many-positional-arguments`` -- two are the case
        and five the fixtures it is made of.
        """
        day = periods[3].start_date
        _an_envelope(seed_user, periods[5], category, account=charged)
        _an_envelope(seed_user, periods[6], category)
        soonest = _an_envelope(seed_user, periods[5], category)
        seed_import(
            charged, stated="-100.00", effective_on=day + 3 * _DAY, lines=[],
            period=(day - _DAY, day + 3 * _DAY),
        )
        db.session.commit()
        planted = plant_and_read(
            "card_charge", "income", "outstanding", "card", beside=_read_today())
        listed = f"outstanding/{charged.id}"
        spent = f"category-Expense-{seed_user['categories'][category].id}"
        called = {"Rent": "Home: Rent", "Groceries": "Family: Groceries"}[category]
        newly_called = {f"expense/{spent}/called": (None, called)}
        assert planted.moves == {
            f"card/{charged.id}/owed": ("100.00", "101.00"),
            f"{listed}/purchase_count": ("1", "2"),
            f"{listed}/purchase_total": ("100.00", "101.00"),
            f"{listed}/row-{soonest.id}/bought/{day}": (None, "1.00"),
            **{
                f"income/{window}/{figure}": moved
                for window in (f"month-{day:%Y-%m}", f"year-{day:%Y}")
                for figure, moved in {
                    f"expense/{spent}": in_all,
                    "expense/total": ("100.00", "101.00"),
                    "net_income": ("-100.00", "-101.00"),
                    "comprehensive_income": ("-100.00", "-101.00"),
                    **(newly_called if in_all[0] is None else {}),
                }.items()
            },
            **{
                f"income/paycheck-{periods[5].start_date}/{figure}": moved
                for figure, moved in {
                    f"expense/{spent}": (None, "1.00"),
                    "expense/total": ("0.00", "1.00"),
                    "net_income": ("0.00", "-1.00"),
                    "comprehensive_income": ("0.00", "-1.00"),
                    **newly_called,
                }.items()
            },
        }
        assert planted.after == planted.must

    def test_a_dollar_spent_on_a_card_with_terms_leaves_its_page_out(
        self, plant_and_read, charged, seed_user, periods,
    ):
        """Its statement and its path follow from the terms: the limit speaks for them."""
        _an_envelope(seed_user, periods[5], "Rent")
        set_terms(charged.id, seed_user["user"].id, TERMS_FROM, card_terms(due_day=27, days=22))
        db.session.commit()
        planted = plant_and_read(
            "card_charge", "income", "outstanding", "card", beside=_read_today())
        assert {name.partition("/")[0] for name in planted.must} == {
            "owner", "income", "outstanding"}
        assert planted.after == planted.must

    @pytest.mark.parametrize("limits", [
        {TERMS_FROM: "500.00"}, {None: "500.00"},
        {None: "400.00", TERMS_FROM: "500.00"}, {None: "500.00", CALENDAR_DATE_MAX: "400.00"},
    ], ids=["terms from a day", "starting terms", "changed since", "to change later"])
    def test_a_limit_a_dollar_more(self, plant_and_read, charged, seed_user, limits):
        """100.00 of 500.00 is 20.00%; of 501.00 it is 19.96%, with 401.00 left.

        The 500.00 is the limit in force, whether its terms say the day they began or are the
        ones the card started with, which say none.
        """
        for begin, limit in limits.items():
            set_terms(charged.id, seed_user["user"].id, begin, {
                **card_terms(due_day=27, days=22), "credit_limit": Decimal(limit),
            })
        db.session.commit()
        planted = plant_and_read("card_limit", "card")
        used = f"card/{charged.id}/credit_used"
        assert planted.moves == {
            f"{used}/limit": ("500.00", "501.00"), f"{used}/left": ("400.00", "401.00"),
            f"{used}/percent": ("20.00", "19.96"),
        }
        assert planted.after == planted.must

    def test_a_limit_stated_where_the_terms_left_it_out(self, plant_and_read, charged, seed_user):
        """100.00 of the 1,000.00 is 10.00%, with 900.00 left."""
        set_terms(charged.id, seed_user["user"].id, TERMS_FROM, card_terms(due_day=27, days=22))
        db.session.commit()
        planted = plant_and_read("card_limit", "card")
        used = f"card/{charged.id}/credit_used"
        assert planted.moves == {
            used: ("None", None), f"{used}/limit": (None, "1000.00"),
            f"{used}/owed": (None, "100.00"), f"{used}/left": (None, "900.00"),
            f"{used}/percent": (None, "10.00"),
        }
        assert planted.after == planted.must

    @pytest.mark.usefixtures("charged")
    def test_a_card_with_no_terms_has_no_limit_to_change(self, plant_and_read):
        """The module says it cannot be planted, and nothing is read for it."""
        assert plant_and_read("card_limit", "card").must is None


def test_the_last_payment_of_a_loan_a_cent_more(plant_and_read, records):
    """The second payment of the installment, all principal, is the last one made."""
    planted = plant_and_read("loan_payment", "loan")
    paid = f"loan/{records.car_loan}/{records.installment}/2"
    assert planted.moves == {
        f"{paid}/cash": ("100.00", "100.01"), f"{paid}/principal": ("100.00", "100.01"),
    }
    assert planted.after == planted.must


def _payment_of(records, amount):
    """The one payment on the car loan that moved *amount*."""
    return db.session.query(Transfer).join(Transfer.event).join(FinancialEvent.shares).filter(
        Transfer.to_account_id == records.car_loan, EventShare.amount == Decimal(amount),
    ).one()


def test_the_last_of_two_payments_due_on_one_day_is_the_later_made(
    seed_user, plant_and_read, records,
):
    """A third payment of the installment, 50.00 that left a day before the others, is its last."""
    second = _payment_of(records, "100.00")
    create_settled_transfer(
        seed_user, second.from_account, second.to_account, second.pay_period,
        amount=Decimal("50.00"), settled_on=records.installment - _DAY,
        due_date=records.installment,
    )
    db.session.commit()

    planted = plant_and_read("loan_payment", "loan")

    paid = f"loan/{records.car_loan}/{records.installment}/3"
    assert planted.moves == {
        f"{paid}/cash": ("50.00", "50.01"), f"{paid}/principal": ("50.00", "50.01"),
    }
    assert planted.after == planted.must


def _match_to_one_line(records, line, *payments):
    """Match the car loan's *payments*, each by its amount, to one line of savings' bank file.

    One alone takes the line's amount where that is another.
    """
    day = records.installment
    paid = [_payment_of(records, amount) for amount in payments]
    savings = db.session.get(Account, paid[0].from_account_id)
    seed_import(savings, lines=[(day, line)], period=(day - _DAY, day + _DAY))
    db.session.flush()
    beyond = Decimal(line) + sum(map(Decimal, payments))
    matched(
        BankStatementLine.query.filter_by(account_id=savings.id).one(),
        *(event_of(payment) for payment in paid),
        difference=None if beyond == 0 else beyond,
    )
    db.session.commit()


@pytest.mark.parametrize("line, held, more", [
    ("-100.00", "100.00", "100.01"), ("-101.00", "101.00", "101.01"),
], ids=["as entered", "another amount"])
def test_the_last_payment_matched_to_a_line_a_cent_more(
    plant_and_read, records, line, held, more,
):
    """What the bank says left savings is what was paid, though 100.00 was entered."""
    _match_to_one_line(records, line, "100.00")

    planted = plant_and_read("loan_payment", "loan")

    paid = f"loan/{records.car_loan}/{records.installment}/2"
    assert planted.moves == {f"{paid}/cash": (held, more), f"{paid}/principal": (held, more)}
    assert planted.after == planted.must


def test_a_last_payment_that_shares_its_line_is_passed_over(plant_and_read, records):
    """One line of 600.00 paid both, so a cent more of it could be the other's."""
    _match_to_one_line(records, "-600.00", "500.00", "100.00")

    planted = plant_and_read("loan_payment", "loan")

    assert f"loan/{records.car_loan}/{records.installment}/2/cash" in planted.before
    assert planted.must is None


def _asked_alone(control, figures):
    """What *control* says *figures* become, asked of this database, its change then undone."""
    url = db.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(url) as records:
        becomes = control.planted(figures, records)
        records.rollback()
    return becomes


class TestAPaidPlan:
    """What the spending report says of a bill planned at 50.00 that cost 60.00."""

    @pytest.fixture(name="repair")
    def _repair(self, seed_user, periods):
        """The bill, paid on the second payday."""
        repair = create_settled_cash_transaction(
            seed_user, periods[1], Decimal("50.00"), settled_amount=Decimal("60.00"),
            name="Repair", category=seed_user["categories"]["Rent"],
            settled_on=periods[1].start_date,
        )
        db.session.commit()
        return repair.id

    def test_planned_a_dollar_further_from_its_cost(
        self, plant_and_read, read_near, repair, periods,
    ):
        """49.00 planned, so 11.00 over, in its paycheck, its month and its year."""
        day = periods[1].start_date
        read_near(day)
        assert (planted := plant_and_read("paid_estimate", "spending")).moves == {
            f"spending/{window}/surprises/{figure}": moved
            for window in (f"paycheck-{day}", f"month-{day:%Y-%m}", f"year-{day:%Y}")
            for figure, moved in {
                f"row-{repair}/estimated": ("50.00", "49.00"),
                f"row-{repair}/delta": ("10.00", "11.00"), "net": ("10.00", "11.00"),
            }.items()
        }
        assert planted.after == planted.must

    @pytest.mark.parametrize("fewest, moves", [("11.50", True), ("11.00", False)], ids=[
        "it stays out of its year's few", "it would enter them"])
    def test_a_row_its_year_does_not_list(self, repair, fewest, moves):
        """Its year adds the dollar and lists it no more than before, or it is passed over."""
        month, year = "spending/month-2026-03/surprises", "spending/year-2026/surprises"
        figures = {
            f"{month}/row-{repair}/estimated": "50.00", f"{month}/row-{repair}/delta": "10.00",
            f"{month}/net": "10.00", f"{year}/row-0/delta": f"-{fewest}",
            f"{year}/net": "-1.50",
        }
        assert _asked_alone(paid_estimate, figures) == ({
            **figures, f"{month}/row-{repair}/estimated": "49.00",
            f"{month}/row-{repair}/delta": "11.00", f"{month}/net": "11.00",
            f"{year}/net": "-0.50",
        } if moves else None)


def test_an_earlier_pay_stub_s_gross_a_dollar_more(
    plant_and_read, monkeypatch, seed_user, seed_periods_today,
):
    """Its own page says 5,770.24 for 5,769.24; the later stub's and the year's tax do not move."""
    profile, _ = build_pay_stub_world(seed_user)
    taxes = {kind: "10.00" for kind in WithholdingKindEnum}
    year = seed_periods_today[0].start_date.year
    earlier, later = (
        add_test_pay_stub(profile, date(year, 1, day), "2884.62", taxes) for day in (2, 16))
    record_test_pay_stub_year_to_date(earlier, "5769.24", {kind: "20.00" for kind in taxes})
    record_test_pay_stub_year_to_date(later, "8653.86", {kind: "30.00" for kind in taxes})
    db.session.commit()
    every_page = pages.addresses
    monkeypatch.setattr(pages, "addresses", lambda app, ctx: [
        address for address in every_page(app, ctx)
        if re.match(r"/salary/stubs/|/analytics/taxes", address.url)
    ])
    planted = plant_and_read("pay_stub", "page")
    page = f"page/salary/stubs/{earlier.id}"
    assert set(planted.moves) == {page}
    said, says = (value.split(", ") for value in planted.moves[page])
    assert [(old, new) for old, new in zip(said, says, strict=True) if old != new] == [
        ("5769.24", "5770.24")]
    assert planted.after == planted.must
    assert len([name for name in planted.after if name.startswith("page/")]) > 2


@pytest.mark.parametrize("years_to_date, plants", [
    (("560.00", None), False), (("560.00", "840.00"), True),
    ((None, "840.00"), True), ((None, None), True),
])
def test_an_earlier_pay_stub_the_year_is_worked_from_is_left_alone(
    seed_user, seed_periods, years_to_date, plants,
):
    """Its gross moves the year's tax too where the later stub lacks a deduction's year to date.

    Two stubs of one January, each printing Health's 280.00 and holding its year to date or not.
    Asked of the control alone, on a reading holding the two pages' grosses.
    """
    profile, lines = build_pay_stub_world(seed_user)
    taxes = {kind: "10.00" for kind in WithholdingKindEnum}
    figures = {}
    for period, gross, ytd in zip(seed_periods[1:3], ("5769.24", "8653.86"), years_to_date):
        stub = add_test_pay_stub(
            profile, period.start_date, "2884.62", taxes, [(lines["health"], "280.00")])
        record_test_pay_stub_year_to_date(
            stub, gross, {kind: "30.00" for kind in taxes},
            {lines["health"]: ytd} if ytd is not None else {})
        figures[f"page/salary/stubs/{stub.id}"] = gross
    db.session.commit()
    assert _asked_alone(pay_stub, figures) == (
        {**figures, next(iter(figures)): "5770.24"} if plants else None)


def test_all_that_happened_is_renumbered_in_its_order(plant_and_read, records, seed_user):
    """No event, side or share keeps its id, and in the order of the new ones each is the one it
    was.

    The bank's 30.00 is matched to the water it paid, and names that payment still.
    """
    scope = a_scope(seed_user, db.session.get(Account, records.bills))
    accept_match(a_submission(
        scope,
        line=db.session.query(BankStatementLine).filter_by(
            account_id=records.bills, amount=Decimal("-30.00")).one(),
        transactions=[db.session.query(Transaction).filter_by(name="Water").one()],
    ), scope, filed_at_import=False)
    db.session.commit()

    def held():
        """Every event, side and share by id, with what each says beside its event."""
        db.session.rollback()
        return [
            [tuple(row) for row in db.session.query(kind.id, *said).order_by(kind.id)]
            for kind, said in (
                (FinancialEvent, (
                    FinancialEvent.transfer_id, FinancialEvent.description,
                    FinancialEvent.version_id,
                )),
                (EventSide, (EventSide.side_end, EventSide.account_id)),
                (EventShare, (EventShare.transaction_id, EventShare.owner_id)),
            )
        ]

    def paid_by_each_match():
        """The plan each match pays, by the share that takes the rest of its line."""
        return db.session.query(StatementMatch.id, EventShare.transaction_id).join(
            EventShare, EventShare.id == StatementMatch.rest_share_id,
        ).join(EventSide, EventSide.match_id == StatementMatch.id).filter(
            EventSide.event_id == EventShare.event_id,
        ).all()
    before, named = held(), paid_by_each_match()
    plant_and_read("loan_payment", "loan")
    after = held()
    assert len(named) == 1 and paid_by_each_match() == named
    assert records.car_loan
    for was, now in zip(before, after, strict=True):
        assert len(was) > 5
        assert [row[1:] for row in now] == [row[1:] for row in was]
        assert min(row[0] for row in now) > max(row[0] for row in was)
