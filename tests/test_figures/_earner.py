"""An account that earns interest, whose two balances differ, for the figure reader's tests."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from tests._test_helpers import (
    create_hysa_account,
    create_settled_cash_transaction,
    create_transfer,
)


@dataclass(frozen=True)
class Earner:
    """The ids and days the assertions name.

    Attributes:
        account: Typed at 600.00 on the third payday, earning 5% a year since.
        paid_on: The day 40.00 left it, two days into the fourth paycheck.
        moves_on: The day 25.00 is planned into it from checking, three days into the eighth.
    """

    account: int
    paid_on: date
    moves_on: date


def add_earner(seed_user, periods) -> Earner:
    """Commit what :class:`Earner` describes over the world ``build_world`` made."""
    account = create_hysa_account(seed_user, db.session, periods[2], Decimal("600.00"))
    paid_on = periods[3].start_date + timedelta(days=2)
    create_settled_cash_transaction(
        seed_user, periods[3], Decimal("40.00"), account=account, name="Withdrawn",
        settled_on=paid_on,
    )
    moves_on = periods[7].start_date + timedelta(days=3)
    create_transfer(
        seed_user, seed_user["account"], account, periods[7], Decimal("25.00"), due_date=moves_on,
    )
    db.session.commit()
    return Earner(account=account.id, paid_on=paid_on, moves_on=moves_on)
