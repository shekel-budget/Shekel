"""
Shekel Budget App -- Status Seam: the day he paid, corrected on a matched payment

A payment a bank line is matched to has two days (step#6537): the day he paid it, which says
which paycheck it counts in, and the day the bank took it, which is the line's until the match is
undone (ruling#563).  Its page shows both, and the first is his to put right.  With no line
matched the two are one box, whose save is :func:`~._seam.settle_day_for_status`'s.

One rule for a bill, a deposit and a transfer, which ``transaction_service`` and
``transfer_service`` each open a door to.  No Flask, no commit.
"""

from datetime import date
from typing import Optional

from app.exceptions import PageOutOfDate
from app.services import money_writer
from app.services.money_moved import Share
from app.services.status_seam._refusals import reject_a_day_before_the_schedule


def correct_day_paid(payment: Optional[Share], owner_id: int, day: date) -> None:
    """Say the day he paid *payment*, which a bank line is matched to.

    **A day the page drew says nothing**: its form posts the box on every save.  Asked before
    any refusal, so a payment older than the budget's first day is saved untouched.

    Does not flush.

    Args:
        payment: The payment, as it is recorded; ``None`` where the item holds none now.
        owner_id: The item's owner.
        day: The day the box posted.

    Raises:
        PageOutOfDate: When there is no such payment, or no bank line is matched to it.
        ValidationError: When *day* is before the budget's first day, and as
            :func:`app.services.money_writer.say_when_paid`.
    """
    if payment is None:
        raise PageOutOfDate("The payment this page showed has been undone.")
    if day == payment.happened.day:
        return
    reject_a_day_before_the_schedule(owner_id, day)
    money_writer.say_when_paid(payment.side.id, day)
