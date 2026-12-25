"""
Shekel Budget App -- a card payment the card's interest raises says so on the grid (step#1247)

task#6726, ruling#6717 and ruling#6786: "A small % sits beside a card payment that includes
interest. Pointing at it or tapping it says" how much more it asks and why, and "If cash
back also lowers that payment, the piggy bank sits next to it."  The figures and the words
are ``test_what_raises_a_card_payment.py``'s; this module grades that each surface drawing
the payment draws them: its cell on checking's grid and on the card's, the cell a click
swaps back in, its phone card, and its row on the phone's Plan tab.

**The calendar** is ``seed_periods``', and today is held at Feb 6 2026.  **The card** is the
Visa of ``test_card_rewards.py`` at 29%: $800.00 bought Jan 3 and Jan 27 gone by unpaid, so
Feb 5 charged 800 x 0.024925941 = $19.94.  It pays everything it owes each payday from Feb
13.  $1,100.00 planned Feb 10 brings its cash back to 3.00 + 22.00 = $25.00, which it
redeems Feb 11.  Feb 13 asks 819.94 + 1,100.00 - 25.00 = $1,894.94, with both markers, and
Feb 27 asks nothing.
"""

import html
import re
from datetime import date
from decimal import Decimal

import pytest
from flask_login import login_user

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.routes._mobile_card import render_mobile_card
from app.services.transfer_legs import leg_of
from tests._test_helpers import add_txn, freeze_today
from tests.test_routes.test_grid.test_a_payoff_with_nothing_to_pay import _cell, _opener
from tests.test_services.test_card_interest_for_a_cycle import _at_29
from tests.test_services.test_card_interest_is_owed import _cancelled
from tests.test_services.test_card_payment_price import _row, _spent, _works_out
from tests.test_services.test_card_rewards import _visa

_RAISED = "$19.94 more: interest the card charged on Feb 5."
_LOWERED = "$25.00 less: the card redeems $25.00 of cash back by itself on Feb 11."


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the grid reads at Feb 6 2026, before sign-in."""
    freeze_today(monkeypatch, date(2026, 2, 6))


@pytest.fixture(name="payments")
def _payments(seed_user, seed_periods):
    """The module's card, and its payments of Feb 13 and Feb 27."""
    card = _at_29(_visa(seed_user))
    _spent(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    template = _works_out(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    for payday in (date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30)):
        _cancelled(template, payday)
    add_txn(
        db.session, seed_user, seed_periods[2], "Insurance", Decimal("1100.00"),
        due_date=date(2026, 2, 10), account=card,
    )
    db.session.commit()
    return card, _row(template, date(2026, 2, 13)), _row(template, date(2026, 2, 27))


def _page(client, url):
    """The page at *url*, entities decoded."""
    response = client.get(url)
    assert response.status_code == 200
    return html.unescape(response.get_data(as_text=True))


def _markers(markup):
    """Each marker in *markup*, in order: ``(its opening tag, its icon)``."""
    return re.findall(
        r'(<span class="ms-1 small text-accent"[^>]*data-bs-toggle="tooltip"[^>]*>)'
        r'<i class="bi (bi-[a-z-]+)"',
        markup,
    )


def _says_both(markup):
    """Assert *markup* holds the % and then the piggy bank, each saying its sentence."""
    drawn = _markers(markup)
    assert [icon for _, icon in drawn] == ["bi-percent", "bi-piggy-bank"]
    for (tag, _), sentence in zip(drawn, (_RAISED, _LOWERED), strict=True):
        for attribute in (
            f'aria-label="{sentence}"', f'data-bs-title="{sentence}"',
            'tabindex="0"', 'role="img"',
        ):
            assert attribute in tag


@pytest.mark.parametrize("grid", ["checking", "card"])
def test_the_cell_carries_both_beside_its_opener(auth_client, seed_user, payments, grid):
    """Both grids say both on Feb 13's cell, outside what a click opens, and none on Feb 27's."""
    card, payment, after = payments
    account_id = {"checking": seed_user["account"], "card": card}[grid].id

    page = _page(auth_client, f"/grid?account_id={account_id}&periods=4&offset=0")

    cell = _cell(page, payment, account_id)
    _says_both(cell)
    assert "$1,895" in _opener(cell)
    before_them = cell[cell.index('<span class="txn-open"'):cell.index(_markers(cell)[0][0])]
    assert before_them.count("<span") == before_them.count("</span>")
    assert not _markers(_cell(page, after, account_id))


def test_the_cell_a_click_swaps_in_carries_both(auth_client, seed_user, payments):
    """The cell re-rendered after a refused save, on its own read pass, says the same."""
    _, payment, _ = payments

    response = auth_client.patch(f"/transfers/instance/{payment.id}", data={
        "leg_account_id": str(seed_user["account"].id), "version_id": "999",
        "notes": "an out-of-date copy",
    })

    assert response.status_code == 409, response.get_data(as_text=True)
    _says_both(html.unescape(response.get_data(as_text=True)))


def test_the_phone_card_draws_both_icons_and_says_both_where_a_tap_opens(
    app, auth_client, seed_user, payments,
):
    """This Period moved to Feb 13's paycheck, and the one card drawn alone, say the same."""
    _, payment, after = payments
    checking = seed_user["account"].id

    def alone(row):
        """*row*'s phone card on checking, drawn by the door a tap's answer is."""
        with app.test_request_context("/"):
            login_user(seed_user["user"])
            return html.unescape(render_mobile_card(
                leg_of(db.session.get(Transfer, row.id), checking),
                card_prefix="tp", can_edit=True,
            ))

    page = _page(auth_client, "/grid?periods=1&offset=1")
    for drawn in (page, alone(payment)):
        closed, opened = drawn.split(
            f'id="card-expansion-tp-xfer-{payment.id}-{checking}"', 1,
        )
        opened = opened.split('class="card ', 1)[0]
        assert re.findall(r"bi (bi-percent|bi-piggy-bank) text-accent", closed)[-2:] == [
            "bi-percent", "bi-piggy-bank",
        ]
        assert opened.index(f"{_RAISED}</p>") < opened.index(f"{_LOWERED}</p>")
    assert "more: interest" not in alone(after)


def test_the_plan_row_carries_both(auth_client, payments):
    """The Plan tab's block for Feb 13's paycheck holds both; Feb 27's holds neither."""
    _, payment, after = payments
    page = _page(auth_client, "/grid?periods=1&offset=0")

    def block(row):
        """The Plan tab's block for *row*'s paycheck."""
        start = page.index(f'id="plan-period-{row.pay_period_id}"')
        end = page.find('id="plan-period-', start + 1)
        return page[start:end if end != -1 else len(page)]

    _says_both(block(payment))
    assert not _markers(block(after))
