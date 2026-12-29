"""Money set aside for one-time expenses, as a test holds it (step#6129)."""

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.extensions import db
from tests._test_helpers import generate_row_of, make_expense_template


def set_aside(
    seed_user, *periods, name="Unplanned", left_over=LeftoverAnswerEnum.CARRIES_OVER,
):
    """$350.00 on checking in every paycheck for one-time expenses, committed.

    Args:
        seed_user: The seeded user bundle.
        *periods: The saved paychecks it holds a row in.
        name: What its owner calls it.
        left_over: What happens to what is left when its paycheck ends.

    Returns:
        ``(item, row of each of the periods)``.
    """
    item = make_expense_template(
        db.session, seed_user, amount="350.00", name=name,
        category_key="Groceries", is_envelope=True,
    )
    item.leftover_answer_id = ref_cache.leftover_answer_id(left_over)
    item.takes_one_time_expenses = True
    rows = [generate_row_of(item, period) for period in periods]
    db.session.commit()
    return item, rows
