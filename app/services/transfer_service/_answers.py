"""
Shekel Budget App -- Transfer Service: EVERYTHING ONE SAVE SAYS OF THE BALANCES THAT COULD HOLD IT

A save can answer three questions about a transfer: whether the balance typed for its card has
it (:mod:`._balance_answer`), whether the last one typed for the account paying that card had let
it go (:mod:`._paying_balance`), and whether the balance either account was opened with had it
already (:mod:`._opening_question`).  They are heard together before the save's first write, so
what one lacks refuses the save whole, and stored together once the save has written the records
they are kept on.

Flask-isolated; it never commits, and flushes only as :func:`~._balance_answer.side_id_of` says.
"""

from datetime import date

from app.models.transfer import Transfer
from app.services.transfer_service._balance_answer import (
    record_answer,
    said_of_the_card,
)
from app.services.transfer_service._opening_question import (
    heard_of_openings,
    record_opening_answers,
)
from app.services.transfer_service._paying_balance import (
    paying_answer,
    record_paying_answer,
)
from app.services.transfer_service._side_days import PairDays


def hear_the_answers(
    transfer: Transfer, updates: "dict[str, object]", stated: PairDays, *, dated: date,
) -> PairDays:
    """Read what a save says, refusing it where an answer it needs is missing or cannot be so.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields, mutated in place: what each answer leaves to be stored goes
            in, for :func:`record_the_answers`.
        stated: The days the save states, by side.
        dated: The day the save leaves the transfer planned for.

    Returns:
        *stated*, with what the save was told of the balances.

    Raises:
        AnswerRefused: As the three modules' own.
        PageOutOfDate: As the three modules' own.
    """
    of_the_card = said_of_the_card(
        transfer, updates, updates.pop("save_asks"), stated, dated=dated,
    )
    updates["said_of_the_card"] = of_the_card
    updates["paying_answer"] = paying_answer(
        transfer, updates.get("balance_answer"), updates.get("opening_answers", ()),
        dated=dated,
    )
    heard = heard_of_openings(transfer, updates, stated, dated=dated)
    updates["said_of_openings"] = heard
    in_the_cards = of_the_card.told is not None and of_the_card.told.already_in
    return stated._replace(
        told_of=frozenset(answer.balance_id for answer in heard),
        told_in=frozenset(answer.balance_id for answer in heard if answer.already_in),
        in_a_balance=stated.in_a_balance or in_the_cards,
    )


def record_the_answers(transfer: Transfer, updates: "dict[str, object]") -> None:
    """Store what :func:`hear_the_answers` heard, on the records the save has written.

    Args:
        transfer: The transfer, the save's status and days written.
        updates: The save's fields, what was heard taken out of them.
    """
    record_answer(transfer, updates.pop("said_of_the_card").told)
    record_opening_answers(transfer, updates.pop("said_of_openings"))
    record_paying_answer(transfer, updates.pop("paying_answer"))
