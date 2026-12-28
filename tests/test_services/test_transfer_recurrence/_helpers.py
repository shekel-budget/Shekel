"""The module-level helpers of ``tests/test_services/test_transfer_recurrence.py``, moved
verbatim by ``tools/split``, and which part imports each: ``make_template_with_rule``
(``test_generation``, ``test_regeneration``, ``test_resolve_conflicts``).
``_assert_shadows_valid`` read a transfer's two twin rows and went at plan step
``balance:X-bi-6-4d-2`` (ruling **R-BAL167** class 4): a transfer stores no leg row since
migration 82f7.
"""

from decimal import Decimal

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import create_account_of_type, make_cadence_rule
from tests._test_helpers import state_template_price


def make_template_with_rule(seed_user, cadence, **rule_kwargs):
    """Create a savings account, a transfer template and its cadence rule.

    **ONE copy of what was three byte-identical methods.**  Four other classes
    in this file define a `_make_template_with_rule` of their own and keep it:
    each differs genuinely -- a second endpoint, an explicit bound, a loan
    destination -- so collapsing those would be a shared helper with a flag per
    caller, which is the shape being removed rather than a second instance of
    it.

    Args:
        seed_user: The `seed_user` fixture's mapping.
        cadence: The `ShapeCadence` the rule is authored with.
        **rule_kwargs: `interval_n`, `day_of_month`, `month_of_year`, and
            `starts_on`, the rule's first occurrence, for a cadence whose
            subject is a date rather than a day of the month (a weekly one).

    Returns:
        The refreshed `TransferTemplate`.
    """
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings",
        anchor_balance=Decimal("500.00"),
    )

    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=savings.id,
        name="Test Transfer",
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal("100.00"))
    # The definition first, then the cadence onto it (plan step R-F6).
    make_cadence_rule(
        template, cadence,
        interval_n=rule_kwargs.get("interval_n", 1),
        starts_on=rule_kwargs.get("starts_on"),
        fires_on_day=rule_kwargs.get("day_of_month"),
        fires_in_month=rule_kwargs.get("month_of_year"),
    )

    db.session.refresh(template)
    return template
