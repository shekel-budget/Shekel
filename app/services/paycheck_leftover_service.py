"""One paycheck's own answer for money left over (step#6530).

An item says what normally happens to its money left over
(:mod:`app.services.leftover_setting_service`).  The owner may say otherwise for one
paycheck, on that paycheck's envelope, and
:class:`~app.models.paycheck_leftover_choice.PaycheckLeftoverChoice` is that choice.
This module says which rows offer one, what a paycheck then does, and stores it.

**Only what happens to the leftover reads a choice**: Carry Forward asks
:attr:`~app.models.transaction.Transaction.leftover_outcome_id`.  Whether a row takes
purchases, and the day it is due, stay the setting's (step#6530's Decision).

**Picking what the item normally does takes the choice back**: "as usual" is no row,
never a row that agrees, so that paycheck follows the setting again (a Decision on
step#6530).

Boundary discipline (``CLAUDE.md`` Architecture): rows and plain data in, plain data
out, no Flask import.  It MUTATES and does not commit.
"""

from dataclasses import dataclass

from app.exceptions import ValidationError
from app.extensions import db
from app.models.paycheck_leftover_choice import PaycheckLeftoverChoice
from app.models.transaction import Transaction
from app.utils.balance_predicates import is_projected
from app.utils.dates import day_with_year_if_not_this


@dataclass(frozen=True)
class PaycheckAnswer:
    """What an envelope's card shows of its paycheck's money left over.

    Attributes:
        in_force: The ``ref.leftover_answers`` id this paycheck follows: the
            owner's choice, or the item's answer where there is none.
        usual: The id the item's setting gives this paycheck.
    """

    in_force: int
    usual: int


def paycheck_answer(row: Transaction) -> PaycheckAnswer | None:
    """Return what *row*'s paycheck does with money left over, where it may be chosen.

    An envelope still planned, of an item that repeats.  A one-time item's card edits
    the item's own answer instead (ruling#6635, "2A" and "5A"), and a paid envelope
    has nothing left to carry or send back.

    Args:
        row: The row whose card is drawn.

    Returns:
        The answer, or ``None`` where the card offers no choice.
    """
    if row.is_placed or not is_projected(row) or not row.tracks_purchases:
        return None
    return PaycheckAnswer(
        in_force=row.leftover_outcome_id, usual=row.leftover_answer_id,
    )


def choose_for_the_paycheck(row: Transaction, answer_id: int) -> None:
    """Store *answer_id* as what *row*'s paycheck does with its money left over.

    For the paycheck *row* is in now, so a save that moves it states the choice for
    the one it moves to.  The row's counter advances with it, because its card shows
    the choice: a second card drawn before this save is refused as out of date.

    Args:
        row: The envelope, every other field of the save written.
        answer_id: The answer picked, a pooled one (the schema's rule).

    Raises:
        ValidationError: Where the paycheck offers no choice: its item became a bill
            there since the card was drawn, or the request is a crafted one.
    """
    offered = paycheck_answer(row)
    if offered is None:
        raise ValidationError(
            f'"{row.name}" has no money left over to choose for in the '
            f"{day_with_year_if_not_this(row.payday)} paycheck. Only an expense that "
            f"repeats, takes purchases and is not paid yet can differ for one "
            f"paycheck. Reload the page to see what it is now."
        )
    held = db.session.query(PaycheckLeftoverChoice).filter_by(
        transaction_template_id=row.template_id,
        scenario_id=row.scenario_id,
        pay_period_id=row.pay_period_id,
    ).one_or_none()
    if answer_id == offered.usual:
        if held is not None:
            db.session.delete(held)
    elif held is not None:
        held.leftover_answer_id = answer_id
    else:
        db.session.add(PaycheckLeftoverChoice(
            user_id=row.user_id,
            transaction_template_id=row.template_id,
            transaction_type_id=row.template.transaction_type_id,
            scenario_id=row.scenario_id,
            pay_period_id=row.pay_period_id,
            leftover_answer_id=answer_id,
        ))
    row.bump_for_its_rows()
    db.session.expire(row, ["leftover_choice"])


__all__ = ["PaycheckAnswer", "choose_for_the_paycheck", "paycheck_answer"]
