"""step#6229, ruling#6495: a paid item's window has one Undo button, and Edit corrects it.

What happened heads it, and its payment's boxes are behind Edit (step#7758's decision, which
departs from ruling#6495 there).  The five kinds of paid item: a bill paid from a bank
account, one paid on a card, money that came in, an envelope closed from its purchases, and
a transfer.  Each reads the page and
posts what the page emits, by its Undo (``_undo_button``) or its Save
(``_statement_forms.form_fields``); what an Undo does with what is typed is
``test_an_undo_saves_what_the_page_holds``'s.

The figures are ``_paid_items``'.
"""

import html
from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transaction_service, transfer_service
from app.services.row_valuation import settled_figure
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from tests._cards import add_savings
from tests._events import events_of, payment_of
from tests._every_balance import every_balance
from tests._form_controls import press
from tests._test_helpers import (
    an_entered_day,
    create_transfer,
    derived_span,
    field_is_disabled,
    generate_row_of,
    make_expense_template,
    resolved_amount,
)
from tests.test_routes._paid_items import (
    KINDS,
    NOW,
    doors_of,
    envelope_with,
    fresh,
    holds_a_payment,
    mark_paid,
    one_paid,
    page_of,
    paid_transfer,
    payday_of,
    save_page,
    status_id_of,
)
from tests.test_routes._undo_button import said, undo_button

_REOPEN = (
    "Reopen Groceries? Its 3 purchases stay, and the $48.80 left of its budget is held "
    "back again."
)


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
    "bill": "Undo", "card": "Undo", "deposit": "Undo", "envelope": "Reopen", "transfer": "Undo",
}
#: What each window says happened, above every box: the day filled in by :func:`_happened`.
_HAPPENED = {
    "bill": "$120.00 planned $115.00 Paid {day}",
    "card": "$120.00 planned $115.00 On your credit card {day}",
    "deposit": "$2,015.40 planned $2,000.00 Received {day}",
    "envelope": "$351.20 spent, $48.80 under plan",
    "transfer": "$500.00 Paid {day}",
}
#: The boxes Edit opens, in the order they are drawn, each label with the name it posts.
_BOXES = {
    "bill": [
        ("Amount paid", "settled_amount"), ("Paid on", "settled_on"),
        ("From", "tender_account_id"),
    ],
    "deposit": [
        ("Amount received", "settled_amount"), ("Received on", "settled_on"),
        ("Into", "tender_account_id"),
    ],
    "envelope": [("Closed on", "settled_on")],
    "transfer": [
        ("Amount moved", "settled_amount"),
        ("Left Checking on", "settled_on_from"),
        ("Reached Savings on", "settled_on_to"),
    ],
}
_BOXES["card"] = _BOXES["bill"]


def _edit_of(page):
    """The part of a window its Edit opens, and all that is drawn above it."""
    above, opens, edit = page.partition('-edit" data-fold-body hidden>')
    assert opens, "the window has no Edit"
    return edit, above


class TestEachKindsPage:
    """The spec's table, one kind of paid item at a time."""

    @pytest.mark.parametrize("kind", KINDS)
    def test_the_button_says_what_it_does(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Its word, the question it asks first, and what it posts: Save's boxes and its act."""
        item = one_paid(kind, seed_user, seed_periods_today)

        page = page_of(auth_client, item)
        button = undo_button(page)

        assert button.words == _BUTTONS[kind]
        assert button.question == _asked(kind, payday_of(seed_periods_today))
        save = press(page, "Save")
        assert button.action == save.door
        assert MultiDict(button.values) == MultiDict(save.posted | {"act": "undo"})
        assert button.values["version_id"] == str(item.version_id)

    @pytest.mark.parametrize("kind", KINDS)
    def test_it_says_what_happened_and_edit_corrects_it(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """The amount and the day head it as words; each box in the table is behind Edit.

        A second bank account stands beside each item, so the account has a choice to draw.
        """
        item = one_paid(kind, seed_user, seed_periods_today)
        if kind != "transfer":
            add_savings(seed_user)
            db.session.commit()

        page = page_of(auth_client, item)
        edit, above = _edit_of(page)

        assert _HAPPENED[kind].format(
            day=payday_of(seed_periods_today).strftime("%b %-d"),
        ) in said(above)
        drawn = said(edit)
        places = [drawn.index(label) for label, _name in _BOXES[kind]]
        assert places == sorted(places)
        for _label, name in _BOXES[kind]:
            assert f'name="{name}"' in edit and f'name="{name}"' not in above
            assert not field_is_disabled(page, name)
        for other in {"settled_amount", "tender_account_id"} - {
            name for _label, name in _BOXES[kind]
        }:
            assert f'name="{other}"' not in page
        assert 'name="status_id"' not in page

    @pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "transfer"])
    def test_the_day_box_holds_the_day_it_was_paid(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """The day its money moved, or for an envelope the day it was closed: never empty."""
        item = one_paid(kind, seed_user, seed_periods_today)

        save = press(page_of(auth_client, item), "Save")

        assert save.posted["settled_on"] == [payday_of(seed_periods_today).isoformat()]

    @pytest.mark.parametrize("kind", KINDS)
    def test_its_plan_is_text_and_says_how_to_change_it(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Planned, Due and Paycheck behind Edit, and no box for any of them.

        An envelope's window holds one amount box all the same, a new purchase's.
        """
        item = one_paid(kind, seed_user, seed_periods_today)

        page = page_of(auth_client, item)
        edit = _edit_of(page)[0]
        more = said(edit)

        planned = {
            "deposit": "$2,000.00", "envelope": "$400.00", "transfer": "$500.00",
        }.get(kind, "$115.00")
        due = payday_of(seed_periods_today).strftime("%b %-d, %Y")
        period = derived_span(seed_periods_today[NOW]).label
        assert f"Planned {planned} Due {due} Paycheck {period} To change " in more
        assert {
            "deposit": "To change these, undo the deposit first.",
            "envelope": "To change the planned amount or the paycheck, reopen the envelope first.",
        }.get(kind, "To change these, undo the payment first.") in more
        for name in ("estimated_amount", "pay_period_id", "due_date"):
            assert f'name="{name}"' not in page
        assert 'name="amount"' not in (edit if kind == "envelope" else page)

    @pytest.mark.parametrize("kind", KINDS)
    def test_an_untouched_save_moves_nothing(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Every balance, the version and the payment as they were."""
        item = one_paid(kind, seed_user, seed_periods_today)
        balances = every_balance(seed_user, seed_periods_today)
        version = fresh(item).version_id

        assert save_page(auth_client, item).status_code == 200

        after = fresh(item)
        assert after.version_id == version
        assert after.status.is_settled
        assert holds_a_payment(after) is (kind != "envelope")
        assert every_balance(seed_user, seed_periods_today) == balances

    @pytest.mark.parametrize("kind", KINDS)
    def test_the_press_undoes_it_and_the_next_paid_starts_from_the_plan(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Undone: Projected, its payment gone, an envelope's purchases kept.

        Marked paid again with nothing typed, a bill books its planned $115.00
        and not the $120.00 undone, a paycheck $2,000.00, a transfer $500.00;
        an envelope books its purchases' $351.20 again.
        """
        item = one_paid(kind, seed_user, seed_periods_today)

        response = undo_button(page_of(auth_client, item)).press(auth_client)

        assert response.status_code == 200
        assert "Shekel-Designed-Fragment" not in response.headers
        after = fresh(item)
        assert after.status_id == status_id_of(StatusEnum.PROJECTED)
        assert not holds_a_payment(after)
        assert undo_button(page_of(auth_client, after)) is None
        if kind == "transfer":
            again = auth_client.post(f"/transfers/instance/{item.id}/mark-done")
        else:
            assert len(events_of(after)) == (3 if kind == "envelope" else 0)
            again = auth_client.post(f"/transactions/{item.id}/mark-done")
        assert again.status_code == 200
        assert settled_figure(fresh(item)) == Decimal({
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
        row = mark_paid(
            envelope_with(seed_user, seed_periods_today, bought), payday_of(seed_periods_today),
        )

        assert undo_button(page_of(auth_client, row)).question == (
            f"Reopen Groceries? {said_of_it}"
        )

    def test_one_closed_at_its_budget_holds_a_payment(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No purchase recorded: closed it books its $400.00, which Undo removes."""
        row = mark_paid(
            envelope_with(seed_user, seed_periods_today, ()), payday_of(seed_periods_today),
        )

        page = page_of(auth_client, row)

        assert undo_button(page).words == "Undo"
        assert "The $400.00 paid on " in undo_button(page).question
        assert "Amount paid" in said(page)

    def test_reopening_a_carried_one_takes_its_money_back_out(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$48.80 carried onto the next $400.00: $448.80 there, and $400.00 after Reopen."""
        source = envelope_with(seed_user, seed_periods_today)
        target = generate_row_of(source.template, seed_periods_today[NOW + 1])
        transaction_service.settle_from_entries(
            source, settle_day=an_entered_day(payday_of(seed_periods_today)), rolled_into=target,
        )
        db.session.commit()
        assert resolved_amount(fresh(target)) == Decimal("448.80")
        button = undo_button(page_of(auth_client, source))
        next_payday = derived_span(seed_periods_today[NOW + 1]).start_date
        assert button.question == (
            f"{_REOPEN} The $48.80 it carried into the "
            f"{next_payday.strftime('%b %-d')} paycheck comes out of that paycheck. Marking "
            "it paid again does not put it back; carrying it forward again does."
        )

        assert button.press(auth_client).status_code == 200

        assert fresh(source).rolled_into_id is None
        assert resolved_amount(fresh(target)) == Decimal("400.00")


class TestACloseAtNothing:
    """An item closed at $0.00 holds no payment: nothing moved, on no day."""

    def test_a_bill_says_it_was_closed(self, auth_client, seed_user, seed_periods_today):
        """$0.00 typed over $120.00: its day is the day it was closed, and Undo opens it."""
        row = one_paid("bill", seed_user, seed_periods_today)
        assert save_page(auth_client, row, settled_amount="0.00").status_code == 200
        assert not events_of(fresh(row)), "CONTROL: no payment is left"

        page = page_of(auth_client, row)
        button = undo_button(page)

        assert "Closed on" in said(page)
        assert "Closed at $0.00" in said(page)
        assert "Paid on" not in said(page)
        assert press(page, "Save").posted["settled_on"] == [
            payday_of(seed_periods_today).isoformat(),
        ]
        assert button.words == "Undo"
        assert button.question == (
            "Undo this payment? Electric was closed at $0.00, and it is waiting to be "
            "paid again at its planned $115.00."
        )
        assert button.press(auth_client).status_code == 200
        assert fresh(row).status_id == status_id_of(StatusEnum.PROJECTED)

    def test_another_account_needs_the_amount_that_moved(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """"Paid from" alone is told so in words; with $118.00 beside it Savings paid it."""
        savings = add_savings(
            seed_user, observed_on=payday_of(seed_periods_today) - timedelta(days=30),
        )
        row = one_paid("bill", seed_user, seed_periods_today)
        assert save_page(auth_client, row, settled_amount="0.00").status_code == 200

        refused = save_page(auth_client, row, tender_account_id=str(savings.id))

        assert refused.status_code == 400
        assert (
            "Electric was closed at $0.00, so it has no payment to move to Savings. Type "
            "the amount that moved too."
        ) in html.unescape(refused.get_data(as_text=True))
        assert not events_of(fresh(row))

        assert save_page(
            auth_client, row, tender_account_id=str(savings.id), settled_amount="118.00",
        ).status_code == 200
        payment = payment_of(fresh(row))
        assert (payment.side.account_id, payment.amount) == (savings.id, Decimal("118.00"))

    def test_a_transfer_says_it_was_closed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$0.00 typed over $500.00: neither side holds a record, and Undo opens it."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        assert save_page(auth_client, xfer, settled_amount="0.00").status_code == 200
        assert not holds_a_payment(fresh(xfer)), "CONTROL: no payment is left"

        button = undo_button(page_of(auth_client, xfer))

        assert button.question == (
            "Undo this payment? It was closed at $0.00, and the transfer is waiting to "
            "be paid again."
        )
        assert button.press(auth_client).status_code == 200
        assert fresh(xfer).status_id == status_id_of(StatusEnum.PROJECTED)


class TestATransfersOwnWords:
    """Its two days, what heads it, and the cell its page was opened from."""

    def test_two_days_are_both_named(self, auth_client, seed_user, seed_periods_today):
        """It left Checking three days before the payday and reached Savings on it."""
        payday = payday_of(seed_periods_today)
        xfer = paid_transfer(
            seed_user, seed_periods_today, left_on=payday - timedelta(days=3),
        )

        assert undo_button(page_of(auth_client, xfer)).question == (
            "Undo this payment? The $500.00 that left Checking on "
            f"{(payday - timedelta(days=3)).strftime('%b %-d')} and reached Savings on "
            f"{payday.strftime('%b %-d')} is removed from both accounts, and the transfer "
            "is waiting to be paid again."
        )

    @pytest.mark.parametrize("name, goes", [
        ("Checking to Savings", ""), ("For the roof", "Checking to Savings "),
    ])
    def test_where_it_goes_is_said_once(
        self, auth_client, seed_user, seed_periods_today, name, goes,
    ):
        """Under its name, unless that is its name already."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        xfer.name = name
        db.session.commit()

        assert said(page_of(auth_client, xfer)).startswith(f"{name} {goes}$500.00 Paid ")

    @pytest.mark.parametrize("side", ["from_account_id", "to_account_id"])
    def test_from_a_grid_cell_the_answer_is_that_cell(
        self, auth_client, seed_user, seed_periods_today, side,
    ):
        """The leg's account rides the press; the answer is its cell, and the grid reloads."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        leg = getattr(xfer, side)

        button = undo_button(page_of(auth_client, xfer, f"?leg_account_id={leg}"))
        response = button.press(auth_client)

        assert button.values["leg_account_id"] == str(leg)
        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert f'data-leg-account-id="{leg}"' in response.get_data(as_text=True)
        assert not holds_a_payment(fresh(xfer))


class TestARepeatingBill:
    """Its due date comes from how it repeats, which no undo opens."""

    def test_its_page_says_where_the_date_is_changed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The amount and the paycheck by the undo, the date by its repeats; no category."""
        row = mark_paid(
            generate_row_of(
                make_expense_template(db.session, seed_user, amount="115.00", name="Electric"),
                seed_periods_today[NOW],
            ),
            payday_of(seed_periods_today),
        )

        page = page_of(auth_client, row)

        assert (
            "To change the planned amount or the paycheck, undo the payment first. The due "
            "date comes from how this repeats: change it there to move every one."
        ) in said(page)
        assert 'name="category_id"' not in page


class TestAnItemNotPaid:
    """No Undo button, and the one that pays it.

    A cancelled one's card is ``test_a_cancelled_items_card``'s (ruling#6686).
    """

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_it_is_offered_its_payment_again(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """Planned again: its main act, and nothing to undo."""
        item = one_paid(kind, seed_user, seed_periods_today)
        assert undo_button(page_of(auth_client, item)).press(auth_client).status_code == 200
        assert fresh(item).status_id == status_id_of(StatusEnum.PROJECTED)

        page = page_of(auth_client, item)

        assert undo_button(page) is None
        says = {"bill": "Paid from Checking", "transfer": "Mark paid"}[kind]
        assert press(page, says).posted["act"] == ["paid"]


class TestAnUndoThatWouldBeRefused:
    """The reason stands where the button would, and a hand-made press meets the same words."""

    def test_an_envelope_whose_leftover_was_spent(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Its $48.80 went into an envelope already paid: that one first."""
        source = envelope_with(seed_user, seed_periods_today)
        target = generate_row_of(source.template, seed_periods_today[NOW + 1])
        transaction_service.settle_from_entries(
            source, settle_day=an_entered_day(payday_of(seed_periods_today)), rolled_into=target,
        )
        mark_paid(target, payday_of(seed_periods_today))

        page = page_of(auth_client, source)

        assert undo_button(page) is None
        assert "Undo or reopen that one first" in said(page)
        assert "reopen the envelope first" not in said(page), "it would be refused"
        refused = auth_client.patch(doors_of(source)[1], data={
            "act": "undo", "version_id": str(source.version_id),
        })
        assert refused.status_code == 400
        assert "Undo or reopen that one first" in html.unescape(
            refused.get_data(as_text=True),
        )
        after = fresh(source)
        assert after.status.is_settled
        assert after.rolled_into_id == target.id


class TestTheDoorsGrade:
    """What each door refuses before it undoes anything."""

    @pytest.mark.parametrize("corrected", ["amount", "day", "account"])
    def test_a_page_drawn_before_a_correction_is_refused(
        self, auth_client, seed_user, seed_periods_today, corrected,
    ):
        """Another tab corrects what the question names: 409, the payment as corrected."""
        row = one_paid("bill", seed_user, seed_periods_today)
        savings = add_savings(
            seed_user, observed_on=payday_of(seed_periods_today) - timedelta(days=30),
        )
        db.session.commit()
        stale = undo_button(page_of(auth_client, row))
        day_before = payday_of(seed_periods_today) - timedelta(days=1)
        name, value = {
            "amount": ("settled_amount", "121.00"),
            "day": ("settled_on", day_before.isoformat()),
            "account": ("tender_account_id", str(savings.id)),
        }[corrected]
        before = _payment_of(row)
        assert save_page(auth_client, row, **{name: value}).status_code == 200
        kept = _payment_of(row)
        assert kept != before, "CONTROL: the other tab corrected it"

        response = stale.press(auth_client)

        assert response.status_code == 409
        assert _payment_of(row) == kept
        assert fresh(row).status.is_settled

    def test_a_transfers_page_drawn_before_a_correction_is_refused(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$505.00 typed in another tab: 409, both sides at $505.00."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        stale = undo_button(page_of(auth_client, xfer))
        assert save_page(auth_client, xfer, settled_amount="505.00").status_code == 200

        response = stale.press(auth_client)

        assert response.status_code == 409
        after = fresh(xfer)
        assert after.status.is_settled
        assert settled_figure(after) == Decimal("505.00")
        assert holds_a_payment(after)

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_a_press_naming_no_version_is_refused(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """422, and still paid: no page posts it."""
        item = one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(page_of(auth_client, item))
        del button.values["version_id"]

        assert button.press(auth_client).status_code == 422
        assert holds_a_payment(fresh(item))

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_a_second_press_is_refused(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """The same button twice (a double click): the second is out of date, still a plan."""
        item = one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(page_of(auth_client, item))
        assert button.press(auth_client).status_code == 200

        assert button.press(auth_client).status_code == 409
        assert fresh(item).status_id == status_id_of(StatusEnum.PROJECTED)

    @pytest.mark.parametrize("member", [StatusEnum.PROJECTED, StatusEnum.CANCELLED])
    def test_a_transfer_not_paid_is_refused_in_words(
        self, auth_client, seed_user, seed_periods_today, member,
    ):
        """Posted by hand on a transfer not paid: 400, its status as it was."""
        xfer = create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user),
            seed_periods_today[NOW], Decimal("500.00"), name="Rainy day",
        )
        db.session.commit()
        if member is StatusEnum.CANCELLED:
            assert auth_client.post(
                f"/transfers/instance/{xfer.id}/cancel",
            ).status_code == 200

        response = auth_client.patch(doors_of(xfer)[1], data={
            "act": "undo", "version_id": str(fresh(xfer).version_id),
        })

        assert response.status_code == 400
        assert (
            f"Rainy day is {member.value.lower()}, so there is no payment to undo."
        ) in html.unescape(response.get_data(as_text=True))
        assert fresh(xfer).status_id == status_id_of(member)

    def test_a_deleted_transfer_is_not_there(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Deleted in another tab: 404, and it stays gone."""
        xfer = one_paid("transfer", seed_user, seed_periods_today)
        button = undo_button(page_of(auth_client, xfer))
        xfer_id = xfer.id
        transfer_service.delete_transfer(xfer_id, xfer.user_id)
        db.session.commit()

        response = button.press(auth_client)

        assert (response.status_code, response.data) == (404, b"Not found")
        assert db.session.get(Transfer, xfer_id) is None

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_another_owner_is_told_it_is_not_there(
        self, auth_client, second_auth_client, seed_user, seed_periods_today, kind,
    ):
        """404 with the door's own words, the payment standing; the owner's press then works."""
        item = one_paid(kind, seed_user, seed_periods_today)
        button = undo_button(page_of(auth_client, item))

        response = button.press(second_auth_client)

        assert response.status_code == 404
        assert {"bill": ROW_NO_LONGER_EXISTS_MSG, "transfer": "Not found"}[kind] in (
            response.get_data(as_text=True)
        )
        assert holds_a_payment(fresh(item))
        assert button.press(auth_client).status_code == 200, "CONTROL: the door is there"


def _payment_of(row):
    """*row*'s one payment as ``(amount, account, day)``, read fresh."""
    paid = payment_of(fresh(row))
    return paid.amount, paid.side.account_id, paid.happened_on
