"""What the two generation harnesses do once a door has recorded new paychecks.

``verify_generation_pass.py`` and ``verify_loan_bound_at_generation.py`` each extend or
rebuild an owner's pay schedule and dump the rows that fill it.
"""

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.period_population import populate_periods_from_active_templates


def fill(user_id, new_periods):
    """Fill *new_periods* from the owner's active templates, as the routes do.

    The read pass is opened here, after the paychecks exist: one opened before them
    holds the calendar and each loan as they stood before the write (ruling R-R38;
    ``app/routes/_period_population.py`` is the routes' own spelling of these two calls).

    Args:
        user_id: The owner's id.
        new_periods: The pay periods the door returned.
    """
    populate_periods_from_active_templates(
        BalanceContext.build(user_id), {period.id for period in new_periods},
    )
    db.session.flush()
