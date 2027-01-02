"""Stage one statement import in storage, and read back what it placed and opens.

For every test whose case starts from a recorded statement rather than from
the door that records one.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.services.bank_record import bank_levels
from app.services.statement_import import (
    CoverageGap,
    KnownOpening,
    ParsedStatement,
    StatementLine,
    window_opening,
)
# Neither has an importer outside the package, so the package does not export
# them (``CLAUDE.md`` rule 13); its own tests reach into the modules.
from app.services.bank_record import standing_bank_levels
from app.services.statement_import._placements import placements_of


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


def _placement(statement_import):
    """Return ``(level, release)`` for one import, or ``None`` when unplaced.

    The page's own read (:func:`~app.services.bank_record.bank_levels`),
    narrowed to one import, so a test asks the relation what stands rather than
    a column that no longer exists.
    """
    db.session.flush()
    for level, release in bank_levels(statement_import.account_id):
        if level.statement_import_id == statement_import.id:
            return level, release
    return None
