"""The four pages that draw a paycheck's plan items run no more statements for more items.

task#4569 of step#4093 (ruling#4121 and ruling#4123).  The
grid, the dashboard's bills, the calendar and the Spending report each load
their items through the one plan-item loader
(``cash_flow_set.load_plan_items``) with the loads their own readers need, and
price them through the amount model's set doors, which load what pricing
reads.  Until that task the grid's row loader and the loader's transfer half
applied pricing's options themselves, for every screen; a load a page needs
and does not apply costs it a statement per item (or per definition), and that
is what this control sees.

Each case builds two of each kind of plan item a page draws, measures one GET,
adds three more of each and measures again: the count must not move.  A kind
is one recurring definition with an item in every paycheck: an envelope bill
holding a purchase in each, a plain bill settled in two past paychecks, and a
transfer to savings settled in the same two.  One more transfer is in those two alone, so
nothing of its definition is left unpaid to bring it.  A spy on the loader counts the
items each render loaded, so a page the added items never reached fails here
rather than passing on an unchanged count that measured nothing.
"""

import sys
from decimal import Decimal

import pytest
from sqlalchemy import inspect

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.routes._grid_items import load_grid_items
from app.services import cash_flow_set, transfer_service
from app.services.cash_flow_set import CashFlowSet, load_plan_items
from app.utils.dates import display_today
from tests._events import bought, paid
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    generate_row_of,
    generate_transfer_of,
    make_expense_template,
    make_transfer_template,
    read_pass,
)

#: The two past paychecks (``seed_periods_today`` puts today in the fifth)
#: whose plain bills and transfers are settled, so the Spending report has
#: settled items and the grid draws both bands.
_SETTLED_PERIODS = (2, 3)

#: An HTMX request: the analytics tabs render their partial for one, and the
#: page shell (which loads no item) for any other.
_HTMX = {"HX-Request": "true"}


def _add_kinds(seed_user, periods, savings, first, count):
    """Add *count* of each kind of plan item, numbered from *first*.

    Committed, so every instance is expired and the next render loads it
    afresh.  An envelope's purchase is made on its paycheck's first day, or
    today in a paycheck still to come.

    Args:
        seed_user: The ``seed_user`` fixture's dict.
        periods: The ``seed_periods_today`` paychecks; each definition has an
            item in every one.
        savings: The account each transfer pays into.
        first: The number the first added definitions are named with.
        count: How many of each kind to add.
    """
    today = display_today()
    for number in range(first, first + count):
        envelope = make_expense_template(
            db.session, seed_user, amount="100.00", name=f"Envelope {number}",
            is_envelope=True,
        )
        bill = make_expense_template(
            db.session, seed_user, amount="80.00", name=f"Bill {number}",
        )
        goes_on, all_paid = [
            _transfer_template(seed_user, savings, f"{name} {number}")
            for name in ("To Savings", "Once To Savings")
        ]
        for index, period in enumerate(periods):
            bought(
                generate_row_of(envelope, period), Decimal("10.00"), min(period.start_date, today),
            )
            row = generate_row_of(bill, period)
            transfer = generate_transfer_of(goes_on, period)
            if index in _SETTLED_PERIODS:
                paid(row, on=period.start_date)
                _mark_paid(transfer)
                _mark_paid(generate_transfer_of(all_paid, period))
    db.session.commit()


def _mark_paid(transfer):
    """Mark *transfer* paid, as its button does."""
    transfer_service.update_transfer(
        transfer.id, transfer.user_id, status_id=ref_cache.status_id(StatusEnum.DONE),
    )


def _transfer_template(seed_user, savings, name):
    """A transfer of $50.00 from checking to *savings* every paycheck, no item made yet."""
    template = make_transfer_template(db.session, seed_user, savings, amount="50.00")
    template.name = name
    db.session.flush()
    return template


@pytest.fixture(name="items_loaded")
def _items_loaded(monkeypatch):
    """Count the plan items every call of the plan-item loader answers.

    The loader is patched on every ``app`` module that imported it by name,
    so no page's loads go uncounted.

    Returns:
        A one-element list holding the running count; read it after a render.
    """
    loaded = [0]

    def counting(*args, **kwargs):
        items = load_plan_items(*args, **kwargs)
        loaded[0] += len(items)
        return items

    for module in list(sys.modules.values()):
        if getattr(module, "__name__", "").startswith("app.") and (
            getattr(module, "load_plan_items", None) is load_plan_items
        ):
            monkeypatch.setattr(module, "load_plan_items", counting)
    assert cash_flow_set.load_plan_items is counting
    return loaded


def _measure(auth_client, path, headers, items_loaded):
    """One GET of *path* on an expired session: its statements and its items.

    Returns:
        ``(statements, items)``: how many SQL statements the render ran and
        how many plan items its loader answered.
    """
    db.session.expire_all()
    before = items_loaded[0]
    resp, statements = capture_sql_statements(
        lambda: auth_client.get(path, headers=headers),
    )
    assert resp.status_code == 200, (path, resp.status_code)
    return len(statements), items_loaded[0] - before


def _page(name, periods):
    """The path and headers of page *name*.

    The calendar is this month's, and the month's the last settled paycheck opens in, whose
    paid items each say the day their money moved (step#1253).  The Spending report is that
    month's too, whose settled items it prices (its surprises
    list); this month may hold none of them, and then the report prices
    nothing and the case would not measure the amount model's load at all.

    Args:
        name: ``grid``, ``dashboard``, ``calendar``, ``calendar once paid`` or ``spending``.
        periods: The ``seed_periods_today`` paychecks.

    Returns:
        ``(path, headers)``.
    """
    today = display_today()
    settled = periods[_SETTLED_PERIODS[-1]].start_date
    return {
        "grid": ("/grid?periods=10&offset=-4", {}),
        "dashboard": ("/dashboard", {}),
        "calendar": (
            f"/analytics/calendar?year={today.year}&month={today.month}", _HTMX,
        ),
        "calendar once paid": (
            f"/analytics/calendar?year={settled.year}&month={settled.month}",
            _HTMX,
        ),
        "spending": (
            f"/analytics/spending?year={settled.year}&month={settled.month}",
            _HTMX,
        ),
    }[name]


@pytest.mark.parametrize("page", [
    "grid", "dashboard", "calendar", "calendar once paid", "spending",
])
def test_the_page_runs_no_more_statements_for_more_items(
    app, auth_client, seed_user, seed_periods_today, items_loaded, page,
):
    """Two of each kind of item and five: the same statement count, more items."""
    path, headers = _page(page, seed_periods_today)
    with app.app_context():
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        _add_kinds(seed_user, seed_periods_today, savings, first=1, count=2)
        # The first request's one-time reads (the session's user, the
        # reference caches) are not the page's, so neither count holds them.
        assert auth_client.get(path, headers=headers).status_code == 200

        two, two_items = _measure(auth_client, path, headers, items_loaded)
        _add_kinds(seed_user, seed_periods_today, savings, first=3, count=3)
        five, five_items = _measure(auth_client, path, headers, items_loaded)

        assert five_items > two_items > 0, (
            f"{path} loaded {two_items} items with two of each kind and "
            f"{five_items} with five: the added items never reached the page"
        )
        assert five == two, (
            f"{path} ran {two} statements over {two_items} items and {five} "
            f"over {five_items}"
        )


def test_the_grids_items_load_what_the_page_reads_and_nothing_pricing_reads(
    app, seed_user, seed_periods_today,
):
    """A grid row comes back with its definition and entries; pricing's inputs stay unloaded.

    The grid's own reads off a row are its definition (the row keys), its
    entries (the settled and retained maps, the purchase sums, the account
    chips) and its paycheck's first day (which answer for money left over its item
    reads there, a Decision on step#6530), which is read in the row's own SELECT so
    that no paycheck is (a Decision on step#6536).  It reads nothing off a transfer but
    the transfer's columns and joined relationships; an unpaid one's definition comes
    with it all the same, from the pass's one list of what is unpaid (a Decision on
    step#5219).  What pricing reads beneath them -- a definition's price series and
    salary link, a transfer's period -- is the amount model's door's to load.  The
    session is expired before the load, so nothing loaded by building the items counts.
    """
    with app.app_context():
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        _add_kinds(seed_user, seed_periods_today[4:5], savings, first=1, count=1)
        account = seed_user["account"]
        ctx = read_pass(account, seed_user["scenario"], display_today())
        window = ctx.reported_periods()
        db.session.expire_all()

        items = load_grid_items(CashFlowSet.single(account), ctx, window)

        rows = [item for item in items if isinstance(item, Transaction)]
        [side] = [item for item in items if not isinstance(item, Transaction)]
        assert len(rows) == 2
        for row in rows:
            unloaded = inspect(row).unloaded
            assert "template" not in unloaded and "shares" not in unloaded
            assert row.payday == seed_periods_today[4].start_date
            assert "pay_period" in inspect(row).unloaded
            assert {"amount_versions", "salary_profiles"} <= (
                inspect(row.template).unloaded
            )
        assert "pay_period" in inspect(side.transfer).unloaded
        assert "amount_versions" in inspect(side.transfer.template).unloaded
