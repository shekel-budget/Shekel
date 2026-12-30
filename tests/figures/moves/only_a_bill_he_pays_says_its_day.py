"""step#7066: on the Budget grid only a bill its owner pays by hand has its due day drawn.

**ruling#7694**, and the step's Decision of 2026-12-30.  No amount, balance or total moves.  An
unpaid or paid item whose due day is not its payday drew it under its amount, "Due: 1/29".  Read
before anyone has ticked a bill as theirs to pay, as here, every item is left alone: the words
leave the cell, and its label says the day after all else, "-- due 1/29".
"""

import re

#: The day a cell drew last, under all its other words.
_DUE = re.compile(r" Due: (\d+/\d+)$")


def expected(figures, _records):
    """Return *figures* with each day a cell drew said by its label instead."""
    becomes = dict(figures)
    for name, words in figures.items():
        if name.startswith("cell/") and name.endswith("/shows") and (due := _DUE.search(words)):
            says = f"{name.removesuffix('shows')}says"
            becomes[name] = words[:due.start()]
            becomes[says] = f"{figures[says]} -- due {due[1]}"
    return becomes
