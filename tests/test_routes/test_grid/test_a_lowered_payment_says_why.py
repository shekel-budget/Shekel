"""
Shekel Budget App -- a card payment the card's cash back lowers says so on the grid (step#1038)

task#5809, ruling#5805: "a small marker on that payment's cell; hovering or
tapping it says" how much less it asks and why.  The figures and the words are
:mod:`tests.test_services.test_what_lowers_a_card_payment`'s; this module grades
that each surface drawing the payment draws them: its cell on checking's grid and
on the card's, the cell a click swaps back in, its window, its row on a phone, and
its row on the phone's Plan tab.

**The card** is :mod:`tests.test_routes.test_card_rewards_card`'s, holding $3.00 of
cash back, earning 1.50% and redeeming $25.00 by itself, with a payment each payday
of everything it owes.  $1,500.00 is planned on it the day after the next payday:
3.00 + 22.50 = 25.50, so it redeems $25.00 the day after that.  The next payday's
payment has nothing to pay; the one after asks 1,500.00 - 25.00 = $1,475.00, $25.00
less than it would; and the third nothing again.  Every figure is invented, none
the owner's, and every day is read off today's, so the case holds on any day.
"""

import html
import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transfer import Transfer
from tests._card_payments import worked_out_payment
from tests._grid_reads import by_id
from tests._test_helpers import add_txn, current_pay_period
from tests.figures.page import parsed
from tests.test_routes._row_cards import transfer_card
from tests.test_routes.test_card_rewards_card import _card
from tests.test_routes.test_grid.test_a_payoff_with_nothing_to_pay import _cell, _opener


@pytest.fixture(name="lowered")
def _lowered(seed_user, seed_periods_today):
    """The module's card and its payments.

    Returns:
        ``(card, before, payment, after, sentence)``: the card, the next
        payday's payment, the lowered one, the one after it, and what the
        lowered one says.
    """
    card = _card(seed_user, threshold=Decimal("25.00"), opening="3.00")
    template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    here = [period.id for period in seed_periods_today].index(
        current_pay_period(seed_user["user"].id).id,
    )
    paychecks = seed_periods_today[here + 1:here + 4]
    bought_on = paychecks[0].start_date + timedelta(days=1)
    add_txn(
        db.session, seed_user, paychecks[0], "Insurance", Decimal("1500.00"),
        due_date=bought_on, account=card,
    )
    db.session.commit()
    before, payment, after = (
        db.session.query(Transfer).filter_by(
            transfer_template_id=template.id, pay_period_id=paycheck.id,
        ).one()
        for paycheck in paychecks
    )
    redeemed_on = bought_on + timedelta(days=1)
    # The year is said only where it is not the payment's own.
    year = "" if redeemed_on.year == payment.due_date.year else f", {redeemed_on.year}"
    return card, before, payment, after, (
        "$25.00 less: the card redeems $25.00 of cash back by itself on "
        f"{redeemed_on:%b} {redeemed_on.day}{year}."
    )


def _page(client, url):
    """The page at *url*, entities decoded."""
    response = client.get(url)
    assert response.status_code == 200
    return html.unescape(response.get_data(as_text=True))


def _markers(markup):
    """Each marker's opening tag in *markup*, in order: the tags holding a tip that says less."""
    return re.findall(r'<span[^>]*data-bs-toggle="tooltip"[^>]*less: the card[^>]*>', markup)


def _opener_is_closed_before(cell, marker):
    """Whether *cell*'s click opener has closed by the tag *marker*: every span opened is shut."""
    drawn = cell[cell.index('<span class="txn-open"'):cell.index(marker)]
    return drawn.count("<span") == drawn.count("</span>")


@pytest.mark.parametrize("grid", ["checking", "card"])
def test_the_cell_carries_the_marker_beside_its_opener(
    auth_client, seed_user, lowered, grid,
):
    """On both grids the one payment lowered says it, and the payments either side say nothing.

    The marker is a sibling of the click opener, not inside it, so a tap on it
    shows the tip and opens no edit card; the tip is the label a screen reader
    says, and the tag takes the keyboard's focus.
    """
    card, before, payment, after, sentence = lowered
    account_id = {"checking": seed_user["account"], "card": card}[grid].id

    page = _page(auth_client, f"/grid?account_id={account_id}&periods=4&offset=0")

    cell = _cell(page, payment, account_id)
    (marker,) = _markers(cell)
    for attribute in (
        f'aria-label="{sentence}"', f'data-bs-title="{sentence}"', 'tabindex="0"',
    ):
        assert attribute in marker
    assert "bi-piggy-bank" in cell
    assert "$1,475" in _opener(cell)
    assert _opener_is_closed_before(cell, marker)
    for other in (before, after):
        assert "bi-piggy-bank" not in _cell(page, other, account_id)


def test_the_cell_a_click_swaps_in_carries_it(auth_client, seed_user, lowered):
    """The cell re-rendered after a refused save, on its own read pass, says the same."""
    _, before, payment, _, sentence = lowered
    checking = seed_user["account"].id

    def redrawn(row):
        """The side's cell, redrawn over a save made on an out-of-date copy of *row*."""
        response = auth_client.patch(
            f"/transfers/instance/{row.id}",
            data={
                "leg_account_id": str(checking), "version_id": "999",
                "notes": "an out-of-date copy",
            },
        )
        assert response.status_code == 409, response.get_data(as_text=True)
        return html.unescape(response.get_data(as_text=True))

    (marker,) = _markers(redrawn(payment))
    assert f'data-bs-title="{sentence}"' in marker
    assert "bi-piggy-bank" not in redrawn(before)


def test_its_window_says_it_under_the_amount(auth_client, lowered):
    """A press on the payment opens what says why, where a phone's row has no hover to say it.

    The box is described by the sentence, so a screen reader says it with the figure.
    """
    _, before, payment, after, sentence = lowered

    said = dict(by_id(parsed(transfer_card(auth_client, payment))))

    assert said[f"why-{payment.id}"].text() == sentence
    box = said[f"transfer-amount-{payment.id}"].attributes
    assert (box["value"], box["aria-describedby"]) == ("1475.00", f"why-{payment.id}")
    for other in (before, after):
        assert "less: the card" not in transfer_card(auth_client, other)


def test_a_phones_row_carries_the_icon(auth_client, seed_user, lowered):
    """This Period, moved to the lowered payment's paycheck: the piggy bank, beside its name."""
    _, before, payment, _, _ = lowered
    checking = seed_user["account"].id

    def icons(row, offset):
        """How many piggy banks *row*'s line holds, on This Period *offset* paychecks on."""
        page = _page(auth_client, f"/grid?periods=1&offset={offset}")
        line = dict(by_id(parsed(page)))[f"card-heading-tp-xfer-{row.id}-{checking}"]
        return len(list(line.inside("bi-piggy-bank")))

    assert (icons(payment, 2), icons(before, 1)) == (1, 0)


def test_the_plan_row_carries_the_marker(auth_client, lowered):
    """The Plan tab's block for the payment's paycheck holds it; the one before's does not."""
    _, before, payment, _, sentence = lowered
    page = _page(auth_client, "/grid?periods=1&offset=0")

    def block(row):
        """The Plan tab's block for *row*'s paycheck."""
        start = page.index(f'id="plan-period-{row.pay_period_id}"')
        end = page.find('id="plan-period-', start + 1)
        return page[start:end if end != -1 else len(page)]

    (marker,) = _markers(block(payment))
    assert f'data-bs-title="{sentence}"' in marker
    assert "bi-piggy-bank" not in block(before)
