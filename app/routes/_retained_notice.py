"""
Shekel Budget App -- the notice naming the rows a regeneration left in place

One sentence, flashed by every door whose pass can leave a row because its owner has
records against it: a bill's or a transfer's edit, one that does not repeat, the salary
and retirement pages' regenerations, and a card's terms and payment doors.  Split from
:mod:`app.routes._recurrence_conflict_chooser` when that reached the 1,000-line ceiling
(task plan#4809, ruling plan#3544): a row it names is reported and never asked about, so
it is no part of the chooser's question.

Route-layer module (leading underscore = route-internal) because it consumes Flask
``flash``.
"""
from flask import flash


def flash_retained_notice(retained) -> None:
    """Tell the owner which rows the pass left alone, and why.

    *retained* names the rows a pass declined to touch because the owner has
    records against them -- purchases, a note, or a settled figure -- and
    applying the definition change would have destroyed or re-attributed those
    (plan steps R10-a and R10-b, finding **N-292**).

    **It takes the IDS, not the exception.**  It read ``conflict.retained`` off
    a :class:`~app.exceptions.RecurrenceConflict` until plan step R10-b, whose
    third caller has no exception to hand it: the rule-less propagation RETURNS
    its retained ids rather than raising, because nothing there is a conflict
    the caller must catch.  Constructing an exception purely to carry a list
    past a function that reads one attribute of it is a data carrier wearing a
    control-flow type, which an adversarial review of that step named.

    **It is a notice, not a prompt, and that asymmetry is deliberate.**  The
    other two conflict kinds ask a question because either answer is a
    reasonable outcome; here the pass has already taken the only safe one and
    the row is untouched.  What the owner cannot be left without is KNOWING,
    since the alternative is a rename that quietly does less than it says.
    Acting on such a row is ordinary grid work -- move the purchases, or remove
    the row -- and offering an "apply anyway" button here would be building a
    destructive action nobody asked for.

    Args:
        retained: The row ids the pass left untouched.  Empty flashes nothing.
    """
    if not retained:
        return
    count = len(retained)
    noun = "instance" if count == 1 else "instances"
    flash(
        f"{count} upcoming {noun} kept the value it already had, because you "
        f"have purchases or notes recorded against it. Nothing was changed or "
        f"removed there. Open the instance to move or clear those records if "
        f"you want the new setting applied to it.",
        "warning",
    )


__all__ = ["flash_retained_notice"]
