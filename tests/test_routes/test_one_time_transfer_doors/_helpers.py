"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_one_time_transfer_doors.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.utils.dates import display_today
from tests._test_helpers import (
    create_savings_account,
    generate_transfer_of,
    make_transfer_template,
)
from tests._test_helpers import clear_the_schedule
from tests.test_routes._statement_forms import form_fields
from tests._definition_price import newest_price


def _savings(seed_user):
    """A savings account, opened at `$0.00` today; every case moves money later."""
    savings = create_savings_account(
        seed_user, db.session, "One-Time Savings", Decimal("0.00"),
    )
    db.session.commit()
    return savings


def _one_time(auth_client, seed_user, savings, period, *, name="Once Payment",
              amount="500.00"):
    """Place a one-time transfer through the create form's DEFAULT selection.

    The app's one producer of the shape
    (``one_time_transfer.place_one_time_transfer``, behind the form):
    a rule-less definition stating *amount*, and its single transfer in
    *period*, given no day and so due on the paycheck's start.
    """
    resp = auth_client.post("/transfers", data={
        "name": name,
        "amount": amount,
        "from_account_id": str(seed_user["account"].id),
        "to_account_id": str(savings.id),
        "recurrence_unit": "",
        "start_period_id": str(period.id),
        "category_id": str(seed_user["categories"]["Rent"].id),
    }, follow_redirects=True)
    assert resp.status_code == 200, resp.data
    template = (
        db.session.query(TransferTemplate)
        .filter_by(user_id=seed_user["user"].id, name=name)
        .one()
    )
    xfer = db.session.query(Transfer).filter_by(
        transfer_template_id=template.id,
    ).one()
    assert xfer.is_placed is True
    assert xfer.recurs is False
    return xfer


def _survivors(seed_user, savings, periods):
    """The engine's transfers of a definition whose cadence was then cleared.

    Each was dated on its payday by the cadence, so the door that clears one empties the
    date and keeps the occurrence (step#6536's Decision on stopping a repeat).
    """
    template = make_transfer_template(db.session, seed_user, savings)
    rows = [generate_transfer_of(template, period) for period in periods]
    clear_the_schedule(template)
    db.session.commit()
    for row in rows:
        assert row.is_placed is True
    return rows


def _recurring(seed_user, savings, period):
    """THE CONTROL: the engine's transfer of a definition that still repeats."""
    template = make_transfer_template(db.session, seed_user, savings)
    xfer = generate_transfer_of(template, period)
    db.session.commit()
    assert xfer.recurs is True
    return xfer


def _card(auth_client, xfer):
    """Return the transfer's full-edit card, rendered."""
    resp = auth_client.get(f"/transfers/{xfer.id}/full-edit")
    assert resp.status_code == 200
    return resp.data.decode()


def _submit(auth_client, xfer, **changes):
    """PATCH *xfer* with what its card renders, *changes* typed over it.

    A browser submits every control the card renders at the value it
    renders, so the payload is READ off the card rather than written by
    hand; a changed field replaces every pair of that name.
    """
    rendered = form_fields(
        _card(auth_client, xfer), f"/transfers/instance/{xfer.id}",
        attribute="hx-patch",
    )
    payload = [pair for pair in rendered if pair[0] not in changes]
    payload.extend(changes.items())
    return auth_client.patch(
        f"/transfers/instance/{xfer.id}", data=MultiDict(payload),
    )


def _future(seed_periods_today):
    """The seeded paychecks the card's period select offers (today onward)."""
    return [p for p in seed_periods_today if p.start_date > display_today()]


def _rename_definition(auth_client, xfer, name):
    """Save the definition's edit form with a new *name* and nothing else."""
    template = xfer.template
    return auth_client.post(f"/transfers/{template.id}", data={
        "name": name,
        "amount": str(newest_price(template)),
        "from_account_id": str(template.newest_from_account_id),
        "to_account_id": str(template.newest_to_account_id),
        "recurrence_unit": "",
        "category_id": str(template.category_id),
        "version_id": str(template.version_id),
    }, follow_redirects=True)
