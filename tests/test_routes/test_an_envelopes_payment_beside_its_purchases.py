"""An envelope's payment beside its purchases: what each order of the two does (step#6239).

step#6229 refused both, since a figure could mean the envelope's whole cost and would have
counted its purchases twice.  No act takes a whole cost now: a figure is one payment's own.
So purchases first, and a figure typed over them is refused still; a payment first, and a
purchase is added beside it, from a page that says it counts on top.

One `$100.00` Groceries envelope, placed once, on Checking.  Each case presses
the app's own doors and then reads what the envelope holds.
"""

from __future__ import annotations

import html
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.services import entry_service, transaction_service
from app.services.row_valuation import settled_figure
from app.utils.dates import day_with_year_if_not_this
from tests._empty import EMPTY_TUPLE
from tests._events import Kind, event_of, payment_of, purchases_of
from tests._test_helpers import one_off_row_of, leftover_answer_for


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


def test_a_purchase_beside_a_payment_is_added_once_the_page_has_said_so(
    app, auth_client, seed_user, seed_periods,
):
    """Empty, Paid as one `$100.00` payment, then `$40.00` bought: `$140.00`, `$40.00` over.

    From a page that did not say `$100.00` was recorded it is refused, and nothing is
    written.  The payment put down to `$60.00`, as the note has him do where the `$40.00`
    was inside it, brings the envelope back to the `$100.00` it cost.
    """
    with app.app_context():
        row = _groceries(seed_user, seed_periods[0])
        transaction_service.settle_transaction(row)
        db.session.commit()
        assert event_of(row).kind is Kind.PAYMENT, "precondition: paid as one payment"
        assert event_of(row).amount == Decimal("100.00")

        bought = {
            "amount": "40.00", "direction": entry_service.CHARGE,
            "description": "Kroger",
            "purchased_on": seed_periods[0].start_date.isoformat(),
        }
        refused = auth_client.post(f"/transactions/{row.id}/entries", data=bought)
        assert refused.status_code == 400
        assert (
            "$100.00 has been recorded as paid for Groceries since this page was drawn, and "
            "a purchase counts on top of it. Nothing was added."
        ) in _said(refused)
        db.session.expire_all()
        assert settled_figure(row) == Decimal("100.00")
        assert purchases_of(row) == EMPTY_TUPLE

        added = auth_client.post(
            f"/transactions/{row.id}/entries", data=bought | {"already_paid": "100.00"},
        )
        assert added.status_code == 200
        db.session.expire_all()
        assert settled_figure(row) == Decimal("140.00")
        assert [one.amount for one in purchases_of(row)] == [Decimal("40.00")]
        assert payment_of(row).amount == Decimal("100.00")
        assert ">-$40.00" in "".join(_said(added).split()), "$40.00 over what was planned"

        corrected = _save(auth_client, row, settled_amount="60.00")
        assert corrected.status_code == 200, _said(corrected)
        db.session.expire_all()
        assert payment_of(row).amount == Decimal("60.00")
        assert settled_figure(row) == Decimal("100.00")
