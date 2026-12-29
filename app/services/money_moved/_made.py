"""The day a payment into a card was SENT, off the bank line matched to it.

The card's website drops as soon as he pays and its file posts the payment a day or more
later (ruling#6700), so a balance typed in between already has it.  $800.00 typed for Jan
17 after $200.00 was sent that day and posted Jan 18: the $800.00 had the $200.00
(step#6768).  The card's own line states both days, and this reads the first.

**It is read off the line each time and stored nowhere else** (a Decision on step#6768): a
later file can lower a line's day, and undoing the match takes the day away with the line.

**Only a payment into a card, and only by its own bank line.**  A day he typed himself is
what he says of the card, so the line is not asked over it.  On every other account a balance
drops as the bank posts, and a purchase on a card is in a balance by its tick
(ruling#5060).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from sqlalchemy.orm import aliased

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatchMember
from app.services.account_projection import pays_a_card
from app.services.settle_day import recorded_settle_day
from app.services.transfer_legs import TransferLeg
from app.utils.bank_line_days import BankDays, first_day_sent


def days_payments_were_made(legs: Iterable[TransferLeg]) -> dict[int, date]:
    """Return the day each payment into a card among *legs* was sent, by its bank lines.

    One query for them all, and none where no leg is a payment into a card whose day a
    bank line shows.

    Args:
        legs: Transfer legs, each with its record.

    Returns:
        ``{record id: day}``: the earliest its lines state.  A payment whose match was
        undone has no line, and is absent.
    """
    record_ids = [leg.record.id for leg in legs if _a_card_line_shows(leg)]
    if not record_ids:
        return {}
    payment, line = aliased(StatementMatchMember), aliased(StatementMatchMember)
    lines: dict[int, list[BankDays]] = {}
    for record_id, shown in (
        db.session.query(payment.transaction_entry_id, BankStatementLine)
        .join(line, line.match_id == payment.match_id)
        .join(
            BankStatementLine, BankStatementLine.id == line.bank_statement_line_id,
        )
        .filter(payment.transaction_entry_id.in_(record_ids))
    ):
        lines.setdefault(record_id, []).append(shown.days)
    return {
        record_id: first_day_sent(together) for record_id, together in lines.items()
    }


def _a_card_line_shows(leg: TransferLeg) -> bool:
    """Return whether *leg* is a payment arriving on a card, its day a bank line's."""
    return (
        leg.is_income
        and (shown := recorded_settle_day(leg.record)) is not None
        and shown.basis is SettledDayBasisEnum.OBSERVED
        and pays_a_card(leg.transfer.to_account)
    )
