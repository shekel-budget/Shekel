"""The one writer of money that moved: every act on a purchase or a payment is a function here.

step#6235, over ``docs/design/event_model.md`` section 8.  Money moved is read through
:mod:`app.services.money_moved` and written through this package, and each act is ONE
function for a purchase, a bill's payment and a transfer alike: what must follow from a
change is said once, where about twelve doors each used to set the table's columns and
decide it again.

**What each act is:**

* :func:`attach`: these records ARE these bank lines (a match), and what the match made;
* :func:`release`: the bank lines these records are matched to come free, each match whole, and
  what only those lines said goes with them;
* :func:`remove`: these records leave the books, their bank lines freed first;
* :func:`record`: money moved, for a purchase, a payment or a transfer;
* :func:`edit`: how much, what it is called, or the day it happened;
* :func:`close_at_nothing`: a transfer was marked Paid and nothing moved;
* :func:`move_account`: the money was on another account, its bank lines freed likewise;
* :func:`state_bank_day`: the day the bank took it;
* :func:`in_balance` and :func:`not_in_balance`: which typed balance had it, or had not;
* :func:`forget_unread`: what was said of balances its account no longer reads;
* :class:`HandEdit`: a person's save changed what a match made, which is then theirs.

:func:`which_payment` is no act: it is the sentence a refused day ends on, which
``transfer_service`` refuses a worked-out day with too.

**Who decides, and who writes.**  A door reads what is there, refuses what it refuses, and
asks for an act by name; this package writes it.  An act told what is already true writes
nothing.  It takes ids and values, and the plan itself where money is recorded for one, or
leaves with one.  It answers with ids, with what came free or with whether it wrote, and hands
back no row of money that moved.

**Where it sits.**  Above the reader (:mod:`app.services.money_moved`), the reads of what a
removal would free (:mod:`app.services.match_withdrawal`) and the page check
(:mod:`app.services.match_press`); below every door: the status seam, the purchase doors,
the transfer service, Reconcile and the match page.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no commit.  The
caller owns the session boundary; an act that flushes says so.
"""

from ._account import move_account
from ._balance_link import forget_unread, in_balance, not_in_balance
from ._bank_day import owner_denies, state_bank_day
from ._bank_line import Joined, Made, attach, release
from ._by_hand import HandEdit
from ._event import Figure, NewEvent, NewSide, close_at_nothing, edit, record
from ._freeing import LEFT_THE_BOOKS, RE_RECORDED, UNDONE
from ._records import which_payment
from ._removal import remove

__all__ = [
    "Figure",
    "HandEdit",
    "Joined",
    "LEFT_THE_BOOKS",
    "Made",
    "NewEvent",
    "NewSide",
    "RE_RECORDED",
    "UNDONE",
    "attach",
    "close_at_nothing",
    "edit",
    "forget_unread",
    "in_balance",
    "move_account",
    "not_in_balance",
    "owner_denies",
    "record",
    "release",
    "remove",
    "state_bank_day",
    "which_payment",
]
