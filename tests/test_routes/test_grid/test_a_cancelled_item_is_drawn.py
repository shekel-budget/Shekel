"""
Shekel Budget App -- a cancelled item keeps its cell on the grid (step#6583)

**ruling#6683**: it is drawn in its own cell as the grey word "Cancelled",
counting for nothing, and pressing it opens its card.  **ruling#6684**: a row
holding only cancelled items is always drawn, with no "All Rows".  Until then
Cancel took an item off the grid for good: a card opens only from its cell.

The worked example is this paycheck's Water at $61.00, planned, and the figures
are by hand: cancelled, it takes $61.00 off Total Expenses and nothing else.

Two screens open no card, and leave a cancelled item out: the phone's Plan tab
and the companion's page.
"""

import re
from datetime import timedelta
from decimal import Decimal

from flask import template_rendered
import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import companion_service, transaction_service, transfer_service
from app.services.balance_at import BalanceContext
from tests._empty import EMPTY_LIST
from tests._empty import EMPTY_DICT
from tests._grid_reads import cell_id, phone_id
from tests._popups import bills_popup
from tests._the_only import the_only
from tests._test_helpers import (
    create_savings_account,
    create_transfer,
    current_pay_period,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
)

#: The word a cell draws for a cancelled item, in the opener and alone in it.
_THE_WORD = '<span class="cancelled-word">Cancelled</span>'


def _collapsed(text):
    """*text* with each run of whitespace one space, trimmed."""
    return re.sub(r"\s+", " ", text).strip()


def _bill(seed_user, *, name="Water", amount="61.00", **fields):
    """Add a one-time expense to the paycheck today is in, and return its id."""
    period = current_pay_period(seed_user["user"].id)
    row = one_off_row_of(
        period, name=name, amount=Decimal(amount), user_id=period.user_id,
        account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"]["Rent"].id, **fields,
    )
    db.session.commit()
    return row.id


def _cell_of(html, txn_id):
    """The desktop cell of a row in the paycheck today is in, where every row here is."""
    return _cell(html, cell_id(db.session.get(Transaction, txn_id)))


def _cell(html, dom_id):
    """One item's desktop cell, from its wrapper to the next wrapper or the ``</td>``."""
    start = html.index(f'<div id="{dom_id}"')
    end = html.index("</td>", start)
    another = re.search(r'<div id="(?:txn-cell|xfer-leg)-', html[start + 5:end])
    return _collapsed(html[start:start + 5 + another.start() if another else end])


def _card(html, card_id):
    """One item's phone card, its expansion included, collapsed."""
    start = html.index(f'<div class="mobile-card-wrapper" id="{card_id}"')
    end = html.find('<div class="mobile-card-wrapper"', start + 10)
    return _collapsed(html[start:end if end != -1 else html.index("</ul>", start)])


def _cancel(auth_client, txn_id):
    """Press Cancel on a row."""
    answer = auth_client.post(f"/transactions/{txn_id}/cancel")
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return answer


def _grid(auth_client, query=""):
    """The grid page's HTML, desktop table and phone tabs both."""
    answer = auth_client.get(f"/grid{query}")
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return answer.get_data(as_text=True)


def _of_the_page(app, auth_client, query, *names):
    """The values the grid page was rendered with, by *names*, in their order."""
    seen = []

    def _keep(_sender, context, **_said):
        if "expense_row_keys" in context:
            seen.append(context)

    with template_rendered.connected_to(_keep, app):
        _grid(auth_client, query)
    page = the_only(seen)
    return [page[name] for name in names]


class TestTheDesktopCell:
    """What a cancelled item's own cell draws, and what it leaves out."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_cancelled_bill_draws_the_word_and_still_opens(self, app, auth_client, seed_user):
        """The word where $61 was, its label keeping the plan, and the opener.

        Its due date is not its payday, so the live cell's label says it, and
        it carries the owner's own figure, so nothing it drew was missing
        before: the day, the tick and Mark Paid go with the figure.
        """
        with app.app_context():
            period = current_pay_period(seed_user["user"].id)
            txn_id = _bill(
                seed_user, due_date=period.start_date + timedelta(days=3),
            )
            live = _cell_of(_grid(auth_client), txn_id)
            assert '<span class="font-mono">$61</span>' in live
            assert " -- due " in live and "paybtn" in live

            _cancel(auth_client, txn_id)
            cell = _cell_of(_grid(auth_client), txn_id)
        assert '<div class="txn-chip st-cancelled">' in cell
        assert _THE_WORD in cell
        assert f'data-txn-id="{txn_id}"' in cell
        assert 'aria-label="Water: $61.00 -- Cancelled"' in cell
        for gone in ("font-mono", " -- due ", "paybtn", "badge-", "data-can-credit"):
            assert gone not in cell, gone

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_cancelled_transfer_draws_the_word_on_its_side(self, app, auth_client, seed_user):
        """A transfer's side does the same, with no transfer arrow beside the word."""
        with app.app_context():
            savings = create_savings_account(
                seed_user, db.session, "The pot", Decimal("0.00"),
            )
            xfer = create_transfer(
                seed_user, seed_user["account"], savings,
                current_pay_period(seed_user["user"].id), Decimal("250.00"),
            )
            db.session.commit()
            xfer_id, checking = xfer.id, seed_user["account"].id
            dom_id = f"xfer-leg-{xfer_id}-{checking}-{xfer.pay_period_id}"
            assert "bi-arrow-left-right" in _cell(_grid(auth_client), dom_id)
            transfer_service.update_transfer(
                xfer_id, seed_user["user"].id,
                status_id=ref_cache.status_id(StatusEnum.CANCELLED),
            )
            db.session.commit()
            cell = _cell(_grid(auth_client), dom_id)
        assert _THE_WORD in cell
        assert f'data-xfer-id="{xfer_id}"' in cell
        assert ": $250.00 -- Cancelled" in cell
        for gone in ("font-mono", "bi-arrow-left-right", "paybtn"):
            assert gone not in cell, gone

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_cancelled_envelope_offers_no_purchase(self, app, auth_client, seed_user):
        """The palette's "Add purchase" reads ``data-envelope``, and the door refuses one here."""
        with app.app_context():
            period = current_pay_period(seed_user["user"].id)
            template = make_expense_template(
                db.session, seed_user, name="Groceries", amount="400.00",
                is_envelope=True,
            )
            txn_id = generate_row_of(template, period).id
            db.session.commit()
            assert 'data-envelope="1"' in _cell_of(_grid(auth_client), txn_id)
            _cancel(auth_client, txn_id)
            cell = _cell_of(_grid(auth_client), txn_id)
        assert _THE_WORD in cell
        assert "data-envelope" not in cell

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_live_item_beside_it_is_what_the_cell_draws(self, app, auth_client, seed_user):
        """Water at $61.00 cancelled, and $75.00 of it added: the cell says $75, and lists both.

        The cancelled one counts for nothing, so the cell has no total and no count, and its
        check is the live one's.  A press lists the two, where the cancel can be undone.
        """
        with app.app_context():
            cancelled = _bill(seed_user)
            _cancel(auth_client, cancelled)
            live = _bill(seed_user, amount="75.00")
            cell = _cell_of(_grid(auth_client), cancelled)
        assert '<span class="font-mono">$75</span>' in cell
        assert f'data-txn-id="{live}"' in cell and 'data-box="1"' in cell
        assert f'hx-post="/transactions/{live}/mark-done"' in cell
        assert _THE_WORD not in cell
        assert "box-count" not in cell


@pytest.mark.usefixtures("seed_periods_today")
def test_the_row_is_drawn_and_the_money_leaves_the_total(app, auth_client, seed_user):
    """A row of nothing but cancelled items is drawn, and counts for nothing.

    Water at $61.00 and Phone at $40.00: 101.00 planned, then 40.00.
    """
    with app.app_context():
        period_id = current_pay_period(seed_user["user"].id).id
        water = _bill(seed_user)
        _bill(seed_user, name="Phone", amount="40.00")
        [columns] = _of_the_page(app, auth_client, "", "columns")
        before = columns[period_id].expense
        _cancel(auth_client, water)
        columns, keys, show_all = _of_the_page(
            app, auth_client, "", "columns", "expense_row_keys", "show_all",
        )
        after = columns[period_id].expense
    assert not show_all
    assert [key.label for key in keys] == ["Phone", "Water"]
    assert (before, after) == (Decimal("101.00"), Decimal("40.00"))


class TestThePhone:
    """This Period draws a cancelled item; Plan, which opens nothing, does not."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_this_period_draws_its_row_and_no_button(self, app, auth_client, seed_user):
        """The grey word at the right of the row, which is its own press as any row is."""
        with app.app_context():
            txn_id = _bill(seed_user)
            _cancel(auth_client, txn_id)
            card = _card(_grid(auth_client), phone_id(db.session.get(Transaction, txn_id)))
        assert '<span class="cancelled-word text-nowrap">Cancelled</span>' in card
        assert 'aria-label="Water: $61.00 -- Cancelled"' in card
        assert f'data-txn-id="{txn_id}" aria-haspopup="dialog"' in card
        assert "<button" not in card
        assert "font-mono" not in card

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_cancelled_envelopes_window_takes_no_purchase(self, app, auth_client, seed_user):
        """The Add form goes with the cancel."""
        with app.app_context():
            template = make_expense_template(
                db.session, seed_user, name="Groceries", amount="400.00",
                is_envelope=True,
            )
            row = generate_row_of(
                template, current_pay_period(seed_user["user"].id),
            )
            db.session.commit()
            row_id = row.id
            planned = bills_popup(auth_client, row)
            _cancel(auth_client, row_id)
            cancelled = bills_popup(auth_client, db.session.get(Transaction, row_id))
        assert f'id="buy-{row_id}"' in planned
        assert "buy-" not in cancelled

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_plan_tab_leaves_it_out(self, app, auth_client, seed_user):
        """Water is in Plan while it is planned, and gone from it once cancelled."""
        with app.app_context():
            txn_id = _bill(seed_user)
            names = ("plan_expense_row_keys", "plan_boxes")
            keys, boxes = _of_the_page(app, auth_client, "", *names)
            assert "Water" in [key.label for key in keys]
            assert [box.lead.item.id for cell in boxes.values() for box in cell] == [txn_id]
            _cancel(auth_client, txn_id)
            keys, boxes = _of_the_page(app, auth_client, "", *names)
        assert "Water" not in [key.label for key in keys]
        assert boxes == EMPTY_DICT

    @pytest.mark.usefixtures("seed_periods_today")
    def test_the_companion_is_not_shown_it(self, app, seed_user, seed_companion):
        """Only the owner can undo a cancel, so the companion's page leaves it out."""
        with app.app_context():
            period = current_pay_period(seed_user["user"].id)
            template = make_expense_template(
                db.session, seed_user, name="Groceries", amount="400.00",
                is_envelope=True, companion_visible=True,
            )
            row = generate_row_of(template, period)
            db.session.commit()
            companion_id = seed_companion["user"].id

            def _names():
                ctx = BalanceContext.build(companion_service.owner_shown_to(companion_id))
                return [
                    txn.name for txn in companion_service.get_visible_transactions(
                        ctx, period_id=period.id,
                    ).transactions
                ]

            assert _names() == ["Groceries"]
            transaction_service.apply_requested_status(
                row, ref_cache.status_id(StatusEnum.CANCELLED),
            )
            db.session.commit()
            assert _names() == EMPTY_LIST
