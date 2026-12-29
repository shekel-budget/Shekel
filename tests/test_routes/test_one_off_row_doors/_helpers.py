"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_one_off_row_doors.py``, moved verbatim by ``tools/split``.
"""

import re

from app.extensions import db
from tests._test_helpers import clear_the_schedule, generate_row_of, make_expense_template


def _one_off(seed_user, seed_periods_today):
    """The engine's row of a definition whose cadence was then cleared.

    A plain helper rather than a fixture: the row has to be born inside the
    test's own ``app_context`` to be persistent in its session.
    """
    template = make_expense_template(
        db.session, seed_user, amount="162.25", name="Kayla's Kindle",
        category_key="Groceries",
    )
    row = generate_row_of(template, seed_periods_today[0])
    clear_the_schedule(template)
    db.session.commit()
    assert row.template_id == template.id
    assert row.recurs is False
    return row


def _recurring(seed_user, seed_periods_today):
    """The control: the engine's row of a definition that still repeats."""
    template = make_expense_template(
        db.session, seed_user, amount="100.00", name="Streaming",
        category_key="Groceries",
    )
    row = generate_row_of(template, seed_periods_today[0])
    db.session.commit()
    assert row.recurs is True
    return row


def _rendered_companion(auth_client, row):
    """Read the popover's rendered-figure companion, as a browser posts it."""
    edit = auth_client.get(f"/transactions/{row.id}/full-edit")
    assert edit.status_code == 200
    companion = re.search(
        r'name="estimated_amount_as_rendered"[^>]*value="([^"]*)"',
        edit.data.decode(),
    )
    assert companion is not None
    return companion.group(1)
