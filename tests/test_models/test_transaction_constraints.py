"""A row that OWNS its planned amount cannot plan a negative one.

``ck_transactions_estimated_amount`` is declared on the model and materialised by migration
``dc46e02d15b4``.  The H-1 drift fix (``724d21236759``) removed an older duplicate pair the model
never declared, so this is the contract that the surviving one goes on refusing.  A negative
PAYMENT is refused by ``status_seam.Settlement`` (``test_settlement_record.py``).

Audit reference: H-1 of shekel-audits/security-2026-04-15/model-migration-drift.md.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._test_helpers import (
    constraint_name_from,
    generate_row_of,
    make_expense_template,
    repriced_by_the_owner,
)


def test_a_negative_planned_amount_is_refused(seed_user, seed_periods_today):
    """The owner re-prices one month of a recurring bill to -$1.00.

    The row that STORES a figure is the owner's re-priced one (ruling R-BAL17); a one-off's is its
    definition's and never on the row (R-BAL29), so the CHECK binds on that arm alone.
    """
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="100.00", name="Constraint Test",
            category_key="Groceries",
        ),
        seed_periods_today[0],
    )

    with pytest.raises(IntegrityError) as caught:
        repriced_by_the_owner(row, "-1.00")
    db.session.rollback()

    assert constraint_name_from(caught.value) == "ck_transactions_estimated_amount"
