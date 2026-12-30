"""The states this package's tests plant, and what they read back from the database."""

from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.models.ref import AccountType
from app.models.statement_match import StatementMatchCreation
from app.services import account_service
from tests._test_helpers import generate_row_of, make_expense_template


def _another_account(seed_user, name="Other Checking"):
    """Create a second cash account for the same owner.

    Args:
        seed_user: The seeded user bundle.
        name: The new account's name (unique per user).

    Returns:
        The created :class:`~app.models.account.Account`.
    """
    checking_type = (
        db.session.query(AccountType).filter_by(name="Checking").one()
    )
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=checking_type.id,
            name=name,
            anchor_balance=Decimal("0.00"),
            observed_on=seed_user["bootstrap_period"].start_date,
        )
    )
    db.session.flush()
    return account


def _rows(table, row_id):
    """Return how many rows of *table* have the id *row_id*, bypassing the identity map.

    A raw ``DELETE`` leaves the ORM session's identity map untouched, so
    ``session.get`` answers from memory and a delete assertion written that way
    passes whether the row went or not -- the shape
    ``tests/test_services/test_statement_match`` has already paid for once.
    """
    return db.session.execute(
        text(f"SELECT count(*) FROM {table} WHERE id = :value"), {"value": row_id},
    ).scalar()


def _a_transaction(seed_user, name="Electricity"):
    """Stage and return one Projected bill of $25.00 on the seeded checking account.

    ``seed_user`` creates NO transaction at all, so these tests build their own: the ENGINE's row
    of a definition built for the purpose (:func:`generate_row_of`, plan step balance:X-cf), not
    a hand-built copy of one.

    Args:
        seed_user: The seeded user bundle.
        name: The row's name, unique per template here.

    Returns:
        The flushed :class:`~app.models.transaction.Transaction`.
    """
    template = make_expense_template(
        db.session, seed_user, amount="25.00",
        name=name, category_key="Groceries",
    )
    return generate_row_of(template, seed_user["bootstrap_period"])


def _a_creation(match, **subject):
    """Write and return one creation record of *match*, straight into its table.

    Args:
        match: The match that made the subject.
        **subject: The one column naming it, or whatever fields a case puts in its place.

    Returns:
        The :class:`~app.models.statement_match.StatementMatchCreation`.
    """
    fields = {
        "match_id": match.id,
        "account_id": match.account_id,
        "user_id": match.user_id,
    } | subject
    creation_id = db.session.execute(text(
        f"INSERT INTO budget.statement_match_creations ({', '.join(fields)}) "
        f"VALUES ({', '.join(f':{name}' for name in fields)}) RETURNING id"
    ), fields).scalar_one()
    return db.session.get(StatementMatchCreation, creation_id)
