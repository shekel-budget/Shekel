"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_import/test_anchor.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.enums import StatementBalanceEvidenceEnum
from app.services.statement_import import (
    BankAnchor,
    KnownOpening,
    ParsedStatement,
    StatementLine,
)


_FILE_CHAIN = StatementBalanceEvidenceEnum.FILE_CHAIN


_UNCORROBORATED = StatementBalanceEvidenceEnum.UNCORROBORATED


def _parsed(lines, stated, stated_on, *, window=None):
    """Return the file *lines* came from, declaring *window* or its extremes.

    The shape :func:`solve_effective_day` and :func:`resolve_anchor` take
    since plan step ``bank_import:X-f6b-1``: the claim and the declared
    window ride with the lines.  A CSV declares its first..last line day, so
    that is the default; a case about a QUIET day inside a declared window
    states one wider than its lines.
    """
    days = [line.posted_on for line in lines]
    start, end = window or (min(days), max(days))
    return ParsedStatement(
        external_account_id="X",
        lines=lines,
        declared_start=start,
        declared_end=end,
        stated_balance=stated,
        stated_balance_on=stated_on,
    )


def _line(day, amount, running=None):
    """Return one line, optionally carrying a running balance."""
    return StatementLine(
        posted_on=day,
        transaction_on=None,
        amount=Decimal(amount),
        description="X",
        merchant=None,
        source_category=None,
        external_id=None,
        running_balance=None if running is None else Decimal(running),
    )


def _chain(opening, moves, first_day=date(2026, 3, 1)):
    """Return lines whose running balances FOLLOW from *opening*, one per day."""
    balance = Decimal(opening)
    built = []
    for offset, amount in enumerate(moves):
        balance += Decimal(amount)
        built.append(
            _line(date.fromordinal(first_day.toordinal() + offset),
                  amount, balance)
        )
    return built


def _plain(moves, first_day=date(2026, 3, 1)):
    """Return lines with NO running balance -- every modern SECU export."""
    return [
        _line(date.fromordinal(first_day.toordinal() + offset), amount)
        for offset, amount in enumerate(moves)
    ]


def _known(amount):
    """Return a :class:`KnownOpening` for a solve to run against.

    Worked from a balance on the last day of February, before every line these
    cases build, so the opening IS that balance.
    """
    return KnownOpening(
        amount=Decimal(amount),
        worked_from=BankAnchor(
            day=date(2026, 2, 28), balance=Decimal(amount),
            evidence=_UNCORROBORATED, file_name="february.csv", import_id=1,
        ),
    )
