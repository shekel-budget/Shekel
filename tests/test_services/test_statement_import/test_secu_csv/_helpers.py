"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_import/test_secu_csv.py``, moved verbatim by
``tools/split``.
"""

from datetime import date

from app.enums import StatementSourceEnum

from tests.test_services.test_statement_import import _csv_builder as build


_SOURCE = StatementSourceEnum.SECU_CHECKING_CSV


#: Three days of ordinary activity, chronological.
_ENTRIES = [
    (date(2026, 3, 2), "-25.00", "POINT OF SALE DEBIT L340 COFFEE"),
    (date(2026, 3, 3), "1500.00", "ACH DEPOSIT TOWN OF CLAYTON  PAYROLL"),
    (date(2026, 3, 4), "-40.81", "POINT OF SALE DEBIT L340 FOOD LION"),
]


def _payload(**kwargs):
    """Return a well-formed three-line file, with overrides."""
    rows = build.chained("100.00", _ENTRIES)
    return build.build(rows, **kwargs), rows
