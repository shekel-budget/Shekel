"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_models/test_statement_match_schema.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import StatementSourceEnum
from app.models.ref import AccountType
from app.models.statement_import import BankStatementLine, StatementImport, StatementLineSighting
from app.models.statement_match import StatementMatchCreation, StatementMatchMember
from app.models.transaction_entry import TransactionEntry
from app.services import account_service
from tests._test_helpers import (
    a_match_of,
    a_match_of_one_purchase,
    figure_source_columns,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    settle_day_columns,
)


_MIGRATION = load_migration_module("c1e7d4b3a850_a_bank_line_is_this_row.py")


def _another_account(db, seed_user, name="Other Checking"):
    """Create a second cash account for the same owner.

    Args:
        db: The session fixture.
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


def _a_line(db, seed_user, account=None, **overrides):
    """Stage and return one recorded bank line, with its import.

    Args:
        db: The session fixture.
        seed_user: The seeded user bundle.
        account: The account it belongs to; the seeded checking one by default.
        **overrides: Line fields to replace.

    Returns:
        The staged :class:`~app.models.statement_import.BankStatementLine`.
    """
    account_id = (account or seed_user["account"]).id
    statement = StatementImport(
        account_id=account_id,
        user_id=seed_user["user"].id,
        source_id=ref_cache.statement_source_id(
            StatementSourceEnum.SECU_CHECKING_CSV
        ),
        file_name="statement.csv",
        file_digest="b" * 64,
        declared_start=date(2026, 3, 1),
        declared_end=date(2026, 3, 31),
    )
    db.session.add(statement)
    db.session.flush()
    fields = {
        "account_id": account_id,
        "posted_on": date(2026, 3, 2),
        "amount": Decimal("-25.00"),
        "sequence_in_group": 0,
    }
    fields.update(overrides)
    line = BankStatementLine(**fields)
    db.session.add(line)
    db.session.flush()
    # The wording and the stated day are the import's SIGHTING of the line
    # (plan step ``bank_import:X-f6b-1``).
    db.session.add(StatementLineSighting(
        account_id=account_id, line_id=line.id, import_id=statement.id,
        description="POINT OF SALE DEBIT L340 COFFEE",
        transaction_on=date(2026, 3, 2),
    ))
    db.session.flush()
    return line


def _a_match(db, seed_user, account=None, *, holding=None):
    """Stage and return one match act.

    Args:
        db: The session fixture.
        seed_user: The seeded user bundle.
        account: The account it is for; the seeded checking one by default.
        holding: The record it holds, on its own account; a new purchase by default.

    Returns:
        The staged :class:`~app.models.statement_match.StatementMatch`.  A
        TICK: ``filed_at_import`` is NOT NULL with no default (ruling
        **R-GT**), so every construction states who consented, and a fixture
        that did not would be staging an act nobody agreed to.  It holds one
        record from the start, since a match must name one of its own as the
        one that takes the rest of its line (step#7250).
    """
    del db
    if holding is not None:
        return a_match_of(holding.id)
    return a_match_of_one_purchase(seed_user, account)


def _rows(db, table, row_id, column="id", value=None):
    """Return how many rows the DATABASE holds, bypassing the identity map.

    A raw ``DELETE`` leaves the ORM session's identity map untouched, so
    ``session.get`` answers from memory and a delete assertion written that way
    passes whether the row went or not -- the shape
    ``tests/test_services/test_statement_match`` has already paid for once.

    Args:
        db: The session fixture.
        table: The schema-qualified table name.
        row_id: The id to look for, when *column* is the default.
        column: The column to filter on.
        value: The value for a non-default *column*.

    Returns:
        The row count.
    """
    return db.session.execute(
        db.text(f"SELECT count(*) FROM {table} WHERE {column} = :value"),
        {"value": row_id if value is None else value},
    ).scalar()


def _a_member(db, match, **overrides):
    """Stage and return one member of *match*.

    Args:
        db: The session fixture.
        match: The act it belongs to.
        **overrides: Member fields to replace.

    Returns:
        The staged
        :class:`~app.models.statement_match.StatementMatchMember`.
    """
    fields = {
        "match_id": match.id,
        "account_id": match.account_id,
        "bank_statement_line_id": None,
        "transaction_entry_id": None,
    }
    fields.update(overrides)
    member = StatementMatchMember(**fields)
    db.session.add(member)
    db.session.flush()
    return member


def _a_transaction(db, seed_user, name="Electricity"):
    """Stage and return one transaction on the seeded checking account.

    **``seed_user`` creates NO transaction at all**, which is a trap this arc
    has already paid for once: a test in the previous leaf compared ``[] == []``
    and reported it as proof that nothing moved.  So these tests build their
    own row rather than looking one up -- the ENGINE's row of a definition
    built for the purpose (:func:`generate_row_of`, plan step balance:X-cf),
    not a hand-built copy of one.

    Args:
        db: The session fixture.
        seed_user: The seeded user bundle.
        name: The row's name, unique per template here.

    Returns:
        The flushed :class:`~app.models.transaction.Transaction`.  These are
        SCHEMA tests, about the keys rather than about what the row is worth,
        so a plain projected expense is all they need.
    """
    template = make_expense_template(
        db.session, seed_user, amount="25.00",
        name=name, category_key="Groceries",
    )
    return generate_row_of(template, seed_user["bootstrap_period"])


def _an_entry(db, seed_user, transaction, amount="25.00", *, covers_settlement=False):
    """Stage and return one purchase under *transaction*, or its payment.

    Args:
        db: The session fixture.
        seed_user: The seeded user bundle.
        transaction: The parent budget row.
        amount: Its figure, as a string.
        covers_settlement: Stage the row's covering movement -- its PAYMENT,
            the member shape a matched settled row takes, dated as every
            payment is (step#6229) -- rather than a purchase.

    Returns:
        The staged
        :class:`~app.models.transaction_entry.TransactionEntry`.  A SCHEMA
        fixture: it exists so a creation record has a second KIND of subject
        to name, not to be worth anything.
    """
    day = seed_user["bootstrap_period"].start_date
    entry = TransactionEntry(
        **figure_source_columns(),
        **settle_day_columns(day if covers_settlement else None),
        transaction_id=transaction.id,
        account_id=transaction.account_id,
        owner_id=transaction.user_id,
        user_id=seed_user["user"].id,
        amount=Decimal(amount),
        description="Kroger",
        purchased_on=day,
        covers_settlement=covers_settlement,
    )
    db.session.add(entry)
    db.session.flush()
    return entry


def _a_creation(db, match, **overrides):
    """Stage and return one creation record of *match*.

    Args:
        db: The session fixture.
        match: The act that made the subject.
        **overrides: Creation fields to replace.

    Returns:
        The staged
        :class:`~app.models.statement_match.StatementMatchCreation`.
    """
    fields = {
        "match_id": match.id,
        "account_id": match.account_id,
        "user_id": match.user_id,
        "transaction_id": None,
        "transaction_entry_id": None,
        "created_version_id": 1,
    }
    # A record of a transfer keeps its definition's revision too
    # (task#5699, ``ck_statement_match_creations_transfer_definition_version``),
    # stated as the transfer's is.  Developer confirmation 2026-12-22 (rule
    # 5), asked whether to commit this setup change with every assertion
    # unchanged: "Yes, setup only (Recommended)".
    if overrides.get("transfer_id") is not None:
        fields["created_definition_version_id"] = 1
    fields.update(overrides)
    creation = StatementMatchCreation(**fields)
    db.session.add(creation)
    db.session.flush()
    return creation
