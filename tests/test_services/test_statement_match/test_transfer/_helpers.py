"""What the TRANSFER door wrote, read back; :mod:`tests._made_transfers` stages its cases."""

from app.extensions import db
from app.models.statement_match import StatementMatch
from app.models.transfer_template import TransferTemplate
from app.services import balance_at
from app.services.balance_at import BalanceContext
from tests._empty import EMPTY_LIST
from tests._events import event_of, matches, side_on
from tests._made_transfers import transfers_of


def definitions_of(seed_user):
    """Return every transfer definition of the owner's, oldest first."""
    return (
        db.session.query(TransferTemplate)
        .filter(TransferTemplate.user_id == seed_user["user"].id)
        .order_by(TransferTemplate.id)
        .all()
    )


def the_stored_match():
    """Return the one stored match, which the app's plan of an undo takes."""
    return db.session.query(StatementMatch).one()


def nothing_written(seed_user):
    """Whether no transfer, no definition and no match act of the owner's exists."""
    return (
        transfers_of(seed_user) == EMPTY_LIST and definitions_of(seed_user) == EMPTY_LIST
        and not matches()
    )


def balance_of(seed_user, account, day):
    """Return what the books say *account* holds at the close of *day*."""
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id, scenario=seed_user["scenario"],
            as_of=day,
        ),
        day,
    )


def bank_day_on(transfer, account):
    """Return the bank's day for *transfer*'s side on *account*, and how it is known."""
    return side_on(event_of(transfer), account).bank_day
