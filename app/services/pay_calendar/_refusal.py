"""Why no budget can hold something placed on a day the saved schedule does not cover.

The one sentence every door that places money by a day says when no saved pay
period covers that day (:meth:`~._calendar.PayCalendar.period_containing`
answers ``None``): the statement import's doors, placing a purchase, a deposit
or a match's difference (``statement_match._scope``), and the card page's
Redeem door, placing a redemption by hand (step#1038, task#5577).  It moved
here from ``statement_match._scope`` when the second package came to say it,
so the two cannot word one rule two ways.

Pure, as the calendar's other leaves are: no Flask symbol, no database
session, no clock.
"""

from datetime import date


def no_period_refusal(day: date, subject: str) -> str:
    """Return why no budget can hold something placed on *day*.

    **ONE spelling, because it is read in two places and raised in more**
    (plan step ``bank_import:X-gj-1a``).  The statement import's
    ``ReviewScope.period_holding`` and the Redeem door raise it when a write
    is attempted; the import's ``_leftovers._one_inflow`` and
    ``_leftovers._one_creatable`` read it to withhold the control BEFORE the
    owner presses anything, which is what keeps a chooser off a line the door
    would refuse.  It was spelled twice before that step, once for inflows
    only, so the screen and the door said different things about one rule --
    and the OUTFLOW direction said nothing at all and rendered a
    working-looking control (found by adversarial review 2026-08-29,
    reproduced on a swipe made the day before the calendar opens).

    Args:
        day: The civil day the money is placed by.  **Which day differs by
            subject** and the caller decides: a purchase is placed by the day
            it was MADE, a residual, an income row and a redemption by the day
            the money POSTED.
        subject: What is being placed, named as the owner would name it --
            "this purchase", "this redemption".  A refusal has to name the
            act.

    Returns:
        The sentence.  It carries no *nothing was changed* clause: that is
        true of a refused WRITE and false of a control withheld before one,
        and a reader that printed it beside an offer would be reporting a
        press that never happened.
    """
    return (
        f"No pay period covers {day.isoformat()}, so there is no budget for "
        f"{subject} to belong to.  Extend your pay schedule to cover that "
        f"day first."
    )
