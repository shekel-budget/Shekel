"""
Shekel Budget App -- Status seam: the COVERING MOVEMENT a settle writes.

Plan step **balance:X-bi-3a**, rulings **R-BAL39** and **R-BAL41**.  A bill
ticked Paid used to record what moved on the bill row alone -- its own
``settled_amount`` beside how the figure was known -- while an envelope's
purchases were each a row of money that moved.  Every settle now records its
money the envelope's way: the MANUAL branch's settlement is recorded as ONE
covering movement, a ``budget.transaction_entries`` row carrying the figure
the settle booked, who wrote it, the day the money moved and how that day is
known, and the statement that showed it.  ``X-bi-3d`` cut every
already-settled row over to this shape, ``X-bi-4a`` re-pointed the fold and
the posting writer onto movements, ``X-bi-4b-1`` every other reader of the
record (``row_valuation.settled_figure`` sums the row's entries; ``_record``'s
reads take the movement's figure and source), and ``X-bi-4b-2``
deleted the row's own two columns, ``settled_amount`` / ``settled_basis_id``
(migration ``45f10b870c8b``), so the movement is the record's ONE home
(ruling **R-BAL80**).

**Why the seam, and not the settle verb.**  ``apply_status_change`` is the ONE
writer of a row's settlement record (plan step X-au-c3), reached by every
settle door of a row and the transaction settle verb
(``transaction_service._settle.settle_transaction``); a transfer's record is
written by the seam's Transfer arm (:mod:`._side`, through
``apply_status_to_all_three``).  The covering movement is that record's new
home, so it is written where the record is: a second call site in each verb
would be the maintenance contract rule 14 deletes, and a verb added later
would inherit the write with none of the seam's refusals.

**The movement IS the money** (plan step ``balance:X-bi-4a``, ruling
**R-BAL80**).  The fold's fact producer reads every dated movement and no row
(``money_moved.moved_on``), the ledger books each one and
nothing for the row (``ledger_lines.purchase_target``, over the owner's
movements), and the statement matcher offers a settled row AS
its covering movement, priced at what it moves
(``cash_ledger.movement_cash_leg``, rulings **R-BAL81** and **R-CC43**), and
values the record an accepted match names at the same figure; the one reader says
which of a row's records is a purchase (``money_moved.Share.is_purchase``), so the
mirror is never offered as one.
Through ``X-bi-3e`` the first two also read the row's own leg,
``cash_ledger.settled_cash_leg`` -- the recorded figure MINUS its posted
purchases, exactly zero for a covered bill by ruling **R-FM**'s identity --
so the write here was balance-neutral by construction; the matcher read it
one step longer, and it is deleted.  None of those readers
branches on the row's kind.

**A payment is stored only while its row is paid** (step#6229, its first
Decision, under ruling#2030: "Undo payment" removes that payment and its
figure and reopens the bill).  Leaving the settled band says the money did not
move, so the row's covering movement is taken off the books
(:func:`_undo_payment`) and the row records nothing: the next Paid prices from
the plan, on the row's own account, and writes a new movement.  From plan step
``X-bi-3e-2`` until then a revert un-dated the movement and kept it (ruling
**R-BAL61**), as memory for the next Paid, because the page locked a paid
row's fields and told the owner to set it back to change them.  A purchase is
not the row's payment and stays (ruling **R-BAL375**): an envelope closed
from its purchases reopens with them.

**Two acts take the movement off** (:func:`_withdraw`), each through the
ONE act that does (``money_writer.remove``, ruling **R-CC54**),
which takes it out of every match naming it before it deletes it (finding
**CC-358**): that undo, and a correction to ``$0.00``, which
``ck_transaction_entries_positive_amount`` lets no movement carry.  Every
purchase-meaning reader still asks
:attr:`~app.models.transaction.Transaction.purchases`, the entries less the
mark (ruling **R-BAL68**), and the family readers named above keep ``entries``.

**Which entry is the covering movement is a STORED fact of the movement**
(``transaction_entries.covers_settlement``), never a derivation over the
row.  A first cut read "a settled row that stores a figure holds no
purchases, so its entries are the seam's" -- and a door refuted it at the
time: *Track individual purchases* unticked on a settled envelope, then a
figure typed over it, left a ``corrected`` record beside real purchases
(``test_release``'s container-beyond-the-door case drove it end to end), and
under the derivation the seam would have overwritten one of those purchases
as its mirror.  Ruling **R-BAL78** (plan step ``balance:X-bi-4a``) refuses
that typed figure at the verb and at the seam, so the state is
unrepresentable now and the case grades the refusal; the mark stays a stored
fact anyway, because a reader that is correct only while every door keeps a
rule is a contract nobody can see.  So the seam marks what it writes, finds
it by the mark, the entry doors refuse to touch a marked row, and a partial
unique index holds the count at one per row.

**Every settled row is covered, whatever its kind, and the kinds arrived one
leaf at a time.**  ``X-bi-3a`` covered EXPENSE parents; ``X-bi-3b`` covered
INCOME parents once a movement's direction was its parent's everywhere it is
read (``cash_ledger.movement_cash_leg``, ruling **R-BAL35**) -- until then
six readers spelled *a purchase is money leaving* and a covered paycheck read
``-figure``; ``X-bi-3c`` covered the two shadows of a TRANSFER.  A
transfer's sides have their own arm since plan step ``balance:X-bi-6-4d-2``
(:mod:`._side`, through ``transfer_service._status.apply_status_to_all_three``),
which writes each side's record under the transfer's side link.  Each side's
record moves the transfer's one figure in its own side's direction --
``-figure`` off the from-account, ``+figure`` into the to-account -- through
the same producer a bill's and a paycheck's read.

**A transfer's movements BOOK, each as its own pair, since plan step
``balance:X-bi-6-3``** (ruling **R-BAL45**'s shape C, built under
**R-BAL101**).  The ledger books each side's record on its own day
against the owner's Transfers-in-transit account -- ``{from-side
account -figure, transit +figure}`` and ``{to-side account +figure, transit
-figure}`` -- by the ONE movement rule every purchase and covering
movement books by (``ledger_lines.purchase_target``, the counter leg dispatched by
the parent's shape), so the walk and the ledger read one movement each and
nothing is mirrored between them.  Through ``X-bi-6-1b`` the ledger booked
the pair as ONE entry off the income shadow's record and every
purchase-posting door returned for a shadow's entries -- the interval ruling
**R-BAL45** accepted, closed when that step gave the writer its per-movement
shape.  The two sides' days part since ``X-bi-6-4c-3`` (ruling **R-BAL142**:
each side keeps its own day, a side with no evidence borrows the other's, or on
a card keeps the payment's own date, **ruling#4906**), and
each side's record takes its own through the Transfer arm (:mod:`._side`).
Posting a shadow's movement through the purchase source with a CATEGORY
counter was rejected at R-BAL45: a transfer between two of the owner's
accounts is neither income nor expense, which is what the transit counter
says.

**A movement's account is its own -- where its money moved** (rulings
**R-BAL46**, **R-BAL75**, **R-BAL76**).  The co-located key that held it to
its parent's, ``fk_transaction_entries_parent_account``, is dropped since
plan step ``credit_card:CC-5-1``; a transfer side's record is held to its
endpoint by its side key, and a paid transfer's endpoints do not move
(``transfer_service._endpoints._resolve_endpoints``).  **The movement this
module writes books on the TENDER** (plan step ``credit_card:CC-5-3``,
rulings **R-CC15** and **R-CC42**): the account the
:class:`~app.services.status_seam._record.Settlement` names when the door
named one -- the card, for a bill the owner charged to it -- else the seam's
one default, :func:`~._record.tender_account_id_of` (the row's own account,
where it is EXPECTED to be paid from; for a correction of a settled row, the
account its movement is on).  A named tender re-points a settled row's
movement (:func:`_cover`: its balance link released, the day re-graded
against the new account's opening); and a settled row is worth its
covering movement's cash ON THE ACCOUNT ASKED ABOUT (ruling **R-CC40**).

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask imports;
mutates in place and never commits; the withdraw arm's match step FLUSHES
when a match named the movement, and the caller owns the session boundary.
An undo takes the mirror off the books, so the worked-out ledger, which reads
the movements, has nothing of the row's to post; on a card the reopened row is
a plan item again, which its books count from its own date (task#4583,
``balance_at.card_books``).  A transaction's verb
reconciled the stored ledger after the seam returned, reversing the
movement's legs, until task#3097 deleted that with the stored
ledger's transaction doors, and a transfer's update reconciled it through the
pair's own door (``posting_service.sync_transfer_postings``) until
task#3075 deleted the transfer doors'.  Money is
``Decimal`` throughout, read off the
:class:`~app.services.status_seam._record.Settlement` the seam was handed.

**One READ lives here too** (task#3114):
:func:`pending_payment_withdrawal`, what the re-point and the withdrawal
below would take out of the matches, for the screens that say so before the
press.  It sits beside the two writes it twins.
"""

from __future__ import annotations

import logging
from functools import partial
from typing import Optional

from app.extensions import db
from app.models.transaction import Transaction
from app.services import match_withdrawal, money_writer
from app.services.match_press import Press
from app.services.money_moved import payment_of
from app.services.settle_day import SettleDay
from app.services.status_seam._record import (
    Settlement,
    booked_tender_id,
)
from app.utils.log_events import BUSINESS, EVT_CREDIT_UNMARKED, log_event

logger = logging.getLogger(__name__)


def _cover(
    row: Transaction, settlement: Settlement, day: SettleDay, press: Press | None,
) -> None:
    """Record *row*'s payment, correct the one it holds, or take it away at ``$0.00``.

    **A ``$0.00`` settlement writes NO movement** -- zero movements is a
    legal count and ``ck_transaction_entries_positive_amount`` (``<> 0``)
    says a movement of nothing is not one -- so a re-record to zero
    withdraws an existing mirror.  The same arm ruling **R-BAL40** gives the
    cutover.  Reachable: a bill budgeted at ``$0.00`` marked paid, or a typed
    ``$0.00`` on the panel or the popover (both schemas admit it).

    **A settle records a NEW payment and a correction corrects the one the
    settled row holds**, found by its mark: its account, its figure and who said so,
    the plan's name as it reads now, and its day.  The id survives a correction, so
    a match or a log line that named it still names it.  A row that is not settled
    holds no payment (step#6229), so a settle never meets one.

    **And books it on the TENDER** (plan step ``credit_card:CC-5-3``, rulings
    **R-CC15** and **R-CC42**): the account the record names when the door
    named one, else the seam's one default (:func:`~._record.booked_tender_id`
    over :func:`~._record.tender_account_id_of`) -- the row's own account for a
    settle, the movement's own for a correction naming none -- and only a
    NAMED tender moves a payment.  **It moves first, checked against the day the
    act leaves it with**, which the payment is given last: a payment dated before
    the card's opening is refused, and one corrected in one Save to the day after
    AND the card is not refused for the day it is leaving (the review of plan step
    ``CC-5-3``).

    **A payment made on a row that was paid with none starts clean** (step#6236): it is
    dated the day the act gives it and no typed balance is said to have it, as after
    an undo and a new Paid.  A bill's own tick is never lost so: a payment ticked in a
    balance is not corrected to ``$0.00`` (:func:`~._way_back.reject_nothing_moved`).
    **An envelope ticked closed on its purchases hands nothing on**, since closing it did
    not say the balance had its money: each purchase is ticked by itself.  Worked, a
    high-yield account opened with $1,000.00: an envelope closed on the $1,000.00 typed for
    Jan 5, its $40.00 purchase left unticked, then emptied and given $40.00, the bank's line
    Jan 7.  $960.00 from Jan 7; handed the tick, it read $1,000.00.

    Args:
        row: The row, its status already written.
        settlement: What moved, who said so and where.
        day: The day the act leaves the payment with.
        press: The save's press, or ``None`` when its door named nothing.
    """
    if not settlement.amount:
        _withdraw(row, press)
        return
    figure = money_writer.Figure(settlement.amount, settlement.source)
    account_id = booked_tender_id(row, settlement.account_id)
    held = _payment_ids(row)
    if not held:
        money_writer.record(
            row, [money_writer.NewSide(account_id, day)],
            # By the owner, whose row it is: the seam records it on their behalf.
            money_writer.NewEvent(figure, by_user_id=row.user_id, name=row.name),
        )
        return
    (payment_id,) = held
    money_writer.move_account(payment_id, account_id, day=day.day, press=press)
    money_writer.edit(payment_id, figure=figure, name=row.name)
    money_writer.state_bank_day({payment_id: day})


def _withdraw(
    row: Transaction, press: Press | None, *,
    because: str = money_writer.RE_RECORDED,
) -> None:
    """Take *row*'s covering movements off the books: the act leaves nothing for one to record.

    Its two callers' states (module docstring): a ``$0.00`` figure, which
    ``ck_transaction_entries_positive_amount`` lets no movement carry, and a
    payment undone (:func:`_undo_payment`), which names itself in *because*,
    the withdrawal event's sentence.

    **Through the ONE act that takes a movement off the books** (plan step
    ``credit_card:CC-5-4a-3``, ruling **R-CC54**;
    ``money_writer.remove``): out of every match naming it,
    deleted, and taken out of ``row.entries``.  Until that step this deleted the
    payment itself and asked no match (finding **CC-358**): the act naming it
    kept its bank line alone, and matching that line again raised on
    ``uq_statement_match_members_line``.  The screen that offers the act
    says what it frees first (ruling **R-CC56**: the full-edit popover,
    reading :func:`pending_payment_withdrawal`) and posts back what it named;
    the act refuses a press whose freed lines differ from what its page named
    (plan step ``credit_card:CC-5-4a-5``, ruling **R-CC127**), so a door with
    no caption withdraws nothing a match names.

    Args:
        row: The transaction, with ``entries`` loaded or loadable.
        press: The save's press, or ``None`` when its door named nothing.
        because: The withdrawal event's sentence.
    """
    held = _payment_ids(row)
    if held:
        money_writer.remove(held, row.user_id, because=because, press=press)


def pending_payment_withdrawal(
    row: Transaction,
) -> match_withdrawal.MatchWithdrawal | None:
    """Return what taking *row*'s payment out of its matches would withdraw, or ``None``.

    **The read twin of the two writes above**: the move to another account
    (:func:`_cover` calls ``money_writer.move_account``)
    and the removal an undo and a ``$0.00`` record make (:func:`_withdraw`
    calls ``money_writer.remove``), so a caption that names the
    lines and the act under it come from one derivation, the shape the delete
    dialog has over ``preview_deletion``.  One read serves both, because an
    act names the MOVEMENT and neither write keeps it named.

    The full-edit popover's read, for its captions and the presses under
    them.  The grid's cells asked it of many rows at once too, until step#6229
    left Credit no payment to move.

    Args:
        row: The row, with ``entries`` loaded or loadable.

    Returns:
        A :class:`~app.services.match_withdrawal.MatchWithdrawal`, or
        ``None`` when the row holds no payment, which asks nothing of the
        session.

    Raises:
        ValueError: From :func:`~app.services.money_moved.payment_of`, on a row
            holding two payments.
    """
    payment = payment_of(row)
    if payment is None:
        return None
    return match_withdrawal.pending_for_movements([payment.side.id])


def _undo_payment(
    row: Transaction, press: Press | None, *, off_the_card: bool,
) -> None:
    """Take *row*'s payment away: it left the settled band, so nothing moved.

    **Undo payment** (step#6229, ruling#2030), and every door that takes a row
    out of the band reaches it, whichever account the payment is on.  The payment leaves through
    the one removal act (:func:`_withdraw`), which withdraws a match naming it,
    so its bank line waits to be matched again; it frees that line only where
    *press*'s page named it (ruling **R-CC127**).  A row holding no payment --
    an envelope closed from its purchases, a ``$0.00`` close -- has none to
    take, and its purchases are not touched.

    **A row taken off a credit card is logged here** (``credit_unmarked``,
    naming the card), the one place every such door reaches.  Owed to the *press*,
    which logs it only once the save is not refused.

    Args:
        row: The transaction, its status and day already written.
        press: The save's press, or ``None`` when its door named nothing.
        off_the_card: Whether the payment is on a card the row was put on
            from another account (``status_seam.is_put_on_a_card``), read by
            the seam before it assigned the status.

    Raises:
        PageOutOfDate: When the payment's match would free a line *press*'s
            page did not name.
        ValidationError: A companion's press that would free one (ruling
            **R-CC130**).
    """
    card_account_id = (
        payment_of(row).side.account_id if off_the_card else None
    )
    _withdraw(row, press, because=money_writer.UNDONE)
    if card_account_id is None:
        return
    taken_off = partial(
        log_event, logger, logging.INFO, EVT_CREDIT_UNMARKED, BUSINESS,
        "Transaction taken off a credit card",
        user_id=row.user_id,
        transaction_id=row.id,
        card_account_id=card_account_id,
    )
    if press is None:
        taken_off()
    else:
        press.owe_event(taken_off)


def _payment_ids(row: Transaction) -> list[int]:
    """Return the id of *row*'s payment, by which the writer is told of it, or nothing.

    A payment this same save made has none until it is flushed.  Only then is there a flush:
    a save that corrects a payment writes its row once.
    """
    if any(movement.id is None for movement in row.covering_movements):
        db.session.flush()
    return [movement.id for movement in row.covering_movements]


def say_when_closed(row: Transaction, day: SettleDay) -> None:
    """Keep the day *row* was closed on the plan itself, where it holds no payment to say it.

    **The one writer of ``closed_on``** but for the seam's own clearing of it, and what keeps
    a paid row's day in one place: a payment says its own, and a row holding one says none.
    Asked last, once the act has made, corrected or taken away the payment.

    Two acts take the payment off a row that stays settled, and the day it was paid is then
    the day the row was closed: a correction to ``$0.00``, and the delete of a repeating
    bill's paid row, which stays in the table (``transaction_service.delete_transaction``).

    Args:
        row: The settled row.
        day: The day the act leaves it settled on.  Not asked against the day its account
            opened: no money moved.
    """
    row.closed_on = None if row.covering_movements else day.day


def record_clearing(row: Transaction, anchor_id: int) -> None:
    """Record WHICH typed balance already had *row*'s payment in it (ruling **R-FL**).

    For the reconcile panel's transaction arm, which writes the link AFTER the settle verb
    returns: the verb is shared with the grid's Mark Paid, which no balance has shown.

    **The payment is on the balance's account.**  The panel offers the rows planned on that
    account and its settle names no tender, so the seam books the payment there too, and
    ``fk_transaction_entries_reconciled_by`` holds the link to it.  A row closed from its
    purchases, or at ``$0.00``, has no payment to link: its purchases are ticked by
    themselves, and nothing moved at ``$0.00``.

    Args:
        row: The settled transaction the balance showed.
        anchor_id: The ``account_anchor_history`` row that was being read.
    """
    money_writer.in_balance(_payment_ids(row), anchor_id)


def sync_covering_movement(
    row: Transaction,
    *,
    day: Optional[SettleDay],
    settlement: Optional[Settlement],
    press: Press | None = None,
    off_the_card: bool = False,
) -> None:
    """Record what the act says of *row*'s payment.

    Called by ``apply_status_change`` after it has written the row's status, and
    only for a move that starts or ends in the settled band
    (:func:`~app.utils.balance_predicates.touches_settled_band`, which the
    seam asks before it assigns the status).  Three cases, total over what the
    seam calls it for:

    * **out of the band** -- the payment is undone (:func:`_undo_payment`);
    * **in the band with a record** -- the row is settling, or its figure or
      tender is corrected: ensure one covering movement carries the record
      (``_cover``), or none for a ``$0.00`` figure.  A ``purchases`` record
      covers nothing: the row's purchases are the record, and only a settle
      states one, on a row that holds no payment yet (step#6229);
    * **in the band with none** -- a settle-day correction, whose day the
      payment takes, or an identity re-submit, whose day is the payment's own
      and moves nothing (``money_writer.state_bank_day``).

    In the band, the row then says when it was closed where it holds no payment
    to say so (:func:`say_when_closed`).

    **The day is the act's, never a copy the row holds** (step#6236, finding#1554):
    what a door stated, else what the payment already says.  Until then this copied
    the row's day over the payment's at every save, and a rule that only ever raised
    how a day is known kept the copy from undoing what the bank had shown.

    **The seam does not call it for a row in the band neither before nor
    after the act**: such a row holds no movement, and reading it would cost a
    lazy load of the row's ``entries`` and a mid-update autoflush for a no-op
    wherever the caller has not loaded them.
    The seam asks the predicate the transfer seam's arm and status writer
    ask (``_side.sync_side_records``,
    ``transfer_service._status.apply_status_to_all_three``); this arm
    returned on the same test spelled over a ``was_settled`` its caller
    computed until task#2139.
    The seam refuses a record beside a non-settled status before it gets here
    (``reject_settlement_without_settled_status``), so *settlement* is
    ``None`` whenever *day* is.

    Args:
        row: The transaction the seam just wrote.
        day: The day the act leaves the row settled on, or ``None`` when it
            leaves the row out of the settled band.
        settlement: The record the seam was handed for this act, or ``None``.
        press: The save's :class:`~app.services.match_press.Press` (ruling
            **R-CC135**), over what the door's page named: every arm that takes
            a payment out of its matches (:func:`_withdraw`,
            :func:`_cover`) is reached through here and the act asks it
            (plan step ``credit_card:CC-5-4a-5``, rulings **R-CC81** /
            **R-CC127**).  Defaults to ``None`` -- *nothing shown* -- as
            ``apply_status_change`` does, so a caller that says nothing is
            refused if the record would free a line.
        off_the_card: Whether the row is one put on a card from another
            account (``status_seam.is_put_on_a_card``), which the seam reads
            before it assigns the status: what an undo logs.
    """
    if day is None:
        _undo_payment(row, press, off_the_card=off_the_card)
        return
    if settlement is None:
        money_writer.state_bank_day(dict.fromkeys(_payment_ids(row), day))
    # A record that STATES a figure names who wrote it (``Settlement`` refuses
    # one without the other), and only such a record has anything to mirror: a
    # ``purchases`` record has neither.
    elif settlement.source is not None:
        _cover(row, settlement, day, press)
    say_when_closed(row, day)
