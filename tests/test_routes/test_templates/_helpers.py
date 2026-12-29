"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_templates.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.extensions import db
from app.models.category import Category
from app.models.ref import AccountType, TransactionType
from app.models.scenario import Scenario
from app.models.transaction_template import TransactionTemplate
from app.services import account_service
from tests._other_user_fixtures import add_other_owner
from tests._test_helpers import leftover_answer_for


# ── Helpers ──────────────────────────────────────────────────────────

#: Which ``seed_periods_today`` period contains today, stated once.
#:
#: That fixture generates 10 biweekly periods "so today falls in period 4", so
#: indices 0-3 are CLOSED.  A create form defaults its first occurrence to
#: today (plan step R7c-b), and a closing bound below that date is refused as
#: "ends before it starts" -- so a test wanting a reachable bound counts
#: FORWARD from here rather than naming a low index.
_TODAYS_PERIOD_INDEX = 4


def _create_other_user_with_template():
    """Create a second user with their own template.

    Returns:
        dict with keys: user, account, category, template.
    """
    other_user = add_other_owner()

    checking_type = db.session.query(AccountType).filter_by(name="Checking").one()
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=other_user.id,
            account_type_id=checking_type.id,
            name="Other Checking",
            anchor_balance=Decimal("500.00"),
        ),
    )
    db.session.add(account)

    scenario = Scenario(
        user_id=other_user.id, name="Baseline", is_baseline=True,
    )
    db.session.add(scenario)

    category = Category(
        user_id=other_user.id,
        group_name="Home",
        item_name="Rent",
    )
    db.session.add(category)
    db.session.flush()

    txn_type = db.session.query(TransactionType).filter_by(name="Expense").one()
    template = TransactionTemplate(
        user_id=other_user.id,
        newest_account_id=account.id,
        category_id=category.id,
        transaction_type_id=txn_type.id,
        leftover_answer_id=leftover_answer_for(),
        name="Other Rent",
    )
    db.session.add(template)
    db.session.commit()

    return {
        "user": other_user,
        "account": account,
        "category": category,
        "template": template,
    }
