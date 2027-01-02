"""What step#6532's module says an item's page, a purchase's cell and the grid say, and what goes.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up items, and then against the
pages themselves: what the module makes of a page as it was is what it says now.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.enums import StatementSourceEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.one_off import place_row_of
from app.services.statement_match import NewEnvelope, PurchaseCreation
from tests._cards import add_card, give_it_its_payment
from tests._events import matched, payment_of
from tests._filed_lines import add_purchase
from tests._recurring_items import monthly_bill
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    derived_span,
    load_migration_module,
    row_to_place,
    run_migration_callable,
    set_default_grid_account,
)
from tests._the_only import the_only
from tests.figures import pages as figure_pages
from tests.figures.addresses import addresses
from tests.figures.families import FAMILIES, read_figures
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.figures.said import NO_AMOUNT
from tests.test_figures._expecting import MODULES, expect

_ONE_ROW = MODULES / "a_name_has_one_row.py"
_AMOUNTS = load_migration_module(
    "8c3f5a7e19d4_a_plan_no_schedule_wrote_keeps_its_own_amount.py",
)
_ONE_ITEM = load_migration_module("f4b81c6d2e97_one_name_has_one_item.py")
#: Each one-time item: what its purchases are planned at, the oldest first, which of them are
#: deleted, and what its page says.
_ITEMS = {
    "Amazon": (("16.00", "6.35", "0.00"), (), "6.35"),
    "Kindle": (("42.10",), (), "42.10"),
    "Lowe's, all from the bank": (("0.00", "0.00"), (), NO_AMOUNT),
    "Books, its newest deleted": (("16.00", "6.35"), (1,), "16.00"),
    "Gifts, both deleted": (("16.00", "6.35"), (0, 1), "6.35"),
}


#: The one name whose older item stays, by that item's id.
_OLDER_STAYS = 57
#: The two bank charges that are second payments of bills, as the module names them, each with its
#: bill: a test's own stand in their place.
_HIS_TWO = "{3109: 2579, 3113: 2730}"
#: ``seed_periods_today``'s paycheck holding today, where what is paid as a test runs counts.
_NOW = 4
#: What every reading has, and no test here asks of: a day it was read on, and a paycheck then.
_A_DAY = {
    "sheet/2026-01-02/assets/total": "0.00", "income/paycheck-2026-01-02/called": "a paycheck",
}


@pytest.fixture(autouse=True)
def _opens_on_checking(seed_user):
    """The grid opens on checking, two paychecks wide."""
    set_default_grid_account(
        db.session, seed_user["user"].id, seed_user["account"].id,
    ).grid_default_periods = 2
    db.session.commit()


@pytest.fixture(name="says")
def _says(auth_client):
    """Answers what the edit page of the item of an id says, or how it is answered with none."""
    def says(item_id):
        page = auth_client.get(f"/templates/{item_id}/edit")
        if page.status_code != 200:
            return f"answered {page.status_code}"
        return figures_text(amounts_on(parsed(page.get_data(as_text=True)))) or NO_AMOUNT
    return says


def _becomes(tmp_path, figures, further=None):
    """What the module makes of *figures* on the database as it stands, the plans its owner made
    second payments of bills being *further*'s."""
    module = _ONE_ROW.read_text(encoding="utf-8")
    assert _HIS_TWO in module
    done, written = expect(
        tmp_path, module.replace(_HIS_TWO, str(further or {})), _A_DAY | figures,
    )
    assert done.returncode == 0, done.stderr
    becomes = json.loads(written.read_text(encoding="utf-8"))
    return {name: says for name, says in becomes.items() if name not in _A_DAY}


def _placed(seed_user, period, name):
    """Make the item *name* with its purchases in *period*, and return its id."""
    planned, deleted, _ = _ITEMS[name]
    first = add_txn(db.session, seed_user, period, name, planned[0])
    rows = [first, *(
        place_row_of(first.template, derived_span(period), row_to_place(amount),
                     scenario_id=first.scenario_id)
        for amount in planned[1:]
    )]
    for at in deleted:
        rows[at].is_deleted = True
    db.session.commit()
    return first.template_id


def test_a_one_time_items_page_says_what_its_newest_purchase_was_planned_at(
    says, seed_user, seed_periods, tmp_path,
):
    """Each page said the item's price twice, and says one amount of a purchase, or none.

    *Streaming* repeats, so its page says what it said.  So does a page that sends its reader
    elsewhere, and a balance.
    """
    items = {name: _placed(seed_user, seed_periods[1], name) for name in _ITEMS}
    elsewhere = add_txn(
        db.session, seed_user, seed_periods[1], "Interest", "1.00",
    ).template_id
    streaming = monthly_bill(
        seed_user, seed_user["account"], date(2026, 1, 20), "50.00",
    ).id
    pages = {name: f"page/templates/{item}/edit" for name, item in items.items()}
    kept = {
        f"page/templates/{elsewhere}/edit": "answered 302",
        f"page/templates/{streaming}/edit": "50.00, 50.00", "balance/1/x": "500.00",
    }
    now = {page: says(items[name]) for name, page in pages.items()}
    run_migration_callable(_AMOUNTS.downgrade, db.session)

    becomes = _becomes(tmp_path, {**kept, **dict.fromkeys(pages.values(), "99.00, 99.00")})

    assert becomes == {**kept, **{pages[name]: said for name, (*_, said) in _ITEMS.items()}}
    assert now == {page: becomes[page] for page in pages.values()}


def _the_pages(*ids):
    """Every page of the items *ids*, as the version before says it: nothing of the module's."""
    return {
        f"page/templates/{item_id}/{page}": was for item_id in ids
        for page, was in (("edit", "99.00, 99.00"), ("coming-dates", NO_AMOUNT))
    }


def _said_of(figures, row):
    """What the cell of *row* says of it, in *figures*, and the words in it: the same on the page
    of each account that draws it."""
    cells = {
        name.rpartition("/")[0] for name in figures
        if name.startswith("cell/") and f"/row-{row.id}/" in name
    }
    return the_only(list({
        (figures[f"{cell}/says"], figures[f"{cell}/shows"]) for cell in cells
    }))


class TestTheItemsOfOneName:
    """One page is left of each name's, and says what the module says it does."""

    @pytest.fixture(name="item")
    def _item(self, seed_user, seed_periods_today):
        """Makes an item of one purchase under a name another may have, and returns the item."""
        run_migration_callable(_ONE_ITEM.downgrade, db.session)

        def item(name, amount, paycheck=1, **said):
            made = add_txn(
                db.session, seed_user, seed_periods_today[paycheck], f"Item at {amount}",
                amount, **said,
            )
            made.template.name = made.name = name
            db.session.commit()
            return made.template
        return item

    @pytest.fixture(name="join")
    def _join(self, monkeypatch):
        """Joins the items of some ids, the bank's charges in *further* paid to their bills."""
        def join(*ids, further=()):
            monkeypatch.setattr(_ONE_ITEM, "SHOWN", frozenset(ids))
            monkeypatch.setattr(_ONE_ITEM, "SECOND_PAYMENTS", frozenset(further))
            run_migration_callable(_ONE_ITEM.upgrade, db.session)
            db.session.expire_all()
        return join

    @pytest.fixture(name="joined")
    def _joined(self, join, says, tmp_path):
        """Asks the module of the pages of some items, joins them, and returns both answers."""
        def joined(*items):
            ids = [item.id for item in items]
            run_migration_callable(_AMOUNTS.downgrade, db.session)
            becomes = _becomes(tmp_path, _the_pages(*ids))
            run_migration_callable(_AMOUNTS.upgrade, db.session)
            join(*ids)
            kept = [item_id for item_id in ids if f"page/templates/{item_id}/edit" in becomes]
            assert set(becomes) == set(_the_pages(*kept))
            return (
                {item_id: becomes.get(f"page/templates/{item_id}/edit") for item_id in ids},
                {item_id: says(item_id) for item_id in ids if db.session.get(
                    TransactionTemplate, item_id,
                )},
            )
        return joined

    def test_the_newest_items_page_says_the_newest_purchase_of_either(
        self, item, joined, seed_periods_today,
    ):
        """$16.00 and then $7.50 under KOBO, and $25.00 between them under " kobo".

        The second item stays, and the newest purchase of the name is the first one's $7.50.
        """
        older, newer = item("KOBO", "16.00"), item(" kobo", "25.00")
        place_row_of(older, derived_span(seed_periods_today[1]), row_to_place("7.50"),
                     scenario_id=older.transactions[0].scenario_id)
        db.session.commit()
        gone, stays = older.id, newer.id

        assert joined(older, newer) == ({gone: None, stays: "7.50"}, {stays: "7.50"})

    def test_the_one_that_repeats_keeps_its_page(self, seed_user, item, joined):
        """Streaming repeats at $50.00, and a newer one of its name was $7.50, once."""
        repeats = monthly_bill(seed_user, seed_user["account"], date(2026, 1, 20), "50.00")
        once = item("Streaming", "7.50")
        once.category_id = once.transactions[0].category_id = repeats.category_id
        db.session.commit()
        gone, stays = once.id, repeats.id

        said, now = joined(repeats, once)

        assert said == {gone: None, stays: "99.00, 99.00"}
        assert list(now) == [stays]

    def test_one_name_in_two_categories_is_two_items(self, seed_user, item, joined):
        """Each keeps its page, and says its own purchase."""
        first, second = item("Kobo", "16.00"), item("Kobo", "25.00")
        other = next(category for category in seed_user["categories"].values()
                     if category.id != first.category_id)
        first.category_id = first.transactions[0].category_id = other.id
        db.session.commit()
        each = {first.id: "16.00", second.id: "25.00"}

        assert joined(first, second) == (each, each)

    def test_the_one_name_whose_older_item_stays(self, item, joined):
        """$16.00 and then $25.00: the newer item goes, and the page says its $25.00."""
        db.session.execute(text(
            "SELECT setval('budget.transaction_templates_id_seq', :before)"
        ), {"before": _OLDER_STAYS - 1})
        older, newer = item("Filters", "16.00"), item("Filters", "25.00")
        gone = newer.id
        assert older.id == _OLDER_STAYS

        assert joined(older, newer) == (
            {gone: None, _OLDER_STAYS: "25.00"}, {_OLDER_STAYS: "25.00"},
        )

    @pytest.fixture(name="the_grid")
    def _the_grid(self, app, monkeypatch):
        """Reads every cell of the grid, each of its pages, what each plan comes to and the cell
        it answers with, and what the module reads those by."""
        monkeypatch.setattr(figure_pages, "addresses", lambda asked, ctx: [
            address for address in addresses(asked, ctx)
            if address.page == ("grid",) or address.page[-1] == "cell"
        ])
        families = ("cell", "paycheck", "income", "sheet", "plan", "page")
        return lambda: read_figures(app, {family: FAMILIES[family] for family in families})

    @pytest.fixture(name="cells")
    def _cells(self, the_grid, join, tmp_path):
        """Joins the items of some rows, and returns the grid once they are, having checked that
        the module makes it of the grid as it was.

        The version before drew two of one name in one row, a cancelled one after the other.
        Here they are two rows until they are joined, so where the cancelled one is first its
        *whole_pages* are not asked for.
        """
        def cells(*rows, whole_pages=True, further=None):
            ids = [row.template_id for row in rows]
            before = {
                name: says for name, says in the_grid().items()
                if whole_pages or not name.startswith("page/grid")
            }
            becomes = _becomes(tmp_path, before | _the_pages(*ids), further)
            join(*ids, further=further or ())
            now = the_grid()
            if not whole_pages:
                now = {name: says for name, says in now.items() if name in before}
            assert now != before
            assert now == {
                name: says for name, says in becomes.items()
                if not name.startswith("page/templates/")
            }
            return now
        return cells

    def test_a_purchase_is_called_what_the_item_that_stays_is(self, item, cells):
        """$16.00 under "KOBO " and then $25.00 under "Kobo" a paycheck on, both unpaid.

        The second stays, so the first one's cell says "Kobo: $16.00", and is filed under it.
        """
        rows = [
            item("KOBO ", "16.00").transactions[0],
            item("Kobo", "25.00", paycheck=2).transactions[0],
        ]

        now = cells(*rows)

        assert _said_of(now, rows[0]) == ("Kobo: $16.00 -- Projected", "$16 \u2713")
        assert all(
            filed.endswith(" / Kobo") for name, filed in now.items() if name.endswith("/filed")
        )

    @pytest.mark.parametrize("held, says, shows", (
        (("unpaid", "unpaid"), "$1,041.50 -- 2 purchases", "$1,042 2"),
        (("paid", "unpaid"), "$1,041.50 -- 1 of 2 paid", "$1,042 1/2"),
        (("paid", "on the card"), "$1,041.50 -- 2 purchases, all paid", "$1,042 \u2713 2"),
        (("on the card", "on the card"), "$1,041.50 -- 2 purchases, all paid", "$1,042 CC 2"),
        (("cancelled", "paid"), "$25.50 -- Paid", "$26 \u2713"),
        (("cancelled", "cancelled"), "$1,016.00 -- Cancelled", "Cancelled"),
    ))
    def test_two_in_one_paycheck_are_one_cell(self, standing, cells, held, says, shows):
        """$1,016.00 and $25.50 under "Kobo": what the one cell says of them, by how each stands.

        $1,041.50 in all, but for what is cancelled, which counts for nothing.
        """
        rows = [
            standing(amount, how) for amount, how in zip(("1016.00", "25.50"), held, strict=True)
        ]

        now = cells(*rows, whole_pages=held != ("cancelled", "paid"))

        kept = rows[1] if held == ("cancelled", "paid") else rows[0]
        assert _said_of(now, kept) == (f"Kobo: {says}", shows)

    @pytest.fixture(name="paid_in_two")
    def _paid_in_two(self, seed_user, seed_periods_today, card, standing):
        """Kobo, planned at $50.00 on the card, which took $30.00 and $20.00 for it: the bill,
        and the $20.00 as spending money of its own."""
        ahead = seed_periods_today[-1].start_date + timedelta(weeks=2)
        give_it_its_payment(card, seed_user["account"], since=ahead)
        day = seed_periods_today[_NOW].start_date
        statement = an_import(
            seed_user, card, declared=(day, day), source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        first, second = (
            a_bank_line(seed_user, statement, amount=amount, posted_on=day)
            for amount in ("-30.00", "-20.00")
        )
        charge = db.session.get(Transaction, add_purchase(seed_user, PurchaseCreation(
            line_id=second.id,
            new_envelope=NewEnvelope(
                name="Item of the line", category_id=seed_user["categories"]["Groceries"].id,
            ),
        ), account=card).transaction_id)
        bill = standing("50.00", "on the card")
        matched(first, payment_of(bill), difference=Decimal("20.00"))
        for made, other in ((charge, bill), (charge.template, bill.template)):
            made.name, made.category_id = other.name, other.category_id
        db.session.commit()
        return bill, charge

    def test_a_banks_second_charge_is_its_bills(self, paid_in_two, cells):
        """The bill is paid the $50.00 planned for it, and its cell is as it would be had the card
        taken it at once.  Nothing says the other one any more."""
        bill, charge = paid_in_two
        gone = f"/row-{charge.id}/"

        now = cells(bill, charge, further={charge.id: bill.id})

        assert _said_of(now, bill) == ("Kobo: $50.00 -- Credit", "$50 CC")
        assert now[f"plan/row-{bill.id}/counts"] == "50.00"
        assert not [name for name in now if gone in name]

    @pytest.fixture(name="card")
    def _card(self, seed_user):
        """The card some are put on."""
        return add_card(seed_user)

    @pytest.fixture(name="standing")
    def _standing(self, card, item):
        """Plans an amount under "Kobo" in one paycheck, and leaves it as it is to stand."""
        def standing(amount, how):
            status = StatusEnum.CANCELLED if how == "cancelled" else StatusEnum.PROJECTED
            row = item("Kobo", amount, _NOW, status_enum=status).transactions[0]
            if how == "paid":
                transaction_service.settle_transaction(row)
            elif how == "on the card":
                transaction_service.mark_as_credit(row, card_account_id=card.id)
            db.session.commit()
            return row
        return standing

    def test_two_deposits_are_one_cell(self, item, cells):
        """$75.00 received and $20.00 to come."""
        rows = [
            item("Odd jobs", amount, _NOW, is_income=True).transactions[0]
            for amount in ("75.00", "20.00")
        ]
        transaction_service.settle_transaction(rows[0])
        db.session.commit()

        now = cells(*rows)

        assert _said_of(now, rows[0]) == ("Odd jobs: $95.00 -- 1 of 2 received", "$95 1/2")
