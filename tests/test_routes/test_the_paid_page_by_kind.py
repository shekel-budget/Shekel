"""step#6229, ruling#6495: a paid item's page opens on its payment's boxes, with one Undo button.

The five kinds of paid item and what each page draws, as the spec's table has
it: a bill paid from a bank account, one paid on a card, money that came in, an
envelope closed from its purchases, and a transfer.  Each reads the page and
posts what the page emits: the button's own ``hx-vals`` (``_undo_button``) and
the Save's own controls (``_statement_forms.form_fields``).

**The figures**, one paycheck, every payment on its payday:

* **bill** and **card**: Electric, planned $115.00, $120.00 paid, from Checking
  or on the Visa;
* **deposit**: Paycheck, planned $2,000.00, $2,015.40 received into Checking;
* **envelope**: Groceries, planned $400.00, three purchases, $142.75 + $61.05 +
  $147.40 = $351.20, so 400.00 - 351.20 = $48.80 left;
* **transfer**: $500.00 from Checking to Savings.
"""

import html
from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transaction_service, transfer_service
from app.services.row_valuation import settled_figure
from tests._cards import add_card, add_savings
from tests._events import events_of, payment_of
from tests._every_balance import every_balance
from tests._test_helpers import (
    add_entry,
    add_txn,
    an_entered_day,
    create_transfer,
    derived_span,
    field_is_disabled,
    generate_row_of,
    make_expense_template,
    resolved_amount,
    typed,
)
from tests.test_routes._statement_forms import form_fields
from tests.test_routes._undo_button import said, undo_button

#: The paycheck ``seed_periods_today`` puts today in.
_NOW = 4
_KINDS = ("bill", "card", "deposit", "envelope", "transfer")
_BOUGHT = ("142.75", "61.05", "147.40")
_REOPEN = (
    "Reopen Groceries? Its 3 purchases stay, and the $48.80 left of its budget is held "
    "back again."
)


def _status(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def _payday(periods):
    """The first day of the paycheck holding today."""
    return derived_span(periods[_NOW]).start_date


def _row(seed_user, periods, name, amount, **facts):
    """A one-off named *name* planned at *amount* on the payday, committed."""
    row = add_txn(
        db.session, seed_user, periods[_NOW], name, Decimal(amount),
        due_date=_payday(periods), **facts,
    )
    db.session.commit()
    return row


def _envelope(seed_user, periods, bought=_BOUGHT):
    """Groceries, planned $400.00 and repeating, with *bought* purchased on the payday."""
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="400.00", name="Groceries",
            category_key="Groceries", is_envelope=True,
        ),
        periods[_NOW],
    )
    for amount in bought:
        add_entry(db.session, seed_user, row, Decimal(amount), _payday(periods))
    db.session.commit()
    return row


def _paid(row, day, *, figure=None, card=None):
    """Mark *row* paid on *day*, at *figure* and on *card* where named; commit and return it."""
    transaction_service.settle_transaction(
        row, settle_day=an_entered_day(day),
        submitted=None if figure is None else typed(Decimal(figure)),
        tender_account_id=None if card is None else card.id,
    )
    db.session.commit()
    return row


def _paid_transfer(seed_user, periods, *, left_on=None):
    """The $500.00 transfer, paid; both sides on the payday, or leaving Checking on *left_on*."""
    savings = add_savings(seed_user, observed_on=_payday(periods) - timedelta(days=30))
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, periods[_NOW], Decimal("500.00"),
        due_date=_payday(periods),
    )
    db.session.commit()
    payday = _payday(periods)
    transfer_service.settle_transfer(xfer.id, xfer.user_id, side_days=(
        transfer_service.SideDay(xfer.from_account_id, an_entered_day(left_on or payday)),
        transfer_service.SideDay(xfer.to_account_id, an_entered_day(payday)),
    ))
    db.session.commit()
    return xfer


def _one_paid(kind, seed_user, periods):
    """The paid item of *kind*, by the figures above."""
    day = _payday(periods)
    if kind == "bill":
        return _paid(_row(seed_user, periods, "Electric", "115.00"), day, figure="120.00")
    if kind == "card":
        card = add_card(seed_user)
        row = _row(seed_user, periods, "Electric", "115.00")
        transaction_service.mark_as_credit(row, day=day)
        db.session.commit()
        transaction_service.apply_requested_status(
            row, row.status_id,
            stated=transaction_service.StatedRecord(figure=typed(Decimal("120.00"))),
        )
        db.session.commit()
        assert payment_of(row).side.account_id == card.id
        return row
    if kind == "deposit":
        return _paid(
            _row(seed_user, periods, "Paycheck", "2000.00", is_income=True), day,
            figure="2015.40",
        )
    if kind == "envelope":
        return _paid(_envelope(seed_user, periods), day)
    return _paid_transfer(seed_user, periods)


def _door(item):
    """``(its page's address, its Save's address)``."""
    if isinstance(item, Transfer):
        return f"/transfers/{item.id}/full-edit", f"/transfers/instance/{item.id}"
    return f"/transactions/{item.id}/full-edit", f"/transactions/{item.id}"


def _page(client, item, query=""):
    """*item*'s page."""
    response = client.get(_door(item)[0] + query)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _save(client, item, **typed_over):
    """The page's Save as a browser posts it, *typed_over* its boxes."""
    fields = form_fields(_page(client, item), _door(item)[1], attribute="hx-patch")
    sent = [pair for pair in fields if pair[0] not in typed_over]
    return client.patch(
        _door(item)[1], data=MultiDict([*sent, *typed_over.items()]),
    )


def _fresh(item):
    """*item* read again from the database."""
    db.session.expire_all()
    return db.session.get(type(item), item.id)


def _holds_a_payment(item):
    """Whether *item* holds a payment of its own."""
    if isinstance(item, Transfer):
        return bool(events_of(item))
    return payment_of(item) is not None


def _asked(kind, day):
    """What the button of *kind* asks, its payment on *day*."""
    on = day.strftime("%b %-d")
    return {
        "bill": (
            f"Undo this payment? The $120.00 paid on {on} from Checking is removed, and "
            "Electric is waiting to be paid again at its planned $115.00."
        ),
        "card": (
            f"Undo this payment? The $120.00 paid on {on} from Visa is removed, and "
            "Electric is waiting to be paid again at its planned $115.00."
        ),
        "deposit": (
            f"Undo this deposit? The $2,015.40 received on {on} is removed, and "
            "Paycheck is waiting to be received again at its planned $2,000.00."
        ),
        "envelope": _REOPEN,
        "transfer": (
            f"Undo this payment? The $500.00 moved on {on} is removed from both "
            "accounts, and the transfer is waiting to be paid again."
        ),
    }[kind]


_BUTTONS = {
    "bill": "Undo payment", "card": "Undo payment", "deposit": "Undo deposit",
    "envelope": "Reopen", "transfer": "Undo payment",
}
#: The boxes open at once, in the order they are drawn, each label with the name it posts.
_BOXES = {
    "bill": [
        ("Amount paid", "settled_amount"), ("Paid from", "tender_account_id"),
        ("Money moved on", "settled_on"),
    ],
    "deposit": [
        ("Amount received", "settled_amount"), ("Received into", "tender_account_id"),
        ("Money moved on", "settled_on"),
    ],
    "envelope": [("Closed on", "settled_on")],
    "transfer": [
        ("Amount moved", "settled_amount"),
        ("Money moved on, Checking", "settled_on_from"),
        ("Money moved on, Savings", "settled_on_to"),
    ],
}
_BOXES["card"] = _BOXES["bill"]


class TestEachKindsPage:
    """The spec's table, one kind of paid item at a time."""

    @pytest.mark.parametrize("kind", _KINDS)
    def test_the_button_says_what_it_does(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Its word, the question it asks first, and what it posts: the page's version, no line."""
        item = _one_paid(kind, seed_user, seed_periods_today)

        button = undo_button(_page(auth_client, item))

        assert button.words == _BUTTONS[kind]
        assert button.question == _asked(kind, _payday(seed_periods_today))
        assert button.values == {"version_id": str(item.version_id), "shown_lines": ""}

    @pytest.mark.parametrize("kind", _KINDS)
    def test_the_boxes_open_at_once(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Each box in the table, live and in order, above More options; no Status box.

        A second bank account stands beside each item, so "Paid from" has a
        choice to draw.
        """
        item = _one_paid(kind, seed_user, seed_periods_today)
        if kind != "transfer":
            add_savings(seed_user)
            db.session.commit()

        page = _page(auth_client, item)
        above, _sep, _more = page.partition("More options")

        drawn = said(above)
        places = [drawn.index(label) for label, _name in _BOXES[kind]]
        assert places == sorted(places)
        for _label, name in _BOXES[kind]:
            assert f'name="{name}"' in above
            assert not field_is_disabled(page, name)
        for other in {"settled_amount", "tender_account_id"} - {
            name for _label, name in _BOXES[kind]
        }:
            assert f'name="{other}"' not in page
        assert 'name="status_id"' not in page

    @pytest.mark.parametrize("kind", _KINDS)
    def test_its_plan_is_text_and_says_how_to_change_it(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Planned, Due and Paycheck in More options, and no box for any of them."""
        item = _one_paid(kind, seed_user, seed_periods_today)

        page = _page(auth_client, item)
        more = said(page.partition("More options")[2])

        planned = {
            "deposit": "$2,000.00", "envelope": "$400.00", "transfer": "$500.00",
        }.get(kind, "$115.00")
        due = _payday(seed_periods_today).strftime("%b %-d, %Y")
        period = derived_span(seed_periods_today[_NOW]).label
        assert f"Planned {planned} Due {due} Paycheck {period} To change " in more
        assert {
            "deposit": "To change these, undo the deposit first.",
            "envelope": "To change the planned amount or the paycheck, reopen the envelope first.",
        }.get(kind, "To change these, undo the payment first.") in more
        for name in ("estimated_amount", "amount", "pay_period_id", "due_date"):
            assert f'name="{name}"' not in page

    @pytest.mark.parametrize("kind", _KINDS)
    def test_an_untouched_save_moves_nothing(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Every balance, the version and the payment as they were."""
        item = _one_paid(kind, seed_user, seed_periods_today)
        balances = every_balance(seed_user, seed_periods_today)
        version = _fresh(item).version_id

        assert _save(auth_client, item).status_code == 200

        after = _fresh(item)
        assert after.version_id == version
        assert after.status.is_settled
        assert _holds_a_payment(after) is (kind != "envelope")
        assert every_balance(seed_user, seed_periods_today) == balances

    @pytest.mark.parametrize("kind", _KINDS)
    def test_the_press_undoes_it_and_the_next_paid_starts_from_the_plan(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Undone: Projected, its payment gone, an envelope's purchases kept.

        Marked paid again with nothing typed, a bill books its planned $115.00
        and not the $120.00 undone, a paycheck $2,000.00, a transfer $500.00;
        an envelope books its purchases' $351.20 again.
        """
        item = _one_paid(kind, seed_user, seed_periods_today)

        response = undo_button(_page(auth_client, item)).press(auth_client)

        assert response.status_code == 200
        assert "Shekel-Designed-Fragment" not in response.headers
        after = _fresh(item)
        assert after.status_id == _status(StatusEnum.PROJECTED)
        assert not _holds_a_payment(after)
        assert undo_button(_page(auth_client, after)) is None
        if kind == "transfer":
            again = auth_client.post(f"/transfers/instance/{item.id}/mark-done")
        else:
            assert len(events_of(after)) == (3 if kind == "envelope" else 0)
            again = auth_client.post(f"/transactions/{item.id}/mark-done")
        assert again.status_code == 200
        assert settled_figure(_fresh(item)) == Decimal({
            "deposit": "2000.00", "envelope": "351.20", "transfer": "500.00",
        }.get(kind, "115.00"))


class TestWhatAnEnvelopeSays:
    """Reopen is for one closed from its purchases; what is left decides the rest."""

    @pytest.mark.parametrize("bought, said_of_it", [
        (("400.00",), "Its 1 purchase stays, and nothing is left of its budget to hold back."),
        (("300.00", "150.00"),
         "Its 2 purchases stay, and nothing is left of its budget to hold back."),
    ])
    def test_nothing_left_is_said_so(
        self, auth_client, seed_user, seed_periods_today, bought, said_of_it,
    ):
        """Spent whole, and overspent by $50.00: nothing to hold back, never a minus."""
        row = _paid(
            _envelope(seed_user, seed_periods_today, bought), _payday(seed_periods_today),
        )

        assert undo_button(_page(auth_client, row)).question == (
            f"Reopen Groceries? {said_of_it}"
        )

    def test_one_closed_at_its_budget_holds_a_payment(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No purchase recorded: marked paid it books its $400.00, which Undo payment removes."""
        row = _paid(
            _envelope(seed_user, seed_periods_today, ()), _payday(seed_periods_today),
        )

        page = _page(auth_client, row)

        assert undo_button(page).words == "Undo payment"
        assert "The $400.00 paid on " in undo_button(page).question
        assert "Amount paid" in said(page)
        assert "without reopening" not in said(page)

    def test_its_list_says_a_purchase_needs_no_reopening(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Under the Purchases heading of one closed from its purchases."""
        row = _one_paid("envelope", seed_user, seed_periods_today)

        assert (
            "Purchases You can add or correct a purchase here without reopening."
        ) in said(_page(auth_client, row))

    def test_reopening_a_carried_one_takes_its_money_back_out(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$48.80 carried onto the next $400.00: $448.80 there, and $400.00 after Reopen."""
        source = _envelope(seed_user, seed_periods_today)
        target = generate_row_of(source.template, seed_periods_today[_NOW + 1])
        transaction_service.settle_from_entries(
            source, settle_day=an_entered_day(_payday(seed_periods_today)), rolled_into=target,
        )
        db.session.commit()
        assert resolved_amount(_fresh(target)) == Decimal("448.80")
        button = undo_button(_page(auth_client, source))
        next_payday = derived_span(seed_periods_today[_NOW + 1]).start_date
        assert button.question == (
            f"{_REOPEN} The $48.80 it carried into the "
            f"{next_payday.strftime('%b %-d')} paycheck comes out of that paycheck. Marking "
            "it paid again does not put it back; carrying it forward again does."
        )

        assert button.press(auth_client).status_code == 200

        assert _fresh(source).rolled_into_id is None
        assert resolved_amount(_fresh(target)) == Decimal("400.00")


class TestACloseAtNothing:
    """An item closed at $0.00 holds no payment: nothing moved, on no day."""

    def test_a_bill_says_it_was_closed(self, auth_client, seed_user, seed_periods_today):
        """$0.00 typed over $120.00: its day is the day it was closed, and Undo opens it."""
        row = _one_paid("bill", seed_user, seed_periods_today)
        assert _save(auth_client, row, settled_amount="0.00").status_code == 200
        assert not events_of(_fresh(row)), "CONTROL: no payment is left"

        page = _page(auth_client, row)
        button = undo_button(page)

        assert "Closed on" in said(page)
        assert "Money moved on" not in said(page)
        assert button.words == "Undo payment"
        assert button.question == (
            "Undo this payment? Electric was closed at $0.00, and it is waiting to be "
            "paid again at its planned $115.00."
        )
        assert button.press(auth_client).status_code == 200
        assert _fresh(row).status_id == _status(StatusEnum.PROJECTED)

    def test_another_account_needs_the_amount_that_moved(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """"Paid from" alone is told so in words; with $118.00 beside it Savings paid it."""
        savings = add_savings(
            seed_user, observed_on=_payday(seed_periods_today) - timedelta(days=30),
        )
        row = _one_paid("bill", seed_user, seed_periods_today)
        assert _save(auth_client, row, settled_amount="0.00").status_code == 200

        refused = _save(auth_client, row, tender_account_id=str(savings.id))

        assert refused.status_code == 400
        assert (
            "Electric was closed at $0.00, so it has no payment to move to Savings. Type "
            "the amount that moved too."
        ) in html.unescape(refused.get_data(as_text=True))
        assert not events_of(_fresh(row))

        assert _save(
            auth_client, row, tender_account_id=str(savings.id), settled_amount="118.00",
        ).status_code == 200
        payment = payment_of(_fresh(row))
        assert (payment.side.account_id, payment.amount) == (savings.id, Decimal("118.00"))

    def test_a_transfer_says_it_was_closed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$0.00 typed over $500.00: neither side holds a record, and Undo opens it."""
        xfer = _one_paid("transfer", seed_user, seed_periods_today)
        assert _save(auth_client, xfer, settled_amount="0.00").status_code == 200
        assert not _holds_a_payment(_fresh(xfer)), "CONTROL: no payment is left"

        button = undo_button(_page(auth_client, xfer))

        assert button.question == (
            "Undo this payment? It was closed at $0.00, and the transfer is waiting to "
            "be paid again."
        )
        assert button.press(auth_client).status_code == 200
        assert _fresh(xfer).status_id == _status(StatusEnum.PROJECTED)


class TestATransfersOwnWords:
    """Its two days, its context line, and the cell its page was opened from."""

    def test_two_days_are_both_named(self, auth_client, seed_user, seed_periods_today):
        """It left Checking three days before the payday and reached Savings on it."""
        payday = _payday(seed_periods_today)
        xfer = _paid_transfer(
            seed_user, seed_periods_today, left_on=payday - timedelta(days=3),
        )

        assert undo_button(_page(auth_client, xfer)).question == (
            "Undo this payment? The $500.00 that left Checking on "
            f"{(payday - timedelta(days=3)).strftime('%b %-d')} and reached Savings on "
            f"{payday.strftime('%b %-d')} is removed from both accounts, and the transfer "
            "is waiting to be paid again."
        )

    def test_its_context_line(self, auth_client, seed_user, seed_periods_today):
        """What moved where, the paycheck, the status and the due date."""
        payday = _payday(seed_periods_today)
        xfer = _one_paid("transfer", seed_user, seed_periods_today)

        assert (
            f"Checking to Savings · {derived_span(seed_periods_today[_NOW]).label} · Paid "
            f"· Due {payday.strftime('%-m/%-d')}"
        ) in said(_page(auth_client, xfer))

    @pytest.mark.parametrize("side", ["from_account_id", "to_account_id"])
    def test_from_a_grid_cell_the_answer_is_that_cell(
        self, auth_client, seed_user, seed_periods_today, side,
    ):
        """The leg's account rides the press; the answer is its cell, and the grid reloads."""
        xfer = _one_paid("transfer", seed_user, seed_periods_today)
        leg = getattr(xfer, side)

        button = undo_button(_page(auth_client, xfer, f"?leg_account_id={leg}"))
        response = button.press(auth_client)

        assert button.values["leg_account_id"] == str(leg)
        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert f'data-leg-account-id="{leg}"' in response.get_data(as_text=True)
        assert not _holds_a_payment(_fresh(xfer))


class TestARepeatingBill:
    """Its due date comes from how it repeats, which no undo opens."""

    def test_its_page_says_where_the_date_is_changed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The amount and the paycheck by the undo, the date by its repeats; no category."""
        row = _paid(
            generate_row_of(
                make_expense_template(db.session, seed_user, amount="115.00", name="Electric"),
                seed_periods_today[_NOW],
            ),
            _payday(seed_periods_today),
        )

        page = _page(auth_client, row)

        assert (
            "To change the planned amount or the paycheck, undo the payment first. The due "
            "date comes from how this repeats: change it there to move every one."
        ) in said(page)
        assert 'name="category_id"' not in page


class TestAnItemNotPaid:
    """No Undo button, and the Status box it always had."""

    @pytest.mark.parametrize("member", [StatusEnum.PROJECTED, StatusEnum.CANCELLED])
    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_its_status_box_stays(
        self, auth_client, seed_user, seed_periods_today, kind, member,
    ):
        """Projected or Cancelled: the Status box, live, and no button."""
        item = _one_paid(kind, seed_user, seed_periods_today)
        assert undo_button(_page(auth_client, item)).press(auth_client).status_code == 200
        if member is StatusEnum.CANCELLED:
            assert auth_client.post(f"{_door(item)[1]}/cancel").status_code == 200
        assert _fresh(item).status_id == _status(member)

        page = _page(auth_client, item)

        assert undo_button(page) is None
        assert not field_is_disabled(page, "status_id")
        assert ("Set Status to Projected to change its" in said(page)) is (
            member is StatusEnum.CANCELLED
        )


class TestAnUndoThatWouldBeRefused:
    """The reason stands where the button would, and a hand-made press meets the same words."""

    def test_an_envelope_whose_leftover_was_spent(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Its $48.80 went into an envelope already paid: that one first."""
        source = _envelope(seed_user, seed_periods_today)
        target = generate_row_of(source.template, seed_periods_today[_NOW + 1])
        transaction_service.settle_from_entries(
            source, settle_day=an_entered_day(_payday(seed_periods_today)), rolled_into=target,
        )
        _paid(target, _payday(seed_periods_today))

        page = _page(auth_client, source)

        assert undo_button(page) is None
        assert "Undo or reopen that one first" in said(page)
        assert "reopen the envelope first" not in said(page), "it would be refused"
        refused = auth_client.post(
            f"/transactions/{source.id}/undo-payment",
            data={"version_id": str(source.version_id), "shown_lines": ""},
        )
        assert refused.status_code == 400
        assert "Undo or reopen that one first" in html.unescape(
            refused.get_data(as_text=True),
        )
        after = _fresh(source)
        assert after.status.is_settled
        assert after.rolled_into_id == target.id


class TestTheDoorsGrade:
    """What each door refuses before it undoes anything."""

    @pytest.mark.parametrize("corrected", ["amount", "day", "account"])
    def test_a_page_drawn_before_a_correction_is_refused(
        self, auth_client, seed_user, seed_periods_today, corrected,
    ):
        """Another tab corrects what the question names: 409, the payment as corrected."""
        row = _one_paid("bill", seed_user, seed_periods_today)
        savings = add_savings(
            seed_user, observed_on=_payday(seed_periods_today) - timedelta(days=30),
        )
        db.session.commit()
        stale = undo_button(_page(auth_client, row))
        day_before = _payday(seed_periods_today) - timedelta(days=1)
        name, value = {
            "amount": ("settled_amount", "121.00"),
            "day": ("settled_on", day_before.isoformat()),
            "account": ("tender_account_id", str(savings.id)),
        }[corrected]
        before = _payment_of(row)
        assert _save(auth_client, row, **{name: value}).status_code == 200
        kept = _payment_of(row)
        assert kept != before, "CONTROL: the other tab corrected it"

        response = stale.press(auth_client)

        assert response.status_code == 409
        assert _payment_of(row) == kept
        assert _fresh(row).status.is_settled

    def test_a_transfers_page_drawn_before_a_correction_is_refused(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$505.00 typed in another tab: 409, both sides at $505.00."""
        xfer = _one_paid("transfer", seed_user, seed_periods_today)
        stale = undo_button(_page(auth_client, xfer))
        assert _save(auth_client, xfer, settled_amount="505.00").status_code == 200

        response = stale.press(auth_client)

        assert response.status_code == 409
        after = _fresh(xfer)
        assert after.status.is_settled
        assert settled_figure(after) == Decimal("505.00")
        assert _holds_a_payment(after)

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_a_press_naming_no_version_is_refused(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """422, and still paid: no page posts it."""
        item = _one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(_page(auth_client, item))
        del button.values["version_id"]

        assert button.press(auth_client).status_code == 422
        assert _holds_a_payment(_fresh(item))

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_a_second_press_is_refused(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """The same button twice (a double click): the second is out of date, still a plan."""
        item = _one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(_page(auth_client, item))
        assert button.press(auth_client).status_code == 200

        assert button.press(auth_client).status_code == 409
        assert _fresh(item).status_id == _status(StatusEnum.PROJECTED)

    @pytest.mark.parametrize("member", [StatusEnum.PROJECTED, StatusEnum.CANCELLED])
    def test_a_transfer_not_paid_is_refused_in_words(
        self, auth_client, seed_user, seed_periods_today, member,
    ):
        """Posted by hand on a transfer not paid: 400, its status as it was."""
        xfer = create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user),
            seed_periods_today[_NOW], Decimal("500.00"), name="Rainy day",
        )
        db.session.commit()
        if member is StatusEnum.CANCELLED:
            assert auth_client.post(
                f"/transfers/instance/{xfer.id}/cancel",
            ).status_code == 200

        response = auth_client.post(
            f"/transfers/instance/{xfer.id}/undo-payment",
            data={"version_id": str(_fresh(xfer).version_id), "shown_lines": ""},
        )

        assert response.status_code == 400
        assert (
            f"Rainy day is {member.value.lower()}, so there is no payment to undo."
        ) in html.unescape(response.get_data(as_text=True))
        assert _fresh(xfer).status_id == _status(member)

    def test_a_deleted_transfer_is_not_there(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Deleted in another tab, kept as a hidden plan: 404, and it stays hidden."""
        xfer = _one_paid("transfer", seed_user, seed_periods_today)
        button = undo_button(_page(auth_client, xfer))
        transfer_service.delete_transfer(xfer.id, xfer.user_id, soft=True)
        db.session.commit()
        button.values["version_id"] = str(_fresh(xfer).version_id)

        response = button.press(auth_client)

        assert (response.status_code, response.data) == (404, b"Not found")
        assert _fresh(xfer).is_deleted

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_another_owner_is_told_it_is_not_there(
        self, auth_client, second_auth_client, seed_user, seed_periods_today, kind,
    ):
        """404 with the door's own words, the payment standing; the owner's press then works."""
        item = _one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(_page(auth_client, item))

        response = button.press(second_auth_client)

        assert (response.status_code, response.data) == (404, b"Not found")
        assert _holds_a_payment(_fresh(item))
        assert button.press(auth_client).status_code == 200, "CONTROL: the door is there"


def _payment_of(row):
    """*row*'s one payment as ``(amount, account, day)``, read fresh."""
    paid = payment_of(_fresh(row))
    return paid.amount, paid.side.account_id, paid.happened_on
