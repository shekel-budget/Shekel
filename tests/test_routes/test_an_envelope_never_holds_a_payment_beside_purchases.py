"""step#6229: an envelope is paid from its purchases or by one payment, never both.

A payment recorded beside purchases would count the envelope's money twice.
The step's Decision gives the database no check for it, because no act of the
app reaches it, and has these cases hold the two orders it could be reached
in: purchases first, then a figure typed over them; and a payment first, then
a purchase added beside it.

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
from tests._events import Kind, event_of, payment_of, purchases_of
from tests._test_helpers import one_off_row_of, typed, leftover_answer_for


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
                figure=typed(Decimal("40.00")), description="Kroger",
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


def test_a_purchase_beside_a_payment_is_refused(
    app, auth_client, seed_user, seed_periods,
):
    """Empty, Paid as one `$100.00` payment, then a `$40.00` purchase: refused, still `$100.00`."""
    with app.app_context():
        row = _groceries(seed_user, seed_periods[0])
        transaction_service.settle_transaction(row)
        db.session.commit()
        assert event_of(row).kind is Kind.PAYMENT, "precondition: paid as one payment"
        assert event_of(row).amount == Decimal("100.00")

        refused = auth_client.post(f"/transactions/{row.id}/entries", data={
            "amount": "40.00", "direction": entry_service.CHARGE,
            "description": "Kroger",
            "purchased_on": seed_periods[0].start_date.isoformat(),
        })

        assert refused.status_code == 400
        assert (
            "Groceries has settled and records a fixed figure, so no purchase "
            "can be added to it, changed or removed"
        ) in _said(refused)
        db.session.expire_all()
        assert settled_figure(row) == Decimal("100.00")
        assert not purchases_of(row)
        assert payment_of(row).amount == Decimal("100.00")
