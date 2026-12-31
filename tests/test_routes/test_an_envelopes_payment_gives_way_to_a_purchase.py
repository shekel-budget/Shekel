"""An envelope's payment and its purchases: what each order of the two does (step#6239).

step#6229 refused both, since the envelope would have been counted twice.  Purchases first, and
a figure typed over them is refused still; a payment first, and the purchase takes its place
(**ruling#7829**), so the envelope is never counted twice.

One `$100.00` Groceries envelope, placed once, on Checking.  Each case presses
the app's own doors and then reads what the envelope holds.
"""

from __future__ import annotations

import html
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.services import entry_service, transaction_service
from app.services.row_valuation import settled_figure
from app.utils.dates import day_with_year_if_not_this
from tests._empty import EMPTY_TUPLE
from tests._events import Kind, event_of, payment_of, purchases_of, shown, unmatched
from tests._test_helpers import one_off_row_of, leftover_answer_for
from tests.test_routes._undo_button import undo_button


def _groceries(seed_user, period):
    """A `$100.00` Groceries envelope, a one-off in *period*, unpaid and empty."""
    row = one_off_row_of(
        period, name="Groceries", amount="100.00",
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        category_id=seed_user["categories"]["Groceries"].id,
        is_envelope=True,
    )
    db.session.commit()
    return row


def _save(client, row, **fields):
    """Save *row*'s edit card with *fields*, at the version the page was drawn from."""
    return client.patch(
        f"/transactions/{row.id}", data={"version_id": row.version_id, **fields},
    )


def _said(response):
    """Return *response*'s text unescaped, with its whitespace collapsed."""
    return " ".join(html.unescape(response.data.decode()).split())


def test_a_figure_typed_over_purchases_is_refused_and_so_is_tracking_off(
    app, auth_client, seed_user, seed_periods,
):
    """`$40.00` bought, Paid, made a bill, `$75.00` typed: each refused, still `$40.00`.

    The purchase it holds is its figure.  Turning its tracking off was saved until
    step#6530, whose Decision on finding#6570 refuses it in a paycheck that holds
    purchases, alone and in one save with a figure.
    """
    with app.app_context():
        row = _groceries(seed_user, seed_periods[0])
        entry_service.create_entry(
            row.id, seed_user["user"].id,
            entry_service.EntryDetails(
                figure=Decimal("40.00"), description="Kroger",
                purchased_on=seed_periods[0].start_date,
            ),
        )
        db.session.commit()
        transaction_service.settle_transaction(row)
        db.session.commit()

        together = _save(
            auth_client, row, leftover_answer_id=leftover_answer_for(), settled_amount="75.00",
        )
        assert together.status_code == 400
        db.session.expire_all()
        assert row.tracks_purchases, "a refused save writes none of itself"

        unticked = _save(auth_client, row, leftover_answer_id=leftover_answer_for())
        assert unticked.status_code == 400
        for refused in (together, unticked):
            assert (
                '"Groceries" holds purchases in the '
                f"{day_with_year_if_not_this(seed_periods[0].start_date)} "
                'paycheck, so it can be "Unpaid until paid" from the '
                f"{day_with_year_if_not_this(seed_periods[1].start_date)} "
                "paycheck on, not before."
            ) in _said(refused)

        typed_alone = _save(auth_client, row, settled_amount="75.00")
        assert typed_alone.status_code == 400
        assert (
            "This row's actual comes from the purchases recorded against "
            "it, so an amount typed here would be discarded."
        ) in _said(typed_alone)
        db.session.expire_all()
        assert row.tracks_purchases
        assert settled_figure(row) == Decimal("40.00")
        assert payment_of(row) is None
        assert [bought.amount for bought in purchases_of(row)] == [Decimal("40.00")]


def _closed_at_one_amount(seed_user, period):
    """The `$100.00` Groceries envelope, Paid with nothing bought: one `$100.00` payment."""
    row = _groceries(seed_user, period)
    transaction_service.settle_transaction(row)
    db.session.commit()
    assert event_of(row).kind is Kind.PAYMENT, "precondition: paid as one payment"
    assert event_of(row).amount == Decimal("100.00")
    return row


def _add(client, row, period, amount="40.00"):
    """Send the popup's add form: *amount* at Kroger, on *period*'s first day."""
    answer = client.post(f"/transactions/{row.id}/entries?host=", data={
        "amount": amount, "direction": entry_service.CHARGE, "description": "Kroger",
        "purchased_on": period.start_date.isoformat(),
    })
    db.session.expire_all()
    return answer


def test_a_purchase_takes_the_place_of_the_payment(app, auth_client, seed_user, seed_periods):
    """Empty, Paid as one `$100.00` payment, then `$40.00` bought: `$40.00`, and still Paid.

    A second one of `$25.00` joins it: `$65.00`.
    """
    with app.app_context():
        row = _closed_at_one_amount(seed_user, seed_periods[0])

        assert _add(auth_client, row, seed_periods[0]).status_code == 200
        assert settled_figure(row) == Decimal("40.00")
        assert [one.amount for one in purchases_of(row)] == [Decimal("40.00")]
        assert payment_of(row) is None
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)

        assert _add(auth_client, row, seed_periods[0], "25.00").status_code == 200
        assert settled_figure(row) == Decimal("65.00")


def test_the_popup_is_drawn_again_whole(app, auth_client, seed_user, seed_periods):
    """The popup was about the payment, so the answer that took it away is a new popup.

    Its amount box is gone, Reopen stands where Undo payment did, and the version it saves by
    is the envelope's new one, which a Save of the old popup would be refused for.  The cell
    under it is answered with it.  A second purchase changes none of that: the list alone.
    """
    with app.app_context():
        row = _closed_at_one_amount(seed_user, seed_periods[0])
        before = auth_client.get(f"/transactions/{row.id}/full-edit").get_data(as_text=True)
        assert 'name="settled_amount"' in before
        assert undo_button(before).words == "Undo payment"
        drawn_at = row.version_id

        answer = _add(auth_client, row, seed_periods[0])

        popup = answer.get_data(as_text=True)
        assert answer.headers["HX-Retarget"] == f"#txn-full-edit-{row.id}"
        assert f'id="txn-full-edit-{row.id}"' in popup
        assert 'name="settled_amount"' not in popup
        assert undo_button(popup).words == "Reopen"
        assert row.version_id > drawn_at
        assert f'name="version_id" value="{row.version_id}"' in popup
        assert f'hx-get="/transactions/{row.id}/entries' in popup
        assert f'id="txn-cell-{row.id}-{row.pay_period_id}" hx-swap-oob="true"' in popup

        second = _add(auth_client, row, seed_periods[0], "25.00")

        assert "HX-Retarget" not in second.headers
        assert f'id="txn-full-edit-{row.id}"' not in second.get_data(as_text=True)


def test_no_page_says_anything_of_it(app, auth_client, seed_user, seed_periods):
    """The list has its add form and no sentence: the owner asked for none (ruling#7828)."""
    with app.app_context():
        row = _closed_at_one_amount(seed_user, seed_periods[0])

        page = auth_client.get(f"/transactions/{row.id}/entries?host=").get_data(as_text=True)

        assert f'hx-post="/transactions/{row.id}/entries' in page
        assert "$100.00" not in page
        assert "txn-card-meta mt-2" not in page


def test_an_amount_the_bank_shows_is_kept_and_the_page_says_why(
    app, auth_client, seed_user, seed_periods,
):
    """Its line is matched, so the purchase is refused at the page and at the door.

    Undone, the amount is the owner's to replace again.
    """
    with app.app_context():
        row = _closed_at_one_amount(seed_user, seed_periods[0])
        match = shown(payment_of(row), Decimal("-100.00"), seed_periods[0].start_date)
        db.session.commit()
        says = (
            "Groceries is matched to a line on the bank statement, so no purchase can be added "
            "until that match is undone."
        )

        page = auth_client.get(f"/transactions/{row.id}/entries?host=")
        assert says in _said(page)
        assert "hx-post=" not in page.get_data(as_text=True)

        refused = _add(auth_client, row, seed_periods[0])
        assert refused.status_code == 400
        assert says in _said(refused)
        assert (settled_figure(row), purchases_of(row)) == (Decimal("100.00"), EMPTY_TUPLE)

        unmatched(match)
        db.session.commit()
        assert _add(auth_client, row, seed_periods[0]).status_code == 200
        assert settled_figure(row) == Decimal("40.00")
