"""step#6583, ruling#6686: a cancelled item's card has one Undo cancel button, its plan as text.

And ruling#6685, on the planned card it is cancelled from: the button says what
it cancels, and the one that closes the card says Close.

A bill, a deposit, an envelope and a transfer each cancelled by its own Cancel
door (an envelope holding purchases by hand, since that door refuses one:
step#6230), its card read and then pressed as a browser presses it
(:func:`tests._form_controls.press`), so a box the card does not draw is a box
no case here can post.  A card whose cancel may not be undone is
``test_a_revert_below_the_books``'s.

**The figures** are ``_paid_items``', planned and not paid, one paycheck: a bill
of $115.00, a deposit of $2,000.00, an envelope of $400.00 and $500.00 from
Checking to Savings.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.entry_service import hand_purchase_refusal
from tests._cards import add_savings
from tests._events import purchases_of
from tests._every_balance import every_balance
from tests._form_controls import press
from tests._test_helpers import (
    an_entered_day,
    cancelled_by_hand,
    create_transfer,
    derived_span,
)
from tests.test_routes._paid_items import (
    NOW,
    doors_of,
    envelope_with,
    fresh,
    holds_a_payment,
    mark_paid,
    page_of,
    payday_of,
    planned_row,
    status_id_of,
)
from tests.test_routes._undo_button import said, undo_button

_UNDO = "Undo cancel"
#: ``{kind: (what its card calls it, the amount it was planned at)}``.
_KINDS = {
    "bill": ("bill", "$115.00"),
    "deposit": ("deposit", "$2,000.00"),
    "envelope": ("envelope", "$400.00"),
    "transfer": ("transfer", "$500.00"),
}
_TAKES_NO_MORE = "Groceries is cancelled, so it takes no new purchase. Undo the cancel first."


def _planned(kind, seed_user, periods):
    """The item of *kind*, planned and not paid."""
    if kind == "bill":
        return planned_row(seed_user, periods, "Electric", "115.00")
    if kind == "deposit":
        return planned_row(seed_user, periods, "Paycheck", "2000.00", is_income=True)
    if kind == "envelope":
        return envelope_with(seed_user, periods, bought=())
    savings = add_savings(seed_user, observed_on=payday_of(periods) - timedelta(days=30))
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, periods[NOW], Decimal("500.00"),
        due_date=payday_of(periods),
    )
    db.session.commit()
    return xfer


def _cancel(client, item):
    """Cancel *item* by its own door; return it read again."""
    assert client.post(f"{doors_of(item)[1]}/cancel").status_code == 200
    item = fresh(item)
    assert item.status_id == status_id_of(StatusEnum.CANCELLED)
    return item


def _send(client, pressed):
    """Send what *pressed* sends."""
    return client.patch(pressed.door, data=pressed.posted)


@pytest.mark.parametrize("kind", _KINDS)
class TestTheCard:
    """One card for every kind."""

    def test_it_says_what_cancelled_means_and_keeps_the_plan_as_text(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """What it is called, its amount, due date and paycheck; Notes is the one box."""
        item = _cancel(auth_client, _planned(kind, seed_user, seed_periods_today))
        noun, planned = _KINDS[kind]
        due = payday_of(seed_periods_today).strftime("%b %-d, %Y")

        page = page_of(auth_client, item)

        assert (
            f"This {noun} is cancelled, so it counts for nothing. "
            "Undo cancel plans it again. "
        ) in said(page)
        assert (
            f"Planned {planned} Due {due} Paycheck "
            f"{derived_span(seed_periods_today[NOW]).label} Notes"
        ) in said(page)
        assert "<select" not in page, "no Status box, no paycheck and no category to pick"
        assert press(page, "Save").posted == {
            "version_id": [str(item.version_id)], "notes": [""],
            **({"from_popup": ["true"]} if kind == "transfer" else {}),
        }
        assert undo_button(page) is None, "a payment's undo is not a cancel's"

    def test_undo_cancel_plans_it_again_and_keeps_the_note(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Every balance is what it was before the cancel, and no question is asked."""
        item = _planned(kind, seed_user, seed_periods_today)
        planned = every_balance(seed_user, seed_periods_today)
        item = _cancel(auth_client, item)
        assert every_balance(seed_user, seed_periods_today) != planned
        page = page_of(auth_client, item)
        (tag,) = re.findall(r'<button[^>]*name="status_id"[^>]*>', page)
        assert "hx-confirm" not in tag, "Cancel undoes it, so it asks nothing first"

        answer = _send(auth_client, press(page, _UNDO, notes="Wrong one"))

        assert answer.status_code == 200
        item = fresh(item)
        assert (item.status_id, item.notes) == (
            status_id_of(StatusEnum.PROJECTED), "Wrong one",
        )
        assert every_balance(seed_user, seed_periods_today) == planned

    def test_enter_in_the_notes_saves_the_note_alone(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """The browser presses the form's first submit, which is Save: still cancelled."""
        item = _cancel(auth_client, _planned(kind, seed_user, seed_periods_today))

        answer = _send(
            auth_client, press(page_of(auth_client, item), None, notes="Moved to June"),
        )

        assert answer.status_code == 200
        item = fresh(item)
        assert (item.status_id, item.notes) == (
            status_id_of(StatusEnum.CANCELLED), "Moved to June",
        )


@pytest.mark.parametrize("kind", _KINDS)
class TestThePlannedCard:
    """Its two buttons, which both said Cancel."""

    def test_one_says_what_it_cancels_and_the_other_says_close(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Cancelling asks no question first: Undo cancel takes it back."""
        item = _planned(kind, seed_user, seed_periods_today)

        buttons = {
            " ".join(said(inside).split()): tag for tag, inside in re.findall(
                r"<button([^>]*)>(.*?)</button>", page_of(auth_client, item), re.S,
            )
        }

        cancels = buttons[f"Cancel this {_KINDS[kind][0]}"]
        assert f'hx-post="{doors_of(item)[1]}/cancel"' in cancels
        assert "hx-confirm" not in cancels
        assert "aria-label" not in cancels, "a screen reader reads the words drawn"
        assert 'data-action="close-popover"' in buttons["Close"]
        assert "Cancel" not in buttons


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestTheRestOfTheGrid:
    """A card's worked-out payment is priced from what is planned, so its cell moves too."""

    def test_a_save_that_cancels_or_undoes_it_reloads_the_grid(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """By the Status box and by Undo cancel, as the Cancel button's door does; a note does
        not.
        """
        item = _planned(kind, seed_user, seed_periods_today)
        cancelled = str(status_id_of(StatusEnum.CANCELLED))

        by_the_box = _send(
            auth_client, press(page_of(auth_client, item), "Save", status_id=cancelled),
        )
        assert fresh(item).status_id == status_id_of(StatusEnum.CANCELLED)
        noted = _send(auth_client, press(page_of(auth_client, item), "Save", notes="June"))
        undone = _send(auth_client, press(page_of(auth_client, item), _UNDO))
        assert fresh(item).status_id == status_id_of(StatusEnum.PROJECTED)

        assert [answer.headers["HX-Trigger"] for answer in (by_the_box, noted, undone)] == [
            "gridRefresh", "balanceChanged", "gridRefresh",
        ]


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestAnOldCard:
    """A cancelled card left open while the item moved on in another tab."""

    def test_its_undo_takes_no_payment_away(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Undone and paid since: the press is refused as out of date, and the payment stands."""
        item = _cancel(auth_client, _planned(kind, seed_user, seed_periods_today))
        old = press(page_of(auth_client, item), _UNDO)
        assert _send(auth_client, old).status_code == 200
        item = fresh(item)
        if kind == "bill":
            mark_paid(item, payday_of(seed_periods_today))
        else:
            transfer_service.settle_transfer(item.id, item.user_id, side_days=tuple(
                transfer_service.SideDay(side, an_entered_day(payday_of(seed_periods_today)))
                for side in (item.from_account_id, item.to_account_id)
            ))
            db.session.commit()
        assert holds_a_payment(fresh(item))

        assert _send(auth_client, old).status_code == 409

        item = fresh(item)
        assert item.status_id == status_id_of(StatusEnum.DONE)
        assert holds_a_payment(item)

    def test_the_cells_own_editor_names_the_same_act(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """The small editor, whose amount is locked, says where the undo is."""
        item = _cancel(auth_client, _planned(kind, seed_user, seed_periods_today))

        editor = {
            "bill": f"/transactions/{item.id}/quick-edit",
            "transfer": f"/transfers/quick-edit/{item.id}",
        }[kind]

        page = auth_client.get(editor).get_data(as_text=True)

        assert "Cancelled: open to undo the cancel" in said(page)


class TestATransferOpenedFromOneSide:
    """The grid opens a transfer's card from the side the cell is on."""

    def test_its_undo_redraws_that_sides_cell(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Both presses post the side, and both answers go into its cell."""
        xfer = _cancel(auth_client, _planned("transfer", seed_user, seed_periods_today))
        side = xfer.from_account_id

        page = page_of(auth_client, xfer, f"?leg_account_id={side}")

        assert press(page, "Save").posted["leg_account_id"] == [str(side)]
        assert set(re.findall(r'hx-target="([^"]*)"', page)) == {
            f"#xfer-leg-{xfer.id}-{side}-{xfer.pay_period_id}",
        }
        answer = _send(auth_client, press(page, _UNDO))
        assert answer.status_code == 200
        cell = answer.get_data(as_text=True)
        assert f'data-xfer-id="{xfer.id}" data-leg-account-id="{side}"' in cell


class TestWhatABillsCardKeeps:
    """The purchases a cancelled envelope holds, and the Delete button."""

    def test_an_envelope_lists_its_purchases_and_takes_no_more(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The reason stands where the Add form would, and the door refuses in its words."""
        row = cancelled_by_hand(db.session, envelope_with(seed_user, seed_periods_today))
        entries = f"/transactions/{row.id}/entries"
        assert f'hx-get="{entries}"' in page_of(auth_client, row)

        listed = auth_client.get(entries).get_data(as_text=True)

        assert [figure in listed for figure in ("$142.75", "$61.05", "$147.40")] == [True] * 3
        assert _TAKES_NO_MORE in said(listed)
        assert "hx-post" not in listed, "no Add form"
        refused = auth_client.post(entries, data={
            "amount": "5.00", "direction": "charge", "description": "Milk",
            "purchased_on": payday_of(seed_periods_today).isoformat(),
        })
        assert refused.status_code == 400
        assert _TAKES_NO_MORE in said(refused.get_data(as_text=True))
        assert len(purchases_of(row)) == 3

    def test_an_envelope_holding_none_has_nothing_to_list(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No empty list, and no form that would be refused."""
        row = _cancel(auth_client, _planned("envelope", seed_user, seed_periods_today))

        assert "/entries" not in page_of(auth_client, row)

    def test_a_cancelled_cash_back_row_says_where_cash_back_is_recorded(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """It takes no purchase by hand once planned again either, so it never says to undo."""
        row = _cancel(auth_client, _planned("envelope", seed_user, seed_periods_today))

        assert hand_purchase_refusal(row, item=None) == _TAKES_NO_MORE
        assert "Redeem on the card's page" in hand_purchase_refusal(
            row, item=CardItemKindEnum.CASH_BACK,
        )

    def test_deleting_it_frees_no_money_and_says_so(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A cancelled bill's $115.00 is not expected, so the question does not say it is."""
        row = _planned("bill", seed_user, seed_periods_today)
        planned = page_of(auth_client, row)
        assert "Your balance still expects $115.00 to leave for it." in planned

        page = page_of(auth_client, _cancel(auth_client, row))

        assert "It is cancelled, so your balance does not count it." in page
        assert "still expects" not in page
