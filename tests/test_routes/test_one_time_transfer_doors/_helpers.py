"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_one_time_transfer_doors.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.extensions import db
from app.utils.dates import display_today
from tests._test_helpers import (
    create_savings_account,
    generate_transfer_of,
    make_transfer_template,
)
from tests._test_helpers import clear_the_schedule
from tests._definition_price import newest_price


def _savings(seed_user):
    """A savings account, opened at `$0.00` today; every case moves money later."""
    savings = create_savings_account(
        seed_user, db.session, "One-Time Savings", Decimal("0.00"),
    )
    db.session.commit()
    return savings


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
