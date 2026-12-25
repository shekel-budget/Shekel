"""The one writer of money that moved: every act on a purchase or a payment is a function here.

step#6235, over ``docs/design/event_model.md`` section 8.  Money moved is read through
:mod:`app.services.money_moved` and written through this package, and each act is ONE
function for a purchase, a bill's payment and a transfer alike: what must follow from a
change is said once, where about twelve doors each used to set the table's columns and
decide it again.

**What each act is:**

* :func:`attach`: these records ARE these bank lines (a match), and what the match made;
* :func:`release`: these records leave whatever bank lines they were joined to;
  :func:`free_lines` does it for a record leaving the books or its account, once the page
  is found to have named each line that frees.

**Who decides, and who writes.**  A door reads what is there, refuses what it refuses, and
asks for an act by name; this package writes it.  An act told what is already true writes
nothing.  It takes ids and values and answers in values (:class:`~app.services.money_moved.Share`),
never a live row, so nothing it returns can be written on.

**Where it sits.**  Above the reader (:mod:`app.services.money_moved`), the reads of what a
removal would free (:mod:`app.services.match_withdrawal`) and the page check
(:mod:`app.services.match_press`); below every door: the status seam, the purchase doors,
the transfer service, Reconcile and the match page.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no commit.  The
caller owns the session boundary; an act that flushes says so.
"""

from ._bank_line import Joined, Made, attach, release
from ._freeing import (
    LEFT_THE_BOOKS,
    MOVED_ACCOUNTS,
    RE_RECORDED,
    UNDONE,
    free_lines,
)

__all__ = [
    "Joined",
    "LEFT_THE_BOOKS",
    "MOVED_ACCOUNTS",
    "Made",
    "RE_RECORDED",
    "UNDONE",
    "attach",
    "free_lines",
    "release",
]
