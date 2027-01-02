"""The one writer of money that moved: every act on a purchase or a payment is a function here.

step#6235, over ``docs/design/event_model.md`` section 8.  Money moved is read through
:mod:`app.services.money_moved` and written through this package, and each act is ONE
function for a purchase, a bill's payment and a transfer alike: what must follow from a
change is said once, where about twelve doors each used to set the table's columns and
decide it again.

**What each act is:**

* :func:`attach`: these records ARE this bank line (a match), and what the match made;
* :func:`release`: these matches end, each whole: their bank lines come free, and what only
  those lines said goes with them;
* :func:`remove`: these records leave the books;
* :func:`record`: money moved, for a purchase, a payment or a transfer;
* :func:`edit`: how much, what it is called, or the day it happened;
* :func:`move_account`: the money was on another account;
* :func:`state_bank_day`: the day the bank took it;
* :func:`say_when_paid`: the day he paid what a bank line is matched to;
* :func:`in_balance` and :func:`not_in_balance`: which typed balance had it, or had not;
* :func:`forget_unread`: what was said of balances its account no longer reads;
* :class:`HandEdit`: a person's save changed what a match made, which is then theirs.

Two are no act.  :func:`which_payment` is the sentence a refused day ends on, which
``transfer_service`` refuses a worked-out day with too; :func:`match_that_made` is the
match whose undo would still take a thing away.

**A record a bank line is matched to is not changed in what the line says of it, moved or
removed**: each act that would refuses, in one place (:mod:`._matched`), until
:func:`release` ends the match.

**Who decides, and who writes.**  A door reads what is there, refuses what it refuses, and
asks for an act by name; this package writes it.  An act told what is already true writes
nothing.  It takes ids and values, and the plan itself where money is recorded for one, or
leaves with one.  It answers with ids or with whether it wrote, and hands back no row of
money that moved.

**Where it sits.**  Above the reader (:mod:`app.services.money_moved`); below every door: the
status seam, the purchase doors, the transfer service, Reconcile and the match page.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask import, no commit.  The
caller owns the session boundary; an act that flushes says so.
"""

from ._account import move_account
from ._balance_link import forget_unread, in_balance, not_in_balance
from ._bank_day import owner_denies, say_when_paid, state_bank_day
from ._bank_line import Joined, Made, attach, release
from ._by_hand import HandEdit, match_that_made
from ._event import NewEvent, NewSide, Recorded, edit, record
from ._records import which_payment
from ._removal import remove

__all__ = [
    "HandEdit",
    "Joined",
    "Made",
    "NewEvent",
    "NewSide",
    "Recorded",
    "attach",
    "edit",
    "forget_unread",
    "in_balance",
    "match_that_made",
    "move_account",
    "not_in_balance",
    "owner_denies",
    "record",
    "release",
    "remove",
    "say_when_paid",
    "state_bank_day",
    "which_payment",
]
