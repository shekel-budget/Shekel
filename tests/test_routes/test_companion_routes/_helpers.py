"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_companion_routes.py``, moved verbatim by ``tools/split``.
"""

import re
from decimal import Decimal

from app.extensions import db
from app.services.pay_calendar import calendar_for
from app.utils.dates import display_today
from tests._events import bought
from tests._statement_forms import ReconcileFormReader
from tests._test_helpers import (
    current_pay_period, generate_row_of, make_expense_template, seam_cash_balance_at,
)


# ── Helpers ──────────────────────────────────────────────────────────


def _make_template(
    seed_user, *, companion_visible, track=False, name="Item", amount="500.00",
):
    """Create a priced, every-paycheck expense definition for the seed_user owner.

    A case's row is the definition's own (:func:`generate_row_of`, plan step
    balance:X-cf-4), so the name and the figure a case wants on its row are
    stated HERE -- the definition is what names and prices a generated row.

    Args:
        seed_user: The seed_user fixture dict.
        companion_visible: Whether the template is companion-visible.
        track: Whether to enable is_envelope.
        name: Template name.
        amount: The definition's stated price, as a string.

    Returns:
        The created TransactionTemplate object (flushed, ID available).
    """
    return make_expense_template(
        db.session, seed_user, amount=amount, name=name,
        category_key=next(iter(seed_user["categories"])),
        is_envelope=track, companion_visible=companion_visible,
    )


def gas_with(seed_user, spent=(), *, period=None, track=True):
    """An $80.00 Gas the companion sees, with each of *spent* bought under it in its paycheck.

    Args:
        seed_user: The seed_user fixture dict.
        spent: What each purchase came to, as strings, in order.
        period: The paycheck it is in, this one or an earlier one; today's by default.
        track: Whether it is an envelope; ``False`` for a bill of the same name.

    Returns:
        The committed row.
    """
    period = period or current_pay_period(seed_user["user"].id)
    row = generate_row_of(
        _make_template(
            seed_user, companion_visible=True, track=track, name="Gas", amount="80.00",
        ), period,
    )
    ends = calendar_for(seed_user["user"].id).period_by_id(period.id).end_date
    for amount in spent:
        bought(row, Decimal(amount), min(display_today(), ends))
    db.session.commit()
    return row


def checking_after(seed_user, period):
    """What checking holds on the last day of *period*, read afresh.

    Args:
        seed_user: The seed_user fixture dict.
        period: The paycheck whose last day is asked of.

    Returns:
        The balance, as a ``Decimal``.
    """
    db.session.expire_all()
    ends = calendar_for(seed_user["user"].id).period_by_id(period.id).end_date
    return seam_cash_balance_at(seed_user["account"], seed_user["scenario"].id, ends)


def foot_of(browser, row):
    """The part of *row*'s card that closes it, on the companion's page."""
    page = browser.get("/companion/").get_data(as_text=True)
    start = page.index('<div class="close-envelope', page.index(f'id="card-tp-{row.id}"'))
    return page[start:page.index("</form>", start)]


def press_yes(browser, foot):
    """Send the question's own form, every control as the page drew it."""
    reader = ReconcileFormReader()
    reader.feed(foot[foot.index("<form"):])
    return browser.post(re.search(r'hx-post="([^"]+)"', foot)[1], data=dict(reader.fields))
