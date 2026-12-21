"""The figures every reader takes from a file, graded through the CHECKING reader.

Plan task plan#5050 of ``bank_import:X-hf`` (plan#1242) moved these rules out of
the CSV reader into :mod:`app.services.statement_import._payload`, so that the
card's reader has the same ones; its own cases are ``test_capital_one_ofx``'s.
What is here is what the move CHANGED for the checking file, and the one thing
the two readers must do differently.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.services.statement_import import StatementParseError, parse_statement

from tests.test_services.test_statement_import import _csv_builder as build


def _parse_debit(cell):
    """Read a checking file whose one line's Debit cell holds *cell*."""
    row = build.row(date(2026, 3, 2), "-25.00", "CORNER BOOKSHOP")
    row[9] = cell
    return parse_statement(
        StatementSourceEnum.SECU_CHECKING_CSV,
        build.build([row], totals=build.totals_row([row], debit="-1234.56")),
    )


def test_a_checking_figure_drops_its_DOLLAR_SIGN_and_THOUSANDS_comma():
    """The marks this bank writes; the card's reader refuses both, because the
    OFX standard lets a comma be the decimal point."""
    assert _parse_debit("-$1,234.56").lines[0].amount == Decimal("-1234.56")


@pytest.mark.parametrize("cell, said", [
    # Both reached the database before the move, which refused them in its own
    # words: ``ck_bank_statement_lines_amount_real_nonzero``, and a
    # ``Numeric(12, 2)`` overflow.
    ("0.00", "moves no money: its amount is '0.00'"),
    ("-10000000000.00", "too large to record: '-10000000000.00'"),
])
def test_an_amount_the_database_would_refuse_is_refused_FIRST(cell, said):
    """In a sentence that names the figure, with nothing staged."""
    with pytest.raises(StatementParseError, match=said):
        _parse_debit(cell)
