"""The figure reader's families of what is said: past days, the bank's list, cards and pages.

Each runs on seeded data here, as ``test_the_figure_reader.py`` says, and each expected amount is
worked by hand from the test's own facts or from :class:`tests.test_figures._world.World`.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import count, groupby
from operator import attrgetter
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask
from flask import request as the_request
from werkzeug.datastructures import ImmutableMultiDict

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.services.balance_at import BalanceContext
from app.services.card_terms import set_terms
from app.services.one_off import place_row_of
from app.services.statement_import import last_import_page
from app.utils.dates import days_in_range, display_today
from tests._card_charges import plan_charge, post_charge
from tests._card_payments import due_date_payment, payday_payoff
from tests._card_terms import TERMS_FROM, a_visa, a_visa_with_no_terms, card_terms
from tests._cards import add_card
from tests._events import bought
from tests._kept_forecasts import write_down
from tests._statement_rows import seed_import
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    create_account_via_service,
    create_settled_cash_transaction,
    derived_span,
    enable_mfa,
    freeze_today,
    generate_row_of,
    make_expense_template,
    make_salary_profile,
    one_off_row_of,
    row_to_place,
)
from tests._typed_balances import true_up_card
from tests.figures import pages
from tests.figures.addresses import LEFT_OUT, WINDOWS, Address, addresses
from tests.figures.families import FAMILIES, read_figures
from tests.figures.names import NothingMeasured, figure_name
from tests.figures.page import parsed
from tests.test_figures._world import family

_DAY = timedelta(days=1)
#: How many cases share the pages of one owner, so that none nears the suite's time limit.
_SHARES = 3


@pytest.fixture(name="read")
def _read(app):
    """Read one family of the owner's figures, by the rest of their names."""
    return lambda word: family(read_figures(app, {word: FAMILIES[word]}), word)


@dataclass(frozen=True)
class _Errands:
    """A checking account of 300.00 opened on the first payday, and what is planned on it.

    Attributes:
        account: The account.
        owner: The ``seed_user`` fixture's dict.
        paychecks: The ten saved paychecks.
    """

    account: Account
    owner: dict
    paychecks: list

    def bill(self, paycheck, amount, due):
        """Plan a bill in a paycheck, by its place, that is due on *due* and never marked paid."""
        return one_off_row_of(
            self.paychecks[paycheck], name="Plumber", amount=amount,
            user_id=self.owner["user"].id, account_id=self.account.id,
            scenario_id=self.owner["scenario"].id, due_date=due,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=self.owner["categories"]["Rent"].id,
        )

    def envelope(self, paycheck, amount, purchases):
        """Plan an envelope in a paycheck, with a purchase of each amount on its day."""
        row = generate_row_of(make_expense_template(
            db.session, self.owner, amount=amount, name="Food", category_key="Groceries",
            is_envelope=True, account=self.account,
        ), self.paychecks[paycheck])
        for spent, day in purchases:
            bought(row, Decimal(spent), day)
        return row


@pytest.fixture(name="errands")
def _errands(seed_user, periods, world):
    """The errands account, which nothing has moved on."""
    account = create_account_via_service(
        seed_user, db.session, "Checking", "Errands", Decimal("300.00"),
        observed_on=world.paydays[0],
    )
    return _Errands(account=account, owner=seed_user, paychecks=periods)


class TestPastDays:
    """``past/<account>/<day>/<which>``."""

    def test_a_bill_nobody_marked_as_each_day_saw_it(self, read, world, errands):
        """75.00 due three days into the third paycheck: 300.00 before it, 225.00 after.

        A day before it is due has it ahead, on its day.  A day after it has it late, and so
        landing the next day, where today's reading has it landing tomorrow.
        """
        due = world.paydays[2] + 3 * _DAY
        errands.bill(2, "75.00", due)
        db.session.commit()

        past = read("past")

        which = ("next-day", "paycheck-end", "today", "last-saved")
        assert {
            on: [past[f"{errands.account.id}/{on}/{word}"] for word in which]
            for on in (world.paydays[1], world.paydays[2], due - _DAY, due + 2 * _DAY)
        } == {
            world.paydays[1]: ["300.00", "300.00", "225.00", "225.00"],
            world.paydays[2]: ["300.00", "225.00", "225.00", "225.00"],
            due - _DAY: ["225.00", "225.00", "225.00", "225.00"],
            due + 2 * _DAY: ["225.00", "225.00", "225.00", "225.00"],
        }
        assert read("balance")[f"{errands.account.id}/{display_today()}"] == "300.00"

    def test_every_account_is_asked_on_every_past_day(self, read, world):
        """All four accounts, from the first payday to yesterday."""
        assert {name.rpartition("/")[0] for name in read("past")} == {
            f"{account}/{day}"
            for account in (world.checking, world.savings, world.archived, world.loan)
            for day in days_in_range(world.paydays[0], display_today() - _DAY)
        }


class TestNotAtTheBank:
    """``outstanding/<account>/...``."""

    def test_the_list_against_the_last_balance_typed(self, read, world, errands):
        """Three purchases and a bill, none seen by the bank when 300.00 is typed again.

        12.50 twice on one day and 8.00 on the next are 33.00.  Ticking their envelope itself
        would close it at that, so the payments are its 33.00 and the bill's 75.00: 108.00.
        """
        first = world.paydays[2] + _DAY
        food = errands.envelope(2, "100.00", [
            ("12.50", first), ("8.00", first + _DAY), ("12.50", first),
        ])
        bill = errands.bill(2, "75.00", world.paydays[2])
        typed_on = first + 3 * _DAY
        append_balance_assertion(
            db.session, errands.account, Decimal("300.00"),
            datetime(typed_on.year, typed_on.month, typed_on.day, 18, tzinfo=timezone.utc),
        )
        db.session.commit()

        listed = {
            name.partition("/")[2]: value for name, value in read("outstanding").items()
            if name.startswith(f"{errands.account.id}/")
        }

        assert listed == {
            "purchase_count": "3", "purchase_total": "33.00",
            "settles/PAYMENT/count": "2", "settles/PAYMENT/total": "108.00",
            f"row-{food.id}/bought/{first}": "12.50, 12.50",
            f"row-{food.id}/bought/{first + _DAY}": "8.00",
            **{
                f"row-{row.id}/settle/{figure}": value
                for row, amount, kind, typed in (
                    (food, "33.00", "ENVELOPE", "False"),
                    (bill, "75.00", "BILL", "True"),
                )
                for figure, value in {
                    "attributed_on": str(world.paydays[2]), "amount": amount,
                    "cash_amount": "None", "is_correctable": typed, "is_income": "False",
                    "kind": kind,
                }.items()
            },
        }

    def test_an_account_with_no_such_list_has_none(self, read, world):
        """A loan is not reconciled; every other account is, an archived one too."""
        assert {name.partition("/")[0] for name in read("outstanding")} == {
            str(account) for account in (world.checking, world.savings, world.archived)
        }


class TestCards:
    """``card/<account>/...``, in January 2026.

    Paydays are every 14 days from Jan 2.  The card falls due on the 27th and closes 22 days
    before, on the 5th, the last day of its cycle.  Its minimum is 2% of the balance and at least
    25.00.
    """

    def test_every_figure_of_its_page(self, read, monkeypatch, seed_user, seed_periods):
        """On Jan 8: 800.00 bought Jan 3, 40.00 posted Jan 6, 100.00 and 20.00 for Jan 12.

        So 800.00 is owed, then 840.00, then 960.00, which the payday of Jan 16 pays.  The
        statement of Jan 5 holds the 800.00, the path starts on that day, and the open cycle on
        the next.  The statement's 2% is 16.00, so its minimum is 25.00.  The 960.00 is paid by
        its due date, which leaves nothing: not of the statement, nor for a payment after it to
        pay.
        """
        freeze_today(monkeypatch, date(2026, 1, 8))
        card = a_visa(seed_user)
        for amount, day in (("800.00", 3), ("100.00", 12), ("20.00", 12)):
            plan_charge(seed_user, card, seed_periods[0], amount, date(2026, 1, day))
        post_charge(seed_user, card, seed_periods[0], "40.00", date(2026, 1, 6))
        payday_payoff(seed_user, card)

        said = {name.partition("/")[2]: value for name, value in read("card").items()}

        owes = {
            name.removeprefix("owes/"): said.pop(name)
            for name in list(said) if name.startswith("owes/")
        }
        assert owes == {
            f"2026-01-{day:02}": amount for days, amount in (
                (range(5, 6), "800.00"), (range(6, 12), "840.00"), (range(12, 16), "960.00"),
                (range(16, 28), "0.00"),
            ) for day in days
        }
        assert said == {
            "owed": "960.00", "owed_on": "2026-01-15",
            "unexplained": "None", "went_down": "None",
            "pays_it/dated_on": "2026-01-16", "pays_it/amount": "960.00",
            "pays_it/leaves": "Checking", "pays_it/on_paydays": "True",
            "latest/closes": "2026-01-05", "latest/due_on": "2026-01-27",
            "latest/balance": "800.00", "latest/minimum": "25.00",
            "latest/paid_with/payments": "960.00", "latest/paid_with/credits": "0.00",
            "latest/paid_with/next_payment": "None", "latest/lowered_by_true_ups": "None",
            **{
                f"latest/{left}/{mode}": "0.00" for left in ("still_to_pay", "left_by_due_date")
                for mode in ("CARD_BALANCE", "STATEMENT_BALANCE", "MINIMUM_PAYMENT")
            },
            "due_date_passed": "False", "credit_used": "None",
            "cycle/opens": "2026-01-06", "cycle/closes": "2026-02-05",
            "charged/2026-01-06/recorded": "40.00",
            "charged/2026-01-12/planned": "20.00, 100.00",
            "closes": "2026-01-05", "due_dates": "2026-01-27",
        }

    def test_a_payment_already_off_what_it_owes(
        self, read, monkeypatch, seed_user, seed_periods,
    ):
        """On Jan 18: 800.00 bought Jan 3 and 100.00 Jan 12, each statement paid when due.

        The paycheck ends Jan 29, so the 800.00 of Jan 27 is off the 100.00 owed then, and
        Feb 27 pays that.
        """
        freeze_today(monkeypatch, date(2026, 1, 18))
        card = a_visa(seed_user)
        for amount, day in (("800.00", 3), ("100.00", 12)):
            plan_charge(seed_user, card, seed_periods[0], amount, date(2026, 1, day))
        due_date_payment(seed_user, card)
        said = {
            "owed": "100.00", "owed_on": "2026-01-29",
            "taken_off/2026-01-27/amount": "800.00", "taken_off/2026-01-27/leaves": "Checking",
            "taken_off/2026-01-27/on_paydays": "False",
            "pays_it/dated_on": "2026-02-27", "pays_it/amount": "100.00",
        }
        page = read("card")
        assert {name: page[f"{card.id}/{name}"] for name in said} == said

    def test_a_card_with_no_terms(self, read, monkeypatch, seed_user, seed_periods):
        """What it owes at the end of the paycheck, and no statement."""
        freeze_today(monkeypatch, date(2026, 1, 8))
        card = a_visa_with_no_terms(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        assert read("card") == {
            f"{card.id}/{figure}": value for figure, value in {
                "owed": "800.00", "owed_on": "2026-01-15", "pays_it": "None",
                "unexplained": "None", "went_down": "None", "statement": "None",
            }.items()
        }

    def test_what_a_typed_balance_leaves_unexplained(
        self, read, monkeypatch, seed_user, seed_periods,
    ):
        """800.00 bought Jan 3, 300.00 typed for Jan 17: 500.00 lower, and Jan 16's payoff asks."""
        freeze_today(monkeypatch, date(2026, 1, 18))
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        payday_payoff(seed_user, card)
        true_up_card(card, "300.00", date(2026, 1, 17))

        page = read("card")

        assert {
            name.partition("/unexplained/")[2]: value for name, value in page.items()
            if "/unexplained/" in name
        } == {"by": "500.00", "on": "2026-01-17", "asks/2026-01-16": "500.00"}
        assert page[f"{card.id}/went_down"] == "None", "one thing is said of it, not two"

    def test_what_went_down_with_no_payment_to_ask_about(
        self, read, monkeypatch, seed_user, seed_periods,
    ):
        """800.00 bought Jan 3 and 300.00 typed for Jan 17: 500.00 lower since the Jan 5 close."""
        freeze_today(monkeypatch, date(2026, 1, 18))
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        true_up_card(card, "300.00", date(2026, 1, 17))

        page = read("card")

        assert page[f"{card.id}/unexplained"] == "None"
        assert {
            name.partition("/went_down/")[2]: value for name, value in page.items()
            if "/went_down/" in name
        } == {"by": "500.00", "on": "2026-01-17"}


class TestPages:
    """``page/<path>/<window>`` and ``page/<path>/opens-on``."""

    @pytest.fixture(name="ask_a_share", params=range(_SHARES))
    def _ask_a_share(self, app, request, monkeypatch):
        """Have the family read one share of an owner's pages, each in all its windows."""
        def ask(user_id):
            """The name of every address of theirs, of each in this case's share, and of each
            that is a page in one of its windows."""
            every = addresses(app, BalanceContext.build(user_id))
            whole = [list(asked) for _, asked in groupby(every, key=attrgetter("page"))]
            share = [address for asked in whole[request.param::_SHARES] for address in asked]
            monkeypatch.setattr(pages, "addresses", lambda _app, _ctx: share)
            windows = [address for address in every if address.window]
            return tuple({figure_name(*address.name) for address in asked}
                         for asked in (every, share, windows))
        return ask

    def test_what_the_pages_say(
        self, read, world, seed_user, seed_companion, ask_a_share,
    ):
        """The amounts of the plainest pages, in order, and what an answer without any reads.

        Over the shares every page is read, each once, and each is a figure; so is what each with
        windows opens on, but for one that opens as no page.

        A cell says its amount aloud, on a hover and in its text; a form holds it in its box and
        in what it was drawn with.  Checking's records hold 960.00, 960.00 more than the 0.00
        typed.  A loan has no such page, and no plan is shared with the companion.
        """
        companion = seed_companion["user"].id
        job, terms = make_salary_profile(seed_user, db.session).id, _add_terms(seed_user)
        write_down(seed_user, world.paydays[1] + _DAY)
        enable_mfa(db.session, companion)
        said = {
            f"transactions/row-{world.groceries}/cell": "40.00, 40.00, 40.00",
            f"transactions/row-{world.rent}/quick-edit": "250.00, 250.00",
            f"transfers/cell/transfer-{world.transfer}": "100.00, 100.00",
            f"accounts/{world.savings}/anchor-form": "500.00",
            f"accounts/{world.checking}/anchor-difference/typed-0.00": "960.00, 0.00, -960.00",
            f"accounts/{world.loan}/details": "answered 404",
            f"companion/period/{world.paydays[1]}/as-{companion}": "no amount",
        }
        db.session.commit()
        named, share, windows = ask_a_share(world.user_id)
        assert terms | said.keys() <= named
        _the_windows_are_all_there(named, world, job)
        page = read("page")
        assert page.keys() - share == {
            f"{name}/opens-on" for name in {name.rpartition("/")[0] for name in windows & share}
            if not page[name].startswith("answered")}
        assert page.keys() >= share
        assert {name: page[name] for name in said if name in page} == {
            name: amounts for name, amounts in said.items() if name in page}
        assert not any(page.get(name, "").startswith("answered") for name in terms)

    @pytest.fixture(name="read_only")
    def _read_only(self, app, read, monkeypatch, world):
        """Read the pages at some paths alone, each as it opens and in its windows."""
        def only(*paths):
            """Their figures.  Each token is a new one, as it is where the clock moves on."""
            asked = [
                address for address in addresses(app, BalanceContext.build(world.user_id))
                if address.url.partition("?")[0].strip("/") in paths
            ]
            monkeypatch.setattr(pages, "addresses", lambda _app, _ctx: asked)
            tokens = count()
            monkeypatch.setattr(
                "flask_wtf.csrf.generate_csrf", lambda: f"token-{next(tokens)}")
            return read("page")
        return only

    def test_the_window_each_page_opens_on(self, read_only, seed_user, world):
        """Today is in the fifth paycheck.  Spending opens on the last month that is over, and
        every other page on the window today is in, its first list or its first section.
        Reconcile opens on what was answered since the last import, which no window asks for.

        Each names that window alone, though nothing is spent or earned in most of them, so many
        say the same amounts.  The grid is asked for in the whole schedule, which it never opens
        on; a page that needs a day answers none without it.  How close opens on the last paycheck
        over, of those since its forecast was written.
        """
        write_down(seed_user, world.paydays[1] + _DAY)
        job = make_salary_profile(seed_user, db.session).id
        db.session.commit()
        today, now = display_today(), f"paycheck-{world.paydays[4]}"
        bank = f"accounts/{world.checking}/statements"
        opens_on = {
            "analytics/balance-sheet": str(today),
            "analytics/calendar": f"month-{today:%Y-%m}",
            "analytics/how-close": f"paycheck-{world.paydays[3]}",
            "analytics/income-statement": now,
            "analytics/spending": f"month-{today.replace(day=1) - _DAY:%Y-%m}",
            "analytics/taxes": f"year-{today:%Y}",
            "salary": f"job-{job}-{now}",
            "settings": "general",
            bank: "page-1",
            f"{bank}/reconcile": "none of its windows",
            "grid": "none of its windows",
        }
        page = read_only(*opens_on, f"{bank}/lines")
        assert {
            name.removesuffix("/opens-on"): window
            for name, window in page.items() if name.endswith("/opens-on")
        } == opens_on
        assert page[f"{bank}/lines"] == "answered 404"

    def test_a_sheet_whose_own_today_is_a_day_early(self, read_only, monkeypatch):
        """Asked for today it answers with the day before, so it is the same page on both."""
        yesterday, today = display_today() - _DAY, display_today()
        monkeypatch.setattr("app.routes.analytics.display_today", lambda: yesterday)
        page = read_only("analytics/balance-sheet")
        assert page["analytics/balance-sheet/opens-on"] == f"{yesterday}, {today}"

    def test_a_warning_waiting_for_the_next_page_is_not_on_it(self, read_only, world):
        """Checking has no page of a property: it is answered with a warning, drawn on the next
        whole page the browser asks for, which is here the one of its bank files."""
        account = f"accounts/{world.checking}"
        page = read_only(f"{account}/property", f"{account}/statements")
        assert list(page)[:2] == [f"{account}/property", f"{account}/statements"]
        assert page[f"{account}/property"] == "answered 302"
        assert page[f"{account}/statements/opens-on"] == "page-1"

    @pytest.fixture(name="read_opening_as")
    def _read_opening_as(self, app, read, read_only, monkeypatch):
        """Read one page as it is, then with the app opening it on another window."""
        def opening_as(path, window):
            """The two readings: *window* is the query the page then opens as if asked."""
            endpoint, _ = app.url_map.bind("localhost").match(f"/{path}")
            view, before = app.view_functions[endpoint], read_only(path)

            def opens_wrongly():
                """Answer as the app does, but for a request that chooses nothing."""
                if not the_request.args:
                    the_request.args = ImmutableMultiDict(window)
                return view()
            monkeypatch.setitem(app.view_functions, endpoint, opens_wrongly)
            return before, read("page")
        return opening_as

    def test_a_balance_sheet_that_opens_on_yesterday(self, read_opening_as):
        """Nothing is entered for today, as is usual, so its amounts are yesterday's: the window
        it opened on is all that moves."""
        today, path = display_today(), "analytics/balance-sheet"

        before, after = read_opening_as(path, {"as_of": str(today - _DAY)})

        assert before[f"{path}/{today}"] == before[f"{path}/{today - _DAY}"]
        assert {name: (before[name], after[name]) for name in before | after
                if before.get(name) != after.get(name)} == {
            f"{path}/opens-on": (str(today), str(today - _DAY))}

    def test_a_grid_that_opens_one_paycheck_late(self, read_opening_as, seed_user, periods):
        """5.00 is paid today, which a grid that starts at the next paycheck lacks: the page as
        it opens moves, and the same page in each of its windows does not."""
        create_settled_cash_transaction(
            seed_user, periods[4], Decimal("5.00"), name="Today's lunch",
            category=seed_user["categories"]["Groceries"], settled_on=display_today(),
        )
        db.session.commit()

        before, after = read_opening_as("grid", {"offset": "1"})

        assert before.keys() == after.keys() and len(after) > 1
        assert [name for name in after if after[name] != before[name]] == ["grid"]


def _add_terms(seed_user):
    """Give the owner a card, its terms stated twice, and return the pages that edit them."""
    card = add_card(seed_user).id
    for begin in (None, TERMS_FROM):
        set_terms(card, seed_user["user"].id, begin, card_terms(due_day=27, days=22))
    return {f"accounts/{card}/card/terms/{begin}/edit" for begin in ("starting", TERMS_FROM)}


def _the_windows_are_all_there(named, world, job):
    """Each page that shows one window at a time is asked for as it opens and in every one."""
    days = days_in_range(world.paydays[0], world.last_day)
    months = {f"month-{day:%Y-%m}" for day in days}
    years = {f"year-{day:%Y}" for day in days}
    paychecks = {f"paycheck-{payday}" for payday in world.paydays}
    come = {str(payday) for payday in world.paydays[:5]}
    lists = f"accounts/{world.checking}/statements"
    for path, windows in {
        "grid": {f"on-{account}" for account in (world.checking, world.savings)},
        "analytics/calendar": months | years,
        "analytics/income-statement": paychecks | months | years,
        "analytics/spending": months,
        "analytics/taxes": years,
        "analytics/how-close": {f"paycheck-{payday}" for payday in world.paydays[1:4]},
        "analytics/balance-sheet": {
            *come, str(display_today() - _DAY), str(display_today())},
        f"{lists}/lines": come,
        f"{lists}/agreement/day": come,
        f"{lists}/reconcile": {"everything", "skipped"},
        lists: {"page-1"},
        "salary": {f"job-{job}-{paycheck}" for paycheck in paychecks},
        "settings": {"general", "pay-periods", "tax"},
    }.items():
        assert {
            name.rpartition("/")[2] for name in named if name.rpartition("/")[0] == path
        } >= windows, path
        assert path in named


class TestWhichPages:
    """The app's own routes, each filled or left out for a reason."""

    @pytest.fixture(name="asked")
    def _asked(self, app, seed_user):
        """Read every address of the owner's, by its name."""
        def asked():
            """Each one's url."""
            return {
                "/".join(str(part) for part in address.name): address.url
                for address in addresses(app, BalanceContext.build(seed_user["user"].id))
            }
        return asked

    def test_a_route_nobody_said_how_to_fill_ends_the_run(self, world):
        """A page a later step adds is not passed over."""
        app = Flask("bare")
        app.add_url_rule("/things/<int:thing_id>", "things.show", lambda thing_id: "")
        with pytest.raises(NothingMeasured, match="how to fill /things/<int:thing_id>"):
            addresses(app, BalanceContext.build(world.user_id))

    def test_every_route_named_is_one_the_app_has(self, app):
        """A route left out, or given windows, that is gone would be a reason for nothing."""
        routes = {rule.rule for rule in app.url_map.iter_rules() if "GET" in rule.methods}
        assert LEFT_OUT.keys() | WINDOWS.keys() <= routes
        assert not LEFT_OUT.keys() & WINDOWS.keys()

    def test_every_page_with_windows_is_asked_for_as_it_opens_too(
        self, app, asked, seed_user, world,
    ):
        """Beside each window of a page is the page with nothing chosen, called by its path alone.

        Every route that has windows is among them.
        """
        make_salary_profile(seed_user, db.session)
        write_down(seed_user, world.paydays[1] + _DAY)
        url = asked()
        chosen = {name: asks.partition("?")[0] for name, asks in url.items() if "?" in asks}
        assert {name: url.get(name.rpartition("/")[0]) for name in chosen} == chosen
        routes = app.url_map.bind("localhost")
        assert {
            routes.match(path, return_rule=True)[0].rule for path in chosen.values()
        } == WINDOWS.keys()

    def test_a_page_of_one_day_is_read_on_a_payday_that_is_today(self, asked, monkeypatch, world):
        """The fifth payday is today, so five have come, and today is asked for once.

        The balance sheet is asked for on the day before too, and its days in their order, which
        is that of the windows it is said to open on.
        """
        freeze_today(monkeypatch, world.paydays[4])
        come, lines = [str(payday) for payday in world.paydays[:5]], (
            f"accounts/{world.checking}/statements/lines")
        asks = [name.rpartition("/")[::2] for name in asked()]
        assert [day for path, day in asks if path == lines] == come
        assert [day for path, day in asks if path == "analytics/balance-sheet"] == [
            *come[:4], str(world.paydays[4] - _DAY), come[4]]

    def test_a_list_of_what_a_cell_holds_is_asked_where_it_holds_several(
        self, asked, seed_user, seed_periods_today,
    ):
        """Kobo is bought twice in the first paycheck, and once in the second: one list."""
        first = add_txn(db.session, seed_user, seed_periods_today[0], "Kobo", "16.00")
        for period in seed_periods_today[:2]:
            place_row_of(
                first.template, derived_span(period), row_to_place("6.35"),
                scenario_id=first.scenario_id,
            )
        db.session.commit()

        assert [name for name in asked() if name.endswith("/box")] == [
            f"transactions/row-{first.id}/box",
        ]

    def test_every_page_of_the_bank_files_is_read(self, asked, world):
        """Files are imported until the newest page holds no more, and one is on a second."""
        account, day = db.session.get(Account, world.checking), world.paydays[0]
        for number in count():
            seed_import(account, period=(day, day), file_name=f"{number}.csv")
            db.session.commit()
            if last_import_page(account.id) == 2:
                break
        listed = f"accounts/{world.checking}/statements"
        assert {name for name in asked() if name.rpartition("/")[0] == listed
                and "/page-" in name} == {f"{listed}/page-1", f"{listed}/page-2"}

    def test_a_page_is_asked_whole_and_as_its_own_form_asks_it(self, asked, seed_user, world):
        """Every line answered on Reconcile, and a card's typed 0.00 as what is owed."""
        card = add_card(seed_user).id
        url = asked()
        for view, query in {"everything": {"all": ["1"]}, "skipped": {"skipped": ["1"]}}.items():
            assert parse_qs(urlsplit(
                url[f"accounts/{world.checking}/statements/reconcile/{view}"]).query) == query
        typed = "accounts/{}/anchor-difference/typed-0.00"
        assert {
            account: parse_qs(urlsplit(url[typed.format(account)]).query)
            for account in (card, world.checking)
        } == {
            card: {"anchor_balance": ["0.00"], "asks_owed": ["true"]},
            world.checking: {"anchor_balance": ["0.00"]},
        }

    @pytest.mark.usefixtures("world")
    def test_a_companion_who_cannot_sign_in_is_asked_nothing(self, asked, seed_companion):
        """The app lets nobody in without a second factor, so there is no page of theirs."""
        companion = seed_companion["user"].id
        assert not [name for name in asked() if name.endswith(f"/as-{companion}")]
        enable_mfa(db.session, companion)
        assert [name for name in asked() if name.endswith(f"/as-{companion}")]

    def test_a_server_error_ends_the_run(self, app, world, monkeypatch):
        """A page that broke is never a figure."""
        monkeypatch.setitem(app.view_functions, "debt_strategy.dashboard", lambda: ("", 500))
        monkeypatch.setattr(pages, "addresses", lambda _app, _ctx: [
            Address(
                page=("debt-strategy",), window="", url="/debt-strategy", asked_by=world.user_id),
        ])
        with pytest.raises(NothingMeasured, match="/debt-strategy answered 500"):
            read_figures(app, {"page": pages.read})


@pytest.mark.parametrize("html, amounts", [
    ("<p>$1,234.50 less -$5.00 and -7.25</p>", ["1234.50", "-5.00", "-7.25"]),
    ("<p>$40 of 12 things, 6.5%, $999k or $9.9M, on 12/24</p>", ["40"]),
    ("<p>5-10.00</p>", ["10.00"]),
    ('<input placeholder="$3.00">', ["3.00"]),
    ('<input value="4.00" name="5.00"><b title="$6">7.00</b>', ["4.00", "6", "7.00"]),
    ("""<i data-points='["8.00", 9.5, 10]' hx-vals='{"x": "11.00"}'></i>""", ["8.00", "9.5"]),
    ('<a href="/x/12.00" aria-label="Rent: $13.00" hx-confirm="Pay $14?">$13</a>',
     ["13.00", "14", "13"]),
])
def test_what_an_amount_is(html, amounts):
    """A dollar sign or a point, no percent or letter after it, wherever a page can say one."""
    assert [str(amount) for amount in pages.amounts_on(parsed(html))] == amounts
