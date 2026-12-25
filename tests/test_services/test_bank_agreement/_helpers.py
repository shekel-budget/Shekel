"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_bank_agreement.py``, moved verbatim by ``tools/split``.
"""

from decimal import Decimal

from app.enums import StatementBalanceEvidenceEnum, StatusEnum
from app.extensions import db
from app.services import bank_agreement
from app.services.balance_at import BalanceContext
from tests._test_helpers import add_txn


_UNCORROBORATED = StatementBalanceEvidenceEnum.UNCORROBORATED


_ZERO = Decimal("0.00")


def _settled(seed_user, period, name, amount, day, *, is_income=False):
    """Insert one SETTLED row whose cash moved on *day*."""
    return add_txn(
        db.session, seed_user, period, name, amount, is_income=is_income, settled_on=day,
        status_enum=StatusEnum.RECEIVED if is_income else StatusEnum.DONE,
    )


def _agreement(seed_user):
    """Return the comparison for the seed user's account."""
    return bank_agreement.bank_agreement(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
    )


def _day(agreement, on):
    """Return the one :class:`~app.services.bank_agreement.AgreementDay` for *on*."""
    return next(row for row in agreement.days if row.day == on)
