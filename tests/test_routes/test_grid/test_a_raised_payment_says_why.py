"""
Shekel Budget App -- a card payment the card's interest raises says so on the grid (step#1247)

task#6726, ruling#6717 and ruling#6786: "A small % sits beside a card payment that includes
interest. Pointing at it or tapping it says" how much more it asks and why, and "If cash
back also lowers that payment, the piggy bank sits next to it."  The figures and the words
are ``test_what_raises_a_card_payment.py``'s; this module grades that each surface drawing
the payment draws them: its cell on checking's grid and on the card's, the cell a click
swaps back in, its window, its row on a phone, and its row on the phone's Plan tab.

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

from app.enums import CardPaymentModeEnum
from app.extensions import db
from tests._card_charges import post_charge
from tests._card_payments import cancel_payment_due, payment_due, worked_out_payment
from tests._card_terms import at_29_percent, visa_earning_cash_back
from tests._grid_reads import by_id
from tests._test_helpers import add_txn, freeze_today
from tests.figures.page import parsed
from tests.test_routes._row_cards import transfer_card
from tests.test_routes.test_grid.test_a_payoff_with_nothing_to_pay import _cell, _opener

_RAISED = "$19.94 more: interest the card charged on Feb 5."
_LOWERED = "$25.00 less: the card redeems $25.00 of cash back by itself on Feb 11."


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the grid reads at Feb 6 2026, before sign-in."""
    freeze_today(monkeypatch, date(2026, 2, 6))


@pytest.fixture(name="payments")
def _payments(seed_user, seed_periods):
    """The module's card, and its payments of Feb 13 and Feb 27."""
    card = at_29_percent(visa_earning_cash_back(seed_user))
    post_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    for payday in (date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30)):
        cancel_payment_due(template, payday)
    add_txn(
        db.session, seed_user, seed_periods[2], "Insurance", Decimal("1100.00"),
        due_date=date(2026, 2, 10), account=card,
    )
    db.session.commit()
    return card, payment_due(template, date(2026, 2, 13)), payment_due(template, date(2026, 2, 27))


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


def test_its_window_says_both_under_the_amount(auth_client, payments):
    """Interest first and cash back after it, each on a line of its own; Feb 27's says neither."""
    _, payment, after = payments

    why = dict(by_id(parsed(transfer_card(auth_client, payment))))[f"why-{payment.id}"]

    assert [line.text() for line in why.children] == [_RAISED, _LOWERED]
    assert f'id="why-{after.id}"' not in transfer_card(auth_client, after)


def test_a_phones_row_draws_both_icons(auth_client, seed_user, payments):
    """This Period moved to Feb 13's paycheck: the % and the piggy bank, beside its name."""
    _, payment, _ = payments
    row = f"card-heading-tp-xfer-{payment.id}-{seed_user['account'].id}"

    line = dict(by_id(parsed(_page(auth_client, "/grid?periods=1&offset=1"))))[row]

    assert [
        next(name for name in icon.classes if name in ("bi-percent", "bi-piggy-bank"))
        for icon in line.inside("text-accent")
    ] == ["bi-percent", "bi-piggy-bank"]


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
