"""step#7085: a page answers "Can I afford it?", and the dashboard has a box that opens it.

**ruling#7679** ("Dashboard and Budget pages").  The page is new, ``/afford``, and asks before it
answers, so as it opens it says no amount.  The dashboard's box is empty and says ``0.00`` in
grey, last in its row of figures, so after the paycheck's end balance, what is still due this
paycheck and the next, and the lowest and highest points ahead.  A question is held by the page
that asks it alone, so no balance, total, ledger line or other page moves.

Not stated here, so a run on a dump holding one fails on the dashboard's two pages: another count
of figures before the box.  A bank balance apart from the app's says one more, and a schedule
with no paycheck after the running one, or no point ahead, says fewer.
"""

_DASHBOARD = ("page/dashboard", "page/dashboard/pulse")
#: How many amounts the row says before the box.
_BEFORE_THE_BOX = 5
_EMPTY_BOX = "0.00"


def expected(figures, _records):
    """Return *figures* with the new page, and the empty box on each page that draws the row."""
    becomes = {**figures, "page/afford": "no amount"}
    for name in _DASHBOARD:
        said = figures[name].split(", ")
        becomes[name] = ", ".join([*said[:_BEFORE_THE_BOX], _EMPTY_BOX, *said[_BEFORE_THE_BOX:]])
    return becomes
