"""The full-edit card of a one-off row or a one-time transfer, and its form posted the way a
browser posts it, with the row or the transfer each opens on.  And the page that renames a whole
row of one-time purchases, posted the same way.
"""

from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.one_off import OneOffToPlace, place_one_off
from tests._form_controls import enabled_form_controls
from tests._statement_forms import form_fields
from tests._test_helpers import derived_span, leftover_answer_for, row_to_place


def placed_one_off(
        seed_user, period, *, amount="162.25", due_date=None, is_envelope=False, **item,
):
    """Place a one-off in *period* through the one producer (leaf 7b-1).

    Kayla's Kindle, a $162.25 bill on checking filed under Groceries, but for
    what *item* says of it, as ``OneOffToPlace`` names each part.
    """
    row = place_one_off(
        OneOffToPlace(
            user_id=seed_user["user"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=seed_user["categories"]["Groceries"].id,
            leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
            **{"name": "Kayla's Kindle", "account_id": seed_user["account"].id, **item},
        ),
        derived_span(period), row_to_place(amount, due_date=due_date),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    assert row.is_placed is True
    return row


def row_card(auth_client, row):
    """Return the full-edit card for *row*, rendered."""
    resp = auth_client.get(f"/transactions/{row.id}/full-edit")
    assert resp.status_code == 200
    return resp.data.decode()


def submit_row_card(auth_client, row, **changes):
    """PATCH *row* with what its card renders, *changes* typed over it.

    A browser submits every control the card renders at the value it
    renders, so the payload is READ off the card rather than written by
    hand; a changed field replaces every pair of that name (a checkbox and
    its hidden ``false`` twin are one control).
    """
    rendered = form_fields(
        row_card(auth_client, row), f"/transactions/{row.id}",
        attribute="hx-patch",
    )
    payload = [pair for pair in rendered if pair[0] not in changes]
    payload.extend(changes.items())
    return auth_client.patch(
        f"/transactions/{row.id}", data=MultiDict(payload),
    )


def submit_whole_row(auth_client, item_id, **changes):
    """Save the page that renames the whole row of item *item_id*, *changes* typed over it."""
    path = f"/templates/{item_id}/rename"
    page = auth_client.get(path)
    assert page.status_code == 200
    posted = enabled_form_controls(page.get_data(as_text=True), path)
    posted.update({name: [value] for name, value in changes.items()})
    return auth_client.post(path, data=posted)


def one_time_transfer(auth_client, seed_user, savings, period, **typed):
    """Place a one-time transfer through the create form's DEFAULT selection.

    The app's one producer of the shape
    (``one_time_transfer.place_one_time_transfer``, behind the form):
    a rule-less definition stating its amount, and its single transfer in
    *period*, given no day and so due on the paycheck's start.  It is the
    ``$500.00`` "Once Payment" unless *typed* says otherwise, field by field;
    a field the form below does not name is refused, since the door would pass
    over it and the case would test the default.
    """
    form = {
        "name": "Once Payment",
        "amount": "500.00",
        "from_account_id": str(seed_user["account"].id),
        "to_account_id": str(savings.id),
        "recurrence_unit": "",
        "start_period_id": str(period.id),
        "category_id": str(seed_user["categories"]["Rent"].id),
    }
    misnamed = sorted(typed.keys() - form.keys())
    assert not misnamed, f"the create form has no field named {misnamed}"
    form.update(typed)
    resp = auth_client.post("/transfers", data=form, follow_redirects=True)
    assert resp.status_code == 200, resp.data
    template = (
        db.session.query(TransferTemplate)
        .filter_by(user_id=seed_user["user"].id, name=form["name"])
        .one()
    )
    xfer = db.session.query(Transfer).filter_by(
        transfer_template_id=template.id,
    ).one()
    assert xfer.is_placed is True
    assert xfer.recurs is False
    return xfer


def transfer_card(auth_client, xfer):
    """Return the transfer's full-edit card, rendered."""
    resp = auth_client.get(f"/transfers/{xfer.id}/full-edit")
    assert resp.status_code == 200
    return resp.data.decode()


def submit_transfer_card(auth_client, xfer, **changes):
    """PATCH *xfer* with what its card renders, *changes* typed over it.

    A browser submits every control the card renders at the value it
    renders, so the payload is READ off the card rather than written by
    hand; a changed field replaces every pair of that name.
    """
    rendered = form_fields(
        transfer_card(auth_client, xfer), f"/transfers/instance/{xfer.id}",
        attribute="hx-patch",
    )
    payload = [pair for pair in rendered if pair[0] not in changes]
    payload.extend(changes.items())
    return auth_client.patch(
        f"/transfers/instance/{xfer.id}", data=MultiDict(payload),
    )
