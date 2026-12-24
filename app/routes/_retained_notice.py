"""
Shekel Budget App -- the notice naming the rows a regeneration left in place

One sentence, flashed by every door whose pass can leave a row because its owner has
records against it: a bill's or a transfer's edit, one that does not repeat, the salary
and retirement pages' regenerations, and a card's terms and payment doors.  Split from
:mod:`app.routes._recurrence_conflict_chooser` when that reached the 1,000-line ceiling
(task#4809, ruling#3544): a row it names is reported and never asked about, so
it is no part of the chooser's question.

Route-layer module (leading underscore = route-internal) because it consumes Flask
``flash``.
"""
from flask import flash


def flash_retained_notice(retained) -> None:
    """Tell the owner which rows the pass left in place, and why.

    *retained* names the rows a pass neither removed nor moved because the owner
    has records against them -- purchases, a note, or a settled figure -- or an
    envelope's unspent budget was carried into them (plan step
    ``balance:X-ax``), and applying the definition change would have destroyed
    or re-attributed those (plan steps R10-a and R10-b, finding **N-292**).

    **Their AMOUNT still follows the definition, and the sentence says so**
    (**ruling#4961**).  It said such a row "kept the value it already had" and
    that nothing on it was changed, which stopped being true when a generated row
    came to store no figure (plan steps X-au-e and X-au-f): a new price reaches it
    through its own due date, held by the owner before this save or not.  The words
    are true at every door that flashes them: a bill's or transfer's edit, one that
    does not repeat, a paycheck's regeneration, and a change of the dates a card's
    payments follow, whether the card works a payment out or the owner priced it.
    **Unless the owner typed one** (task#6204): a row changed by hand that the schedule
    has dropped is named here too when it holds records, and it keeps what they typed.
    **Or it is from before the schedule the item has now**, one added or one repeating at
    another rhythm (task#6205, task#6441): it goes on reading the prices it was written with
    (``template_amount_service.open_next_series``), which the new amount is not one of.

    **It takes the IDS, not the exception.**  It read ``conflict.retained`` off
    a :class:`~app.exceptions.RecurrenceConflict` until plan step R10-b, whose
    third caller has no exception to hand it: the rule-less propagation RETURNS
    its retained ids rather than raising, because nothing there is a conflict
    the caller must catch.  Constructing an exception purely to carry a list
    past a function that reads one attribute of it is a data carrier wearing a
    control-flow type, which an adversarial review of that step named.

    **It is a notice, not a prompt, and that asymmetry is deliberate.**  The
    other two conflict kinds ask a question because either answer is a
    reasonable outcome; here the pass has already taken the only safe one.
    What the owner cannot be left without is KNOWING, since the alternative is
    an edit that quietly does less than it says: where it moved the dates, the
    row stands beside the new date's until the owner removes it.
    Acting on such a row is ordinary grid work -- move the purchases, or remove
    the row -- and offering an "apply anyway" button here would be building a
    destructive action nobody asked for.

    Args:
        retained: The row ids the pass left in place.  Empty flashes nothing.
    """
    if not retained:
        return
    count = len(retained)
    stayed, holds, keeps, had, them, their = (
        ("instance was", "it holds", "it keeps", "it had", "it", "Its") if count == 1
        else (
            "instances were", "they hold", "they keep", "they had", "them", "Their",
        )
    )
    flash(
        f"{count} upcoming {stayed} left in place because {holds} purchases, "
        f"notes or money carried from another paycheck. {their} amount still "
        f"follows the item you changed, so a new price in effect on the due "
        f"date applies, unless you typed one or {keeps} the price {had} before "
        f"this schedule began. Open {them} to change or delete {them}.",
        "warning",
    )


__all__ = ["flash_retained_notice"]
