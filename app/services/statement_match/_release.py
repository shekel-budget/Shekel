"""The UNDO: what releasing a match takes back, and the ONE derivation of it.

Plan step ``bank_import:X-f6f``, developer ruling **R-GG** (2026-08-24).  Split
out of :mod:`._accept` because the two are opposite acts on one relation and
because that module stood at 996 of this project's 1,000-line bound -- but the
seam is a subject rather than a line count, and it is the same seam
:mod:`._variance` was cut on: everything here reads what an act CREATED, and
nothing in :mod:`._accept` does.

**Deleting the record writes nothing on the rows it named, and each reads as it
was entered again** (step#7252).  A match says what the bank showed of a row over
what the owner gave it, and stores nothing in its place, so what they gave is there
when the match goes.  The bank lines become unexplained again and the rows
matchable again, which is the repair door finding **N-302** says a refusal owes.
A row the match itself marked Paid had no day or amount of its own to go back to,
so it stays Paid with the bank's.

**A row the act CREATED goes.**  It exists only because the act recorded it, so
it states nothing once the act is withdrawn.  Keeping it is not conservative, it
double-counts.  Measured through these doors: one `-$57.96` bank line recorded,
released and recorded again moved the balance **`-$115.92`** and left two
purchases and two budget lines for one swipe (findings **N-333**, **N-340**).

**A SUBJECT and a CONTAINER are removed on different terms, and the difference
is MEMBERSHIP** (ruling **R-GG**).

* A creation the act also NAMES is what the act is ABOUT -- a group's
  residual, a purchase recorded from a bank line.  It is removed, and a row
  the owner has EDITED since REFUSES the undo instead: deleting that would
  throw away their record in order to tidy a relation.
* A creation the act does NOT name is a CONTAINER -- the budget line the
  create-a-purchase arm may mint to hold its purchase.  It is removed only
  when nothing is left in it and nothing has touched it since, and otherwise
  it simply stays.  **It never refuses**, because the container is not what
  the act is about and leaving one standing costs nothing: it budgets `0.00`,
  holds nothing, and books nothing (an envelope closed from no purchase holds
  no payment), so it is an ordinary row the owner deletes in one click if they
  want it gone.

**What an undo takes back is read off what the act MADE, so its arms are by what
was made and not by what a record is for** (step#6233).  What is left of the
difference between a purchase and a bill is the difference between the acts that
remove them:

* a PURCHASE goes alone, through the purchase door, and its envelope may be
  closed to it (:func:`_purchase_removal`);
* a PLAN ROW goes with what was recorded for it, through the row's delete, so it
  is priced by its payment (:func:`_plan_removal`);
* a TRANSFER goes with its definition, unless another act still names its other
  side (:mod:`._made_transfers`).

**A TRANSFER the Transfer button made goes with the LAST bank line matched
to it** (ruling#5259, step#5047).  The act's record names the transfer, and
the undo removes it with its one-time definition only where no other act
names the transfer's other side.  Where one does, this act's line comes
free, the transfer stays, and that act takes over the record, so undoing it
later removes the transfer; the record then says it was handed
(``StatementMatchCreation.inherited``, task#5650), so that act's screens say
the transfer was a Transfer press's and never that it created it.  **A
transfer the owner has made theirs stays, and the undo refuses nothing**
(ruling#5423): the line comes free and the record goes with the act.
Refusing there, as for an edited purchase, would leave no way out, since the
Transfers page's delete refuses a transfer whose line is matched (measured
2026-12-21).  :mod:`._made_transfers` answers both questions.

**FOUR things refuse an undo, and all FOUR are asked before anything is
written -- including the refusals of the doors this one calls.**  A match whose
end would change an item matched to another line
(:func:`_another_line_rests_on`, step#7252); a created
SUBJECT the owner has edited since; one the door that removes it would
refuse anyway; and one the amount model can no longer price, which refuses
because a door that cannot say what removing a row would take out of the
books may not remove it.  A CONTAINER refuses nothing.  ``entry_service`` admits removing a
purchase from a settled row only where the removal cannot change what that
row's own close booked, and a container this act created can be put beyond
that afterwards.  Measured on this step's own first build: the panel offered
*"Undo removes 1 row"* over an archived container and the release then raised
with the act already deleted from the session.  :func:`_purchase_removal` asks
that door's question (``entry_service.closed_purchases_refusal``) rather than
discovering the answer halfway through, which is what keeps this module's
promise a property rather than a hope.

**The measured consequence of that asymmetry, stated rather than discovered.**
One press can file several lines into one envelope (11 of the 47 on the
developer's own dev database hold 2-4 purchases), and each later line RE-CLOSES
that envelope on its own posting day -- which moves the container's revision
past what the creating act recorded.  So an envelope a multi-line press built
survives every undo, empty, and the owner removes it themselves.  The
alternative was to guess which writes count as "untouched", which is exactly
the guess ``created_version_id`` exists to avoid.

**The undo reaches only what was recorded AFTER the creations relation
existed.**  An act carries a creation record because the door that made the row
wrote one, so the 230 acts already on the developer's database carry none and
this door removes nothing for them.  A backfill was considered and is measured
unsafe: the tightest available signature claims **62 purchases the app already
had** alongside the 103 the pass created, because an accepted match wrote the
same facts onto a row it merely re-dated (until step#7252).  Those rows are reached instead
through ``entry_service``, whose removal rule the same step corrected at the
root -- measured, 103 admitted and 0 refused.

**What the screen shows and what the door does are ONE derivation**
(:func:`planned_removals`), which is the shape :func:`~._preview
.preview_hand_build` already has one door over: the register's accepted
list prints what an Undo would remove, the confirm dialog carries the same
figure, and the door then removes exactly that.  Two derivations would let the
screen promise one thing and the button do another.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import.  It MUTATES and does NOT commit -- the
route owns the unit of work.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.statement_match import (
    StatementMatch,
    StatementMatchCreation,
    StatementMatchMember,
)
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from app.services.money_moved import Share, payment_of, purchases_of, share_of
from app.services.money_writer import release
from app.services.one_time_transfer import remove_one_time_transfer
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_MATCH_RELEASED,
    log_event,
)

from ._acts import acts_of, named_rows, shares_named
from ._made_transfers import transfer_plan
from ._naming import unname_the_disposed_definition
from ._removals import (
    InheritedTransfers,
    PlannedRemoval,
    PlannedRemovals,
    ReleasedMatch,
)
from ._subjects import RowKind

_logger = logging.getLogger(__name__)


def _container_survives(
    container: Transaction,
    creation: StatementMatchCreation,
    going: "set[int]",
) -> bool:
    """Return whether a created CONTAINER is left standing by this undo.

    Two reasons it stays, and neither refuses (ruling **R-GG**):

    * something is still in it -- a purchase this undo is not removing,
      whether the owner added it by hand or another line of the same press
      recorded it;
    * its own revision has moved since the act left it, which means somebody
      renamed it, budgeted it, re-categorised it or re-closed it.  A later
      line of the SAME press re-closing it counts here, deliberately: the
      alternative is a list of which writes are the pass's own, and a guessed
      list is what a revision counter exists to replace.

    Args:
        container: The budget line the act created.
        creation: Its creation record, carrying the revision the act left.
        going: The ids of the purchases this undo is about to remove.

    Returns:
        Whether the container stays.
    """
    if container.version_id != creation.created_version_id:
        return True
    # **Read off the row's loaded list, which every purchase write keeps
    # current**: ``entry_service.create_entry`` expires it and the one removal act
    # takes a purchase out of it (``money_writer.remove``).  A
    # SELECT for each container was the first spelling, and it cost the bulk fold
    # a query an act: measured, 8 acts took 18 statements where 2 took 12.  The
    # PURCHASES alone (ruling R-BAL68): what a container still HOLDS is what
    # people recorded against it, and its own close is no reason to keep it.
    return any(
        purchase.side.id not in going for purchase in purchases_of(container)
    )


def _edited_since(label: str) -> str:
    """Return the refusal for a record or a row the owner has changed since the act.

    Args:
        label: What the screen calls it.

    Returns:
        The sentence, with the way out.
    """
    return (
        f'Undoing this match would remove "{label}", which it created -- '
        f"but you have edited that row since, so it is your record now.  "
        f"Delete it yourself if you want it gone, then undo the match.  "
        f"Nothing was changed."
    )


def _purchase_removal(
    creation: StatementMatchCreation, purchase: Share,
) -> "tuple[PlannedRemoval, str | None]":
    """Return the removal of a purchase the act made, and why it may be refused.

    Two questions, both asked BEFORE anything is written:

    * has the owner EDITED it since this act left it?  Then it is their record.
    * would the purchase door refuse to remove it?  It does where its envelope
      has been closed at a fixed figure, which would not move with its purchases
      (``entry_service.closed_purchases_refusal``).  Measured on this step's first
      build: the panel offered *"Undo removes 1 row"* over such an envelope, and
      the release raised with the act already deleted from the session.  Ruling
      **R-BAL78** has since made a figure typed over purchases unrepresentable;
      the question is still asked, because the answer is that door's and not this
      module's to assume.

    A purchase the act made is always one it names: the act that makes one names
    that record alone, and an act that loses its last record is withdrawn.  So
    this arm asks nothing about a container.

    Args:
        creation: The record of its making, with the version this act left.
        purchase: The purchase, as it stands now.

    Returns:
        ``(row, refusal)``: what would be removed, and the sentence saying why it
        cannot be, or ``None``.
    """
    label = f"{purchase.plan.name}: {purchase.name}"
    row = PlannedRemoval(
        kind=RowKind.PURCHASE,
        row_id=purchase.side.id,
        label=label,
        cash_amount=purchase.amount,
        is_container=False,
        subject=None,
    )
    if purchase.version != creation.created_version_id:
        return row, _edited_since(label)
    blocked = entry_service.closed_purchases_refusal(purchase.plan)
    if blocked is None:
        return row, None
    return row, (
        f'Undoing this match would remove "{label}", which it created, '
        f"and that is refused.  {blocked}"
    )


def _plan_removal(plan: Transaction, *, is_container: bool) -> PlannedRemoval:
    """Return the removal of a plan row the act made, a SUBJECT or an emptied CONTAINER.

    **Priced by its PAYMENT**, because the row goes with it: that is what the
    account stops recording.  Which account is not asked (step#6233): a match names
    money on its own account alone, and a payment moved to another leaves the match
    and moves its row's version, so the undo keeps that row
    (:func:`_container_survives`) and never prices it.  Its purchases
    are not in the figure, being records of their own: an emptied container's are
    going beside it, each at its own amount, and counting them here would take
    them out twice.  So a container is worth ``0.00``, and so is a residual the
    owner has since put back to Projected, which :func:`planned_removals` refuses
    as edited.

    The price stays the plan's here while a bill can hold one payment only
    (step#6239 ends that): undo removes the row and not one record of it.

    Args:
        plan: The row.
        is_container: Whether the act names it (a subject) or not.

    Returns:
        Its :class:`~._removals.PlannedRemoval`.
    """
    payment = payment_of(plan)
    return PlannedRemoval(
        kind=RowKind.TRANSACTION,
        row_id=plan.id,
        label=plan.name,
        cash_amount=payment.amount if payment is not None else Decimal("0.00"),
        is_container=is_container,
        subject=plan,
    )


def _row_removal(
    creation: StatementMatchCreation, plan: Transaction,
) -> "tuple[PlannedRemoval, str | None]":
    """Return the removal of a plan row the act made and names, and why it may be refused.

    One question, where :func:`_purchase_removal` asks two: has the owner EDITED
    the row since this act left it?  The delete that removes it has no refusal of
    its own left to meet (:func:`_remove`).

    Args:
        creation: The record of its making, with the version this act left.
        plan: The row, as it stands now.

    Returns:
        ``(row, refusal)``, as :func:`_purchase_removal` returns them.
    """
    row = _plan_removal(plan, is_container=False)
    if plan.version_id != creation.created_version_id:
        return row, _edited_since(row.label)
    return row, None


def _emptied_containers(
    containers: "list[tuple[Transaction, StatementMatchCreation]]",
    subjects: "list[PlannedRemoval]",
) -> "list[PlannedRemoval]":
    """Return the removals of the created CONTAINERS this undo leaves empty.

    **Decided against the purchases that are actually going**, so a screen
    and a door that disagree about which purchases go cannot disagree about
    which envelopes follow them.  Each container stays where
    :func:`_container_survives` says, and the rest go (:func:`_plan_removal`).

    Args:
        containers: Each created container with its record.
        subjects: The subjects this undo removes.

    Returns:
        The containers' removals, in the order given.
    """
    going = {
        row.row_id for row in subjects if row.kind is RowKind.PURCHASE
    }
    return [
        _plan_removal(container, is_container=True)
        for container, creation in containers
        if not _container_survives(container, creation, going)
    ]


def _another_line_rests_on(match: StatementMatch, named: list[Share]) -> str | None:
    """Return the refusal of an undo that would change an item on another bank line.

    **A transfer sharing a line on one account can be read off its line on the other**
    (:mod:`app.models._line_word`).  Sent as $500.00 and alone on savings' line of $505.00,
    it leaves a bill $40.00 of the -$545.00 that checking's bank took for the two.  Undo the
    match on savings and it is $500.00 again, which would make the bill $45.00 with nothing
    said.

    Only where the two amounts differ, and only while the other line gives what is left to
    another item: a transfer that takes it itself is still read at the bank's amount.

    No other act ends one side's match alone.  A paid transfer keeps its accounts, and taking
    it back or deleting it is refused while it shares a line (ruling#563).

    Args:
        match: The act.
        named: The records it names.

    Returns:
        The sentence, naming the match to undo first, or ``None``.
    """
    if len(named) != 1 or isinstance(named[0].plan, Transaction):
        return None
    transfer = named[0].plan.transfer
    if transfer.settled_figure == transfer.settled_figure_pair.figure:
        return None
    sides = [side.id for side in (*transfer.expense_movements, *transfer.income_movements)]
    account = (
        db.session.query(Account.name)
        .join(StatementMatch, StatementMatch.account_id == Account.id)
        .join(StatementMatchMember, StatementMatchMember.match_id == StatementMatch.id)
        .filter(
            StatementMatchMember.transaction_entry_id.in_(sides),
            StatementMatch.id != match.id,
            StatementMatch.rest_entry_id.notin_(sides),
        )
        .scalar()
    )
    if account is None:
        return None
    return (
        f"{transfer.name} shares a line on {account}'s bank statement with another item, and "
        f"that line adds up only at the ${transfer.settled_figure:,.2f} this match says it "
        f"moved.  Undo the match on {account}'s statement first.  Nothing was changed."
    )


def _refused(why: str) -> PlannedRemovals:
    """Return the plan of an undo that is refused: it removes nothing, and says *why*."""
    return PlannedRemovals(
        rows=(), refusal=why, cash_amount=Decimal("0.00"), kept_containers=0,
    )


def planned_removals(match: StatementMatch, named: list[Share]) -> PlannedRemovals:
    """Return what releasing *match* would take back, WITHOUT taking it.

    The one derivation the screen renders and the door acts on.  It reads and
    never writes, so the register's accepted list can call it per act while
    that page is rendered.

    Args:
        match: The act, with its members and creations loaded.
        named: The records it names (:func:`~._acts.shares_named`), which a reader
            of many acts reads for all of them at once.

    Returns:
        Its :class:`PlannedRemovals`.  ``rows`` is empty for an act that
        created nothing, which is every match between rows that already
        existed.
    """
    rested_on = _another_line_rests_on(match, named)
    if rested_on is not None:
        return _refused(rested_on)
    if not match.creations:
        return PlannedRemovals(
            rows=(), refusal=None, cash_amount=Decimal("0.00"),
            kept_containers=0,
        )
    named_items, _ = named_rows(named)
    # A transfer the Transfer button made is its own arm
    # (:mod:`._made_transfers`), which never refuses: removed, it is a
    # subject like any other.
    transfers = transfer_plan(match, named)
    subjects: "list[PlannedRemoval]" = list(transfers.removals)
    containers: "list[tuple[Transaction, StatementMatchCreation]]" = []
    refusal: "str | None" = None
    for creation in sorted(match.creations, key=lambda row: row.id):
        # **Reached through the creation's OWN relationships, which join on its
        # scope as well as its id** (finding **bank_import:N-358**), so none can
        # answer with another owner's row.  ``None`` is a subject already gone,
        # its record cascading with it: nothing to remove, nothing to refuse.
        if creation.entry is not None:
            row, blocked = _purchase_removal(creation, share_of(creation.entry))
        elif creation.transaction is None:
            continue
        elif creation.transaction_id not in named_items:
            containers.append((creation.transaction, creation))
            continue
        else:
            row, blocked = _row_removal(creation, creation.transaction)
        subjects.append(row)
        refusal = refusal if refusal is not None else blocked

    # **A REFUSED act removes NOTHING, so it reports nothing to remove**
    # (adversarial security review 2026-08-24).  Carrying the rows alongside
    # the refusal made this value describe a removal that cannot happen, and
    # every reader but the one that knew to branch on ``refusal`` read it as a
    # promise: the import page printed *"DESTROYS 2 row(s) ... worth -$57.96"*
    # over a press that destroys nothing and cannot succeed.  Returning early
    # makes the two fields exclusive by construction rather than by each
    # reader remembering.
    if refusal is not None:
        return _refused(refusal)

    kept = _emptied_containers(containers, subjects)
    rows = (*subjects, *kept)
    return PlannedRemovals(
        rows=rows,
        refusal=refusal,
        cash_amount=sum(
            (row.cash_amount for row in rows), Decimal("0.00"),
        ),
        kept_containers=len(containers) - len(kept),
        handed_on=transfers.handed_on,
        kept_transfers=transfers.kept,
        kept_inherited=transfers.kept_inherited,
    )


def _remove(row: PlannedRemoval, owner_id: int) -> None:
    """Remove one row an act created, through the door that owns its table.

    A PURCHASE goes through ``entry_service.delete_entry``, which is the one
    door for removing one: it takes the purchase off the books through the one
    removal act (``money_writer.remove``).  **Its settled-parent
    refusal is what plan step X-f6f corrected at the root** rather than
    bypassed here: removing a
    purchase that carries a posting day cannot change what a
    ``purchases``-basis close booked, measured at that step on the stored
    ledger, `0.00` -> `0.00` on the envelope's own leg with only the
    purchase's own `$57.96` leg reversed.  A matcher that deleted around that
    refusal would have been a second purchase-delete door restating a money
    rule.

    A TRANSACTION -- a group's residual, or an emptied container -- goes
    through ``transaction_service.delete_transaction``, for exactly the reason
    the purchase arm goes through ``entry_service``.  **It SPELLED that verb's
    sequence itself until plan step ``bank_import:X-gb``**, saying it "takes
    the transaction delete sequence WHOLE" beside the delete route that spelled
    the same four steps -- and each step's ORDER is a money rule, so two copies
    was two places for that order to drift.  Neither created kind RECURS (a
    residual names no template; a created envelope is a rule-less definition's
    placed row since leaf 7b-3 of ``balance:X-bi-7b``), so the verb's hard
    delete runs, disposing of the definition with its LAST row (step 5).

    **Its match WITHDRAWAL finds nothing of THIS act's on this path, which is
    why calling the shared verb is safe here.**  A row is named through its
    one payment (``uq_transaction_entries_one_settlement_record``), a movement
    belongs to at most one act (``uq_statement_match_members_entry``), and
    :func:`release_match` has already deleted and flushed the only act that
    could name this row's payment.  **Nor can it take ANOTHER act**, though
    the verb takes every movement of the row it removes off the books and a
    purchase under a created row could be named by a second act -- measured
    through the doors for ledger row **CC-359** (plan step
    ``credit_card:CC-5-4a-3``, 2026-09-22), and NOT by the row's revision
    counter, which a purchase added underneath does not move (``2 -> 2`` on a
    minted envelope, ``3 -> 3`` on a reverted residual):

    * a created CONTAINER holding a purchase this undo is not removing is
      never removed at all (:func:`_container_survives`' content arm), so the
      verb never reaches it -- the undo takes back its own purchase and the
      other act stands;
    * a created SUBJECT row -- a group's residual -- cannot take a purchase
      while it stands as created: its definition tracks none, and settled
      over its covering movement it is refused
      (``entry_service.closed_purchases_refusal``).  A purchase
      reaches it only after a revert, and the revert moves its revision, so
      the undo refuses it as edited since.  That refusal is what holds this
      case now: nothing stops a second act naming that purchase since plan
      step ``credit_card:CC-5-4a-5``'s leaf 5c-2b (finding **CC-385**, ruling
      **R-CC143**) deleted the arm of the accept door's double-count refusal
      that held it while this act named the row, and leaf 5c-2c-1 deleted the
      rest of that refusal (finding **CC-386**, ruling **R-CC144**);
    * a created INCOME row takes no purchase at all (``create_entry``'s
      expense-only guard).

    ``TestReleasingAnActDoesNotWithdrawTwice`` grades the container case, and
    its first version released an act that had CREATED nothing and so never
    reached this function at all.

    **The PURCHASE arm took another act only through the CC payback, which
    step#1034 deleted** (plan step ``credit_card:CC-5-4a-5``, leaf 5c-2b).
    Deleting an envelope's last CARD purchase deleted its payback in the same
    removal act, whose payment a second act could name; a purchase the
    create arm records was never such a card purchase.  Deleting a
    purchase now takes that purchase alone off the books
    (``entry_service._doors.delete_entry``).  Neither arm passes a press, so each
    removal is a press of one call naming nothing, which refuses any line it
    would free (``money_writer.remove``, ruling
    **R-CC127**): a fence the arguments above keep from firing.

    **It removes the row it was HANDED, and does not look one up** (finding
    **N-371**, plan step ``bank_import:X-gf-3a``).  The transaction arm did
    ``db.session.get(Transaction, row.row_id)``, so the ownership of a row this
    function DESTROYS rested on where its id had come from -- and
    ``transaction_service.delete_transaction`` re-checked ``user_id`` nowhere,
    its own signature saying *the user the caller proved owns it*.  **That door
    reconciles its ``owner_id`` against the row since plan step
    ``pay_calendar:C13-b``** (finding **N-373**), so the argument below is no
    longer the only thing holding this path -- but it is still the reason this
    function passes an INSTANCE, because a door that refuses is not a door that
    should be reached.  The id is
    gone from that path now: :attr:`PlannedRemoval.subject` is the instance
    :func:`planned_removals` already walked to off a
    :class:`~app.models.statement_match.StatementMatch` filtered on ``user_id``
    and ``account_id``, so no id re-enters a query between the ownership check
    and the delete.

    **A TRANSFER the Transfer button made goes through**
    :func:`~app.services.one_time_transfer.remove_one_time_transfer`, the
    inverse of the producer that made it: the transfer through
    ``transfer_service.delete_transfer``, then its definition when the
    transfer was its last (ruling#5259).  The delete's removal act refuses
    to free a line no page named, and it frees none here: this act is
    deleted and flushed first, and no act names the other side, or the
    record would have passed to it (:class:`HandOn`).

    Args:
        row: The planned removal, carrying the row itself.
        owner_id: The user the route proved owns the account.

    Raises:
        NotFoundError: From either verb's ownership reconcile -- the purchase
            door's, and the transaction door's since plan step
            ``pay_calendar:C13-b`` (finding **N-373**).  Unreachable: *owner_id*
            is the user the route proved owns the ACCOUNT, and
            :attr:`PlannedRemoval.subject` was walked to off a
            ``StatementMatch`` filtered on that same ``user_id``.  Declared
            rather than omitted because ``run_statement_door`` catches only
            ``ValidationError`` and ``SQLAlchemyError``, so were the invariant
            ever to break this door would 500 rather than refuse.
        ValidationError: From the purchase door, which this step's own rule
            has already been asked (:func:`planned_removals` reads the same
            state) -- reachable only if the row moved between the two.  The
            transaction verb's own refusal cannot fire: a merchant rule
            naming the last row's definition is answered BEFORE the verb by
            :func:`~._naming.unname_the_disposed_definition` (leaf 7b-3; a
            first build called this arm unreachable and the undo met it on the
            register's own "DESTROYS 2 rows" promise, found by both reviews).
    """
    if row.kind is RowKind.PURCHASE:
        entry_service.delete_entry(row.row_id, owner_id)
        return
    if row.kind is RowKind.LEG:
        remove_one_time_transfer(row.subject, owner_id)
        return
    unname_the_disposed_definition(row.subject)
    transaction_service.delete_transaction(row.subject, owner_id)


def release_match(
    match_id: int, owner_id: int, account_id: int,
) -> ReleasedMatch:
    """Undo one match: restore the question, and remove what the act CREATED.

    The whole argument -- what a named row reads afterwards, why a created row
    goes, and why a container is decided on different terms -- is the module docstring.

    Does NOT commit -- the route owns the session boundary.

    Args:
        match_id: The act to release.
        owner_id: The user the route proved owns the account.
        account_id: The account it must belong to.

    Returns:
        Its :class:`ReleasedMatch`.

    Raises:
        ValidationError: When *match_id* names no act on this owner's account
            -- the set-operation form of the project's "404 for both not-found
            and not-yours" rule, raised rather than ignored because this door
            names ONE act on purpose -- or on any of
            :func:`planned_removals`' refusals, which **fire before anything is
            written.**
    """
    match = (
        db.session.query(StatementMatch)
        .filter(
            StatementMatch.id == match_id,
            StatementMatch.account_id == account_id,
            StatementMatch.user_id == owner_id,
        )
        .one_or_none()
    )
    if match is None:
        raise ValidationError(
            "That match is no longer there.  Reload the page; nothing was "
            "changed."
        )
    # BEFORE anything is deleted, so a refusal leaves the act standing -- the
    # discipline :mod:`._accept` states for its own door, kept here without
    # depending on the caller's rollback.
    named = shares_named((match,))[match.id]
    planned = planned_removals(match, named)
    if planned.refusal is not None:
        raise ValidationError(planned.refusal)

    released = len(match.members)
    # Every record it names leaves at once, so the act goes, and before the
    # removals: :func:`_remove` reaches the delete verbs, whose own freeing
    # then finds nothing left to free.
    release(
        [share.side.id for share in named],
        hand_on={hand.record.id: hand.to.id for hand in planned.handed_on},
    )
    for row in planned.rows:
        _remove(row, owner_id)
    db.session.flush()

    log_event(
        _logger, logging.INFO, EVT_STATEMENT_MATCH_RELEASED, BUSINESS,
        "A statement match was released; its lines are unexplained again.",
        user_id=owner_id, account_id=account_id, match_id=match_id,
        released_count=released,
        removed_count=len(planned.rows),
        removed_cash=str(planned.cash_amount),
        kept_containers=planned.kept_containers,
        kept_transfers=planned.kept_transfers,
        handed_on=[hand.to.id for hand in planned.handed_on],
    )
    inherited = planned.inherited
    return ReleasedMatch(
        released_count=released,
        removed_rows=len(planned.rows),
        removed_cash=planned.cash_amount,
        kept_containers=planned.kept_containers,
        kept_transfers=planned.kept_transfers,
        inherited=InheritedTransfers(
            removed=len(inherited.rows),
            removed_cash=inherited.cash_amount,
            kept=planned.kept_inherited,
        ),
    )


def removals_by_match(
    owner_id: int, account_id: int, match_ids: "set[int]",
) -> "dict[int, PlannedRemovals]":
    """Return what releasing each of *match_ids* would remove, or refuse.

    **The bulk form of :func:`planned_removals`, for the door that releases
    MANY acts at once**: deleting an import releases every match naming one of
    its lines (``statement_import.delete_import``), so the page offering that
    delete has to say what it would destroy -- and whether it would be refused
    at all -- before the button is pressed.  Folding the same per-act
    derivation is what keeps the confirmation and the act in step; a second,
    cheaper estimate on the page would be a confirmation that lies, which is
    the property ``matches_by_import`` already exists to protect one question
    over.

    **A REFUSING act is in the result, and leaving it out was a defect.**  A
    release that refuses takes the whole import delete down with it
    (``_release_matches``), so an act that refuses is the single most important
    thing that page can say -- and a first version dropped it and went on
    printing *"DESTROYS 2 row(s) ... worth -$57.96"* over a press that
    destroys nothing and cannot succeed.  Reproduced by adversarial security
    review 2026-08-24 in one ordinary edit.  An act that would neither remove
    nor refuse is absent, which every caller reads as "nothing to say".

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account whose acts to read.
        match_ids: The acts to consider -- the caller's own bound on the work,
            for the reason :func:`~._acts.acts_of` states.

    Returns:
        ``{match_id: PlannedRemovals}`` for the acts that would remove a row or
        refuse.
    """
    matches = acts_of(owner_id, account_id, match_ids)
    # **No warm, and nothing to hold** (finding **bank_import:N-358**, plan
    # step ``bank_import:X-gf-2``).  Every subject arrives on its creation
    # through :data:`~._acts._WHOLE_ACT`, so it is reachable for as long as ``matches``
    # is -- where the previous shape warmed the identity map and then had to
    # keep the returned list alive against its WEAK references, a rule two
    # callers had to know and one of them did not.
    named = shares_named(matches)
    planned = {match.id: planned_removals(match, named[match.id]) for match in matches}
    return {
        match_id: removals for match_id, removals in planned.items()
        if removals.says_anything
    }
