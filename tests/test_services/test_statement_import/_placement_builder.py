"""Stage one statement import in storage, and read back what it placed and opens.

For every test whose case starts from a recorded statement rather than from
the door that records one.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import StatementSourceEnum
from app.models.account import AccountAnchorHistory
from app.models.statement_import import (
    BankStatementLine,
    StatementImport,
    StatementLineSighting,
)
from app.services.statement_import import (
    CoverageGap,
    KnownOpening,
    ParsedStatement,
    StatementLine,
    bank_levels,
    window_opening,
)
# Neither has an importer outside the package, so the package does not export
# them (``CLAUDE.md`` rule 13); its own tests reach into the modules.
from app.services.statement_import._balance import (
    placements_of,
    standing_bank_levels,
)


def _seed_import(db, account, *, stated=None, effective_on=None,
                 proved=False, lines=(), period=None, file_name="seed.csv"):
    """Record one import and its lines directly, anchored or not.

    Built through the models rather than through ``record_statement``, and
    deliberately: these exercise the WALK and the RELEASE over what is stored,
    so constructing the stored state directly keeps their tests from also being
    tests of the door that writes it.  A placed figure is a LEVEL row naming
    the import (plan step ``balance:X-bj-1``), written here as the door
    writes it.

    **How firmly the placed figure is held is not a parameter**, because it is
    not stored (**ruling#5086**): the record works it out from the balances
    standing beside it.  *proved* is the one part of it a file brings with it.

    Args:
        db: The session fixture.
        account: The account to record against.
        stated: The header figure, or ``None`` for a file stating none.
        effective_on: The day it is placed at, or ``None`` for unanchored.
        proved: Whether the file states a balance beside every line, reaching
            *stated* on *effective_on*, and so proves its own figure.
        lines: ``(day, amount)`` pairs, chronological.
        period: The declared window ``(start, end)``, defaulting to the
            lines' own extremes -- what a CSV declares.
        file_name: Provenance, and the digest's seed.

    Returns:
        The staged :class:`~app.models.statement_import.StatementImport`.
        Its level, when it placed one, is :func:`_placement`'s answer.
    """
    assert not proved or (lines and effective_on), (
        "a file proves a figure it placed, by the balances beside its lines"
    )
    days = [day for day, _ in lines]
    start, end = period or (min(days), max(days))
    row = StatementImport(
        account_id=account.id,
        user_id=account.user_id,
        source_id=ref_cache.statement_source_id(
            StatementSourceEnum.SECU_CHECKING_CSV
        ),
        file_name=file_name,
        file_digest=file_name.ljust(64, "0")[:64],
        declared_start=start,
        declared_end=end,
        stated_balance=None if stated is None else Decimal(stated),
        stated_balance_on=None if stated is None else (effective_on or end),
    )
    db.session.add(row)
    db.session.flush()
    if effective_on is not None:
        db.session.add(AccountAnchorHistory(
            account_id=account.id,
            anchor_balance=Decimal(stated),
            observed_on=effective_on,
            statement_import_id=row.id,
        ))
        db.session.flush()
    running = None
    if proved:
        # The balance before the first line, so the chain reaches *stated*.
        running = Decimal(stated) - sum(
            Decimal(amount) for day, amount in lines if day <= effective_on
        )
    for ordinal, (day, amount) in enumerate(lines):
        if proved:
            running += Decimal(amount)
        line = BankStatementLine(
            account_id=account.id,
            posted_on=day,
            amount=Decimal(amount),
            sequence_in_group=ordinal,
        )
        db.session.add(line)
        db.session.flush()
        db.session.add(StatementLineSighting(
            account_id=account.id, line_id=line.id, import_id=row.id,
            description="X", running_balance=running,
        ))
    db.session.flush()
    return row


def opening_of_a_file_on(
    account_id: int, day: date,
) -> KnownOpening | CoverageGap | None:
    """Return what the import door says a file of one line on *day* opens on.

    :func:`~app.services.statement_import.window_opening`, over a file that
    states no balance: the opening is read from the record alone.
    """
    return window_opening(account_id, ParsedStatement(
        external_account_id="acct",
        lines=[StatementLine(
            posted_on=day, transaction_on=None, amount=Decimal("-4.00"),
            description="LINE",
        )],
        declared_start=day,
        declared_end=day,
    ))


def _standing_placements(account_id):
    """Return the account's standing placements, as both doors read them."""
    return placements_of(account_id, standing_bank_levels(account_id))


def _placement(db, statement_import):
    """Return ``(level, release)`` for one import, or ``None`` when unplaced.

    The page's own read (:func:`~app.services.statement_import._balance
    .bank_levels`), narrowed to one import, so a test asks the relation what
    stands rather than a column that no longer exists.
    """
    db.session.flush()
    for level, release in bank_levels(statement_import.account_id):
        if level.statement_import_id == statement_import.id:
            return level, release
    return None
