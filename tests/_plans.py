"""The plans and days a test of money that moved is made on.

The days are the owner's bootstrap paycheck's first day and those after it, which are in
the past, so nothing here depends on the day it runs.
"""

from datetime import timedelta

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type, one_off_row_of


def day_of(seed_user, after=0):
    """The bootstrap paycheck's first day, or the day *after* that many days."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=after)


def a_line(seed_user, amount, *, posted, spent=None, account=None):
    """A bank line of *amount* posted on day *posted*, which says day *spent* where given.

    Days are :func:`day_of`'s.  Checking's unless *account* is another.  Committed.
    """
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount,
        posted_on=day_of(seed_user, posted),
        transaction_on=None if spent is None else day_of(seed_user, spent),
    )
    db.session.commit()
    return line


def a_plan(  # pylint: disable=too-many-arguments
    seed_user, name, amount, *, is_envelope=False, is_income=False, account=None, due_date=None,
):
    """An open plan in the bootstrap paycheck: a bill on checking unless said otherwise.

    Pylint: ``too-many-arguments`` (7/5) -- each is one thing a plan says.
    """
    return one_off_row_of(
        seed_user["bootstrap_period"], name=name, amount=amount,
        user_id=seed_user["user"].id, account_id=(account or seed_user["account"]).id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(
            TxnTypeEnum.INCOME if is_income else TxnTypeEnum.EXPENSE,
        ),
        is_envelope=is_envelope, due_date=due_date,
    )


def savings_of(seed_user):
    """The owner's savings account."""
    account = create_account_of_type(seed_user, db.session, "Savings", "Savings")
    db.session.commit()
    return account
