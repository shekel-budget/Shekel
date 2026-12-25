"""The door that makes a bank line the TRANSFER the books lack.

step#5047 (ruling#5048, option C): the TRANSFER verb of ruling **R-HP** gets
its first act.  **It MOVES MONEY on two accounts**: a line that is money
moving between two of the owner's own accounts, for which the app holds no
transfer, becomes one transfer at the bank's amount and day, settled, and
matched to the line in the same press.  Without it the owner adds the
transfer by hand on the Transfers page and then matches the line to it.

**It is shaped like** :func:`~._income.record_income_from_line`: the line is
read under its lock, every refusal this act owes fires before the first
write, and only then is the transfer made, settled and recorded through
:func:`~._accept.record_match`, the one function that writes a match.

**What it makes is a one-time DEFINITION and the transfer it places**
(ruling#489, item 7 of the card), through the one producer the Transfers
page's "Does not repeat" calls
(:func:`~app.services.one_time_transfer.place_one_time_transfer`).  Two equal
payments in one paycheck are two transfers, so the definition takes a name
no other of the owner's holds (:func:`~app.services.one_time_transfer
.free_name`): the two accounts the way the money moved, ``Checking to Card``,
numbered where taken, which is the name ``transfer_service`` gives a transfer
nobody named.

**The amount, the day and the direction are the LOCKED line's.**  Money
leaving this account went TO the other one; money arriving came FROM it
(:func:`~._rules.is_inflow`, the package's one statement of the bank's sign).
The transfer is placed in the paycheck holding the bank's day, and due on
that day, save a payment into a loan the owner said pays a month: that one
is due on the month's installment, the date that says which month a loan
payment pays (ruling#5265, :mod:`._loan_month`).  **The paycheck is the
paying account's when the press is on the paying account's line**
(ruling#5260).  A press on the other account's line
can only use that line's day, and matching the paying account's line later
moves the transfer there, unless the owner moved it (:mod:`._paying_day`).

**This side's day is OBSERVED and the other side borrows it** (ruling
**R-BAL142**): the bank showed THIS account's statement, and nobody has read
the other's.  When the other account's line is matched later, that side
takes its own bank day through the ordinary MATCH door, and no second
transfer is made (item 3 of the card).

**The record names the transfer at the revision the act LEFT it**
(:class:`~._creations.CreatedSubject`, task#5267): read after the settle's
flush, so the settle's own write is never taken for an owner's edit.  What
the match NAMES is the payment the settle wrote on this account, as a minted
residual is recorded as its row and named as its payment.

**Every refusal before the first write**, for the reason the income door
gives: the batch's savepoint would take a half-made transfer back, but a
designed refusal must not depend on it, and a refusal the batch does not
catch (an ``IntegrityError``, a ``ConflictError``) would lose the owner's
whole Apply.  So the door asks, in order: the line (this account's, not
already answered, and not cash back the card gave or took back, task#6256);
the other account (the owner's, live, not this one);
the source (``transfer_service.reject_unmodeled_source``: never out of a
card or a loan); the day (not in the future, inside both accounts' books);
the paycheck holding it; then ADD's question: whether the app
suggests a row for the line, or the books hold a row it could be that the
owner has not answered for, a transfer with the other account among them
(:func:`~._held_transfers.reject_unanswered`, ruling#5258, ruling#5461),
asked of the review the pass read once its matches landed; and last, into a
loan, which month it pays (:func:`~._loan_month.loan_due_date`), after ADD's
question because a payment the books already plan is asked about first.
``transfer_service`` asks most of the others again at the write, as the
backstop.

**The pane says each refusal an ordinary press can reach before the press**
(task#5698), in the door's own words: one of the line itself, its day or its
being cash back, which holds whatever account is picked, shuts the TRANSFER tab
(:func:`~._card_offers.transfer_waits`); one of the account picked is
drawn under the picker (:func:`transfer_question`).  A refusal only a stale
page or a crafted body reaches is the door's alone.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read.  It MUTATES and does
NOT commit: the route owns the unit of work.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.enums import SettledDayBasisEnum
from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.cash_ledger import books_hold, required_books_start
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    free_name,
    place_one_time_transfer,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.scenario_resolver import require_baseline_scenario
from app.services.settle_day import SettleDay
from app.services.status_seam import day_is_in_the_future
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_TRANSFER_MADE,
    log_event,
)

from ._accept import MatchContent, record_match
from ._claims import matched_subjects
from ._card_offers import transfer_waits
from ._creations import CreatedSubject, MadeTransfer, TransferCreation
from ._held_transfers import held_for_transfer, reject_unanswered
from ._loan_month import loan_due_date, loan_month_question
from ._offers import BankLine
from ._reads import ReviewSet
from ._resolve import load_lines
from ._rules import is_inflow
from ._scope import ReviewScope, future_line_refusal
from ._subjects import CandidateRow, RowKind
from ._transfer_ends import TRANSFER_SUBJECT, CameBackTransfer
from ._valuation import recorded_leg_payment
from ._verbs import TRANSFER_SHUT_CASH_BACK

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._already_held import AlreadyHeld
    from ._creations import LoanMonthAnswer
    from ._loan_month import LoanMonthQuestion
    from ._submission import ReviewedRow

_logger = logging.getLogger(__name__)


def _other_account(other_account_id: int, scope: ReviewScope) -> Account:
    """Return the account the owner named as the other end, refusing one it cannot be.

    The submitted id is a wire value, so it is proved here before anything
    is written: the owner's (a foreign or missing id answers as
    ``transfer_service`` answers it, one sentence for both, with no existence
    oracle), not the line's own account, and not archived -- an archived
    account takes no new money (``IsActiveMixin``), and the Transfers page
    offers none.

    Args:
        other_account_id: The account the owner named, as submitted.
        scope: The pass, the one statement of whose account the line is on.

    Returns:
        The other account.

    Raises:
        NotFoundError: The id names no account of the owner's.
        ValidationError: It names the line's own account, or an archived one.
    """
    other = db.session.get(Account, other_account_id)
    if other is None or other.user_id != scope.owner_id:
        raise NotFoundError(f"Account {other_account_id} not found.")
    if other.id == scope.account_id:
        raise ValidationError(
            f"That line is already on {other.name}, and a transfer moves "
            "money between two accounts.  Pick the other account the money "
            "moved to or came from.  Nothing was changed."
        )
    if not other.is_active:
        raise ValidationError(
            f"{other.name} is archived, so nothing new is recorded on it.  "
            "Restore it first if this money really moved to or from it.  "
            "Nothing was changed."
        )
    return other


def _other_books_refusal(
    other: Account, posted_on: date, arriving: bool,
) -> "str | None":
    """Return why the OTHER account's books cannot take the line's day, naming it, or ``None``.

    The other side borrows this line's day, so it records money moving on
    *other* that day, and no movement may fall on or before the day an
    account's books start (``cash_ledger.reject_movement_before_books_open``,
    whose predicate this asks: :func:`~app.services.cash_ledger.books_hold`
    over :func:`~app.services.cash_ledger.required_books_start`).  The settle
    refuses that day too, but only after the transfer exists, and in words
    about "this account" to an owner looking at the line's.  This names the
    account, as the envelope door's twin refusal does
    (``_container._reject_before_the_envelopes_books``).

    For a configured loan the books start is its origination (ruling#3954),
    so this is also ruling **R-C**'s refusal of a payment on or before it.
    The transfer is due on the line's day, which this keeps after the
    origination, or on the installment the owner says it pays
    (:mod:`._loan_month`), and every installment falls after it; the due
    date is what says which installment a payment pays
    (``loan_loaders.installment_for``).

    **One sentence for the pane and the door** (task#5698): the pane draws
    it once the account is picked (:func:`transfer_question`), before any
    press, and the door raises it with *Nothing was changed.* appended
    (:func:`_graded`), for the reason :func:`~._scope.no_period_refusal`
    gives for carrying no such clause.

    Args:
        other: The account at the other end, already proved the owner's.
        posted_on: The day the bank posted the line, which the other side
            borrows.
        arriving: Whether the money ARRIVED in the line's account, so came
            from *other* rather than going to it.

    Returns:
        The sentence where the line posted on or before the day *other*'s
        books start, else ``None``.
    """
    start = required_books_start(other.id)
    if books_hold(start.opened_on, posted_on):
        return None
    way = "from" if arriving else "to"
    return (
        f"Your bank posted this line on {posted_on.isoformat()}, and "
        f"{other.name}'s books open on {start.opened_on.isoformat()}, so money "
        f"moved {way} it by then is already inside what they open with.  If "
        f"this money really moved {way} {other.name}, its books have to start "
        f"before {posted_on.isoformat()} first."
    )


def _source_and_destination(
    scope: ReviewScope, other: Account, arriving: bool,
) -> "tuple[Account, Account]":
    """Return the account the money left and the one it arrived in, refusing an unmodeled source.

    Money leaving the line's account went TO the other one; money arriving
    came FROM it.  The ONE set of sources no transfer may leave, a card (a
    cash advance) and a loan (a disbursement), is asked here, for the door
    and for the pane's question alike; ``create_transfer`` asks it again.

    Args:
        scope: The pass, whose statement's account is one end.
        other: The account the owner named, already proved theirs.
        arriving: Whether the money arrived in the statement's account.

    Returns:
        ``(source, destination)``.

    Raises:
        ValidationError: When the source is a card or a loan.
    """
    here = db.session.get(Account, scope.account_id)
    source, destination = (other, here) if arriving else (here, other)
    transfer_service.reject_unmodeled_source(source)
    return source, destination


@dataclass(frozen=True)
class TransferQuestion:
    """What the Transfer pane asks once the owner has picked the other account.

    task#5274 of step#5047.  The two questions the door refuses a press
    over, asked of the same producers so the pane draws what the door will
    ask: the rows the line could already be (ruling#5258, ruling#5461) and,
    into a loan, which month it pays (ruling#5265).

    **It carries what the owner answered too** (task#5524), so the pane is
    drawn from one value whether it is drawn fresh, under a picker just
    changed, or on a card the last press refused (ruling
    **bank_import:R-BI3**).

    Attributes:
        held: The rows the line could already be, or ``None``.
        loan_month: The loan's question, or ``None`` where the money did not
            go into a loan.
        separate_from: The rows the owner said the line is none of, as the
            refused press submitted them; empty on a pane drawn fresh.  The
            box is drawn ticked only where they still answer for every row
            listed (:meth:`~._already_held.AlreadyHeld.is_answered_by`).
        month_chosen: The answer to :attr:`loan_month` drawn chosen
            (:meth:`~._loan_month.LoanMonthQuestion.chosen`), or ``None``:
            the money did not go into a loan, or the month the owner named
            is offered no longer.
    """

    held: "AlreadyHeld | None"
    loan_month: "LoanMonthQuestion | None"
    separate_from: "frozenset[ReviewedRow]"
    month_chosen: "LoanMonthAnswer | None"


def transfer_question(
    scope: ReviewScope, review: ReviewSet, line: BankLine,
    other_account_id: int, answered: TransferCreation | None = None,
) -> TransferQuestion:
    """Return what TRANSFER asks of *line* made a transfer with *other_account_id*.

    Asked of the page's review, not under the door's lock: the door asks
    both again at the press (:func:`_graded`).

    **The door's refusals of the account come first, in the door's order**:
    the account itself, the source, then whether its books reach the line's
    day (task#5698).  The pane offers an account whose books start after the
    line, since nothing about the line says which account the owner meant,
    so picking it is what says why it cannot be that one, before Apply.

    Args:
        scope: The pass.
        review: The pass's review.
        line: The bank line whose pane asks, as the review holds it.
        other_account_id: The account the owner picked, as submitted.
        answered: The press the door refused, whose answers the pane is
            drawn with (:func:`transfers_came_back`), or ``None`` for a pane
            drawn fresh.

    Returns:
        The :class:`TransferQuestion`.

    Raises:
        NotFoundError: The account is not the owner's.
        ValidationError: The door would refuse it: the line's own account,
            an archived one, a card or a loan the money would leave, or one
            whose books start on or after the line's day.  The last carries
            no *Nothing was changed.*: nothing was pressed.
    """
    other = _other_account(other_account_id, scope)
    arriving = is_inflow(line.amount)
    _, destination = _source_and_destination(scope, other, arriving)
    refusal = _other_books_refusal(other, line.posted_on, arriving)
    if refusal is not None:
        raise ValidationError(refusal)
    loan_month = loan_month_question(
        destination, line.posted_on,
        require_baseline_scenario(scope.owner_id).id,
    )
    return TransferQuestion(
        held=held_for_transfer(review, line, other),
        loan_month=loan_month,
        separate_from=(
            frozenset() if answered is None else answered.separate_from
        ),
        month_chosen=None if loan_month is None else loan_month.chosen(
            None if answered is None else answered.loan_month,
        ),
    )


def transfers_came_back(
    scope: ReviewScope, review: ReviewSet,
    refused: "tuple[TransferCreation, ...]",
) -> "dict[int, CameBackTransfer]":
    """Return each TRANSFER the last press refused as its pane is drawn again, by line.

    task#5524 of step#5047, under ruling **bank_import:R-BI3**: the answer to
    a press gives back what was submitted wherever it is still on offer.  The
    pane draws its question only once an account is picked, through htmx, so
    with scripting off a refused press came back with nothing picked and
    nothing asked, and its owner could never answer.  The same held with
    scripting on for a refusal the page could not foresee: a row written
    since, a month paid since.

    **Asked here, by the page, and not by the card builders**, which read no
    database (:mod:`._cards`): a loan's month is read off its record.  The
    question is :func:`transfer_question`'s, the one the picker's own route
    draws.

    Args:
        scope: The pass the page is drawn from.
        review: Its review.
        refused: The TRANSFERs the last press submitted and the door refused
            (:func:`~._came_back.refused_transfers`).

    Returns:
        A :class:`~._transfer_ends.CameBackTransfer` for each line whose card
        still offers TRANSFER (:func:`~._card_offers.transfer_waits`), keyed
        by the line's id.  A line matched since has no card, and one the app
        suggests a row for since is MATCH's: it is drawn as a fresh page draws
        it, and the receipt says why the press did nothing.
    """
    came_back = {}
    for creation in refused:
        subject = review.card_subject(creation.line_id)
        if subject is None or transfer_waits(
            review, subject.line, subject.proposal,
        ) is not None:
            continue
        came_back[creation.line_id] = _came_back(
            scope, review, subject.line, creation,
        )
    return came_back


def _came_back(
    scope: ReviewScope, review: ReviewSet, line: BankLine,
    creation: TransferCreation,
) -> CameBackTransfer:
    """Return one refused TRANSFER as its pane is drawn again.

    **The door's refusal of the account is drawn where the question would
    be** (task#5698): :func:`transfer_question` raises one for an account
    whose books start after the line's day, which the pane offers, and the
    route that draws the pane under the picker answers it as a refusal.  The
    page drawn after a refused press draws the same, from the same producer.

    Args:
        scope: The pass the page is drawn from.
        review: Its review.
        line: The line, as the review holds it.
        creation: The TRANSFER the last press submitted for it.

    Returns:
        The :class:`~._transfer_ends.CameBackTransfer`: no question where the
        pane no longer offers the account named (it was archived since, or
        the press named one it never offered), the refusal where the door
        refuses that account, else the question answered as it was left.
    """
    chosen = review.transfer_ends.named(line, creation.other_account_id)
    if chosen is None:
        return CameBackTransfer(chosen=None, question=None, refusal=None)
    try:
        question = transfer_question(
            scope, review, line, chosen.account_id, creation,
        )
    except ValidationError as refused:
        return CameBackTransfer(
            chosen=chosen, question=None, refusal=str(refused),
        )
    return CameBackTransfer(chosen=chosen, question=question, refusal=None)


@dataclass(frozen=True)
class _Movement:
    """The movement a line is, as the refusals left it to be written.

    Read once, after every refusal has fired, so the writes take exactly what
    was graded: the day the refusals asked of is the day the settle writes,
    the paycheck they resolved is the one the transfer is placed in, and the
    due date they answered is the one it is made with.

    Attributes:
        line: The locked bank line.
        source: The account the money left.
        destination: The account it arrived in.
        day: The line's posting day, OBSERVED: the bank showed it.
        period: The paycheck holding that day.
        due_on: The transfer's due date: the line's posting day, or into a
            loan the installment the owner said it pays.
        scenario_id: The BASELINE scenario, resolved once for the question
            and the write, for the envelope door's reason (``_container``):
            a bank line records money that moved, never a what-if.
    """

    line: BankStatementLine
    source: Account
    destination: Account
    day: SettleDay
    period: DerivedPeriod
    due_on: date
    scenario_id: int


def _made(
    movement: _Movement, scope: ReviewScope,
) -> "tuple[Transfer, CandidateRow]":
    """Make and settle the transfer a line is, returning it and what the match names.

    The writes, every refusal having fired: the one-time definition and its
    transfer, due on the graded due date in the paycheck holding the line's
    day; then the
    settle, this side on the bank's day OBSERVED and the other side
    borrowing it; then the flush, so the transfer's revision and this side's
    payment are read as the act left them.

    Args:
        movement: What to write, as the refusals graded it.
        scope: The pass.

    Returns:
        ``(transfer, payment)``: the settled
        :class:`~app.models.transfer.Transfer` and its side on this account
        as the payment candidate a match names.

    Raises:
        RuntimeError: When the settle left this side no payment on this
            account, a broken invariant rather than an owner's state.
    """
    line = movement.line
    transfer = place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=scope.owner_id,
            from_account_id=movement.source.id,
            to_account_id=movement.destination.id,
            name=free_name(
                scope.owner_id,
                f"{movement.source.name} to {movement.destination.name}",
            ),
            # The bank's figure, unsigned: a transfer states what moved, and
            # its two sides carry the direction.
            amount=abs(line.amount),
            # No category: the bank line says money moved between two
            # accounts and nothing about what for, and inventing one is the
            # misfiling ruling R-FN refused for a deposit.
            category_id=None,
        ),
        movement.period,
        scenario_id=movement.scenario_id,
        due_date=movement.due_on,
    )
    transfer_service.settle_transfer(
        transfer.id, scope.owner_id,
        side_days=(transfer_service.SideDay(scope.account_id, movement.day),),
    )
    # **The settle's writes are FLUSHED before either read**: the revisions a
    # creation records, the transfer's and its definition's, are the ones the
    # act LEFT (``CreatedSubject``), and the payment the match names needs its
    # id.
    db.session.flush()
    payment = recorded_leg_payment(
        transfer.id, scope.calendar, scope.account_id,
    )
    if payment is None:
        raise RuntimeError(
            f"Transfer {transfer.id} was made and settled for bank line "
            f"{line.id} and holds no payment on account {scope.account_id}: "
            "the settle writes one on each side, dated, and the transfer is "
            "in a paycheck this pass's calendar carries."
        )
    return transfer, payment


def _graded(
    creation: TransferCreation, scope: ReviewScope, review: ReviewSet,
) -> _Movement:
    """Ask every refusal this act owes, and return what to write.

    In the module docstring's order, and none after a write: the line under
    its lock, whether it is the card's cash back (task#6256), the other
    account, the source, the day against today and
    against both accounts' books, the paycheck, the rows the line could
    already be, then the month a payment into a loan pays.

    Args:
        creation: What the owner submitted.
        scope: The pass.
        review: The review as it stands once the pass's matches have landed.

    Returns:
        What :func:`_made` writes.

    Raises:
        NotFoundError: The line or the other account is not the owner's.
        ValidationError: On any designed refusal.
    """
    line = load_lines(
        scope.account_id, frozenset({creation.line_id}),
        matched_subjects(scope.account_id), for_write=True,
    )[0]
    if scope.filed.redeems_cash_back(line.merchant_id):
        raise ValidationError(f"{TRANSFER_SHUT_CASH_BACK}  Nothing was changed.")
    other = _other_account(creation.other_account_id, scope)
    arriving = is_inflow(line.amount)
    source, destination = _source_and_destination(scope, other, arriving)
    # **A bank line's own sentence, not the status seam's** (task#5698):
    # the shut TRANSFER tab says this one (``_transfer_ends._day_refusal``),
    # and the settle below still asks the seam's own refusal as the backstop.
    if day_is_in_the_future(line.posted_on):
        raise ValidationError(
            f"{future_line_refusal(line.posted_on)}  Nothing was changed."
        )
    scope.reject_line_before_books_open(line.posted_on, TRANSFER_SUBJECT)
    refusal = _other_books_refusal(other, line.posted_on, arriving)
    if refusal is not None:
        raise ValidationError(f"{refusal}  Nothing was changed.")
    # A line past the last SAVED paycheck reaches a door, so this can refuse.
    period = scope.period_holding(line.posted_on, TRANSFER_SUBJECT)
    reject_unanswered(review, creation, line, other)
    scenario_id = require_baseline_scenario(scope.owner_id).id
    due_on = loan_due_date(
        loan_month_question(destination, line.posted_on, scenario_id),
        destination, line.posted_on, creation.loan_month,
    )
    return _Movement(
        line=line, source=source, destination=destination,
        # The day every refusal above was asked of, OBSERVED: the bank
        # showed it.  It leaves the day the line was made unsaid: that is weighed
        # against the date a payment was planned for, to say which balance it came
        # after, and this transfer's date is the line's own (step#6768).
        day=SettleDay(day=line.posted_on, basis=SettledDayBasisEnum.OBSERVED),
        period=period, due_on=due_on, scenario_id=scenario_id,
    )


def make_transfer_from_line(
    creation: TransferCreation, scope: ReviewScope, review: ReviewSet,
) -> MadeTransfer:
    """Make one bank line the transfer the books lack, and match the line to it.

    The whole act, refusals first (the module docstring gives their order and
    why none may follow a write), then the transfer made and settled
    (:func:`_made`), then the match recorded through
    :func:`~._accept.record_match`.  The member it names already carries the
    bank's day, observed, so the match moves nothing more; what it records is
    the correspondence and the transfer this act made.

    Does NOT commit -- the caller owns the session boundary.

    Args:
        creation: What the owner submitted: the line, the other account and
            the rows the owner said it is not
            (:class:`~._creations.TransferCreation`).
        scope: The pass, the one statement of whose account the line is on.
        review: The review as it stands once the pass's matches have landed
            (:func:`~._batch.apply_reviewed` reads it once for the pass), so
            a row a match in the same press claimed is not asked about.

    Returns:
        The :class:`~._creations.MadeTransfer`.

    Raises:
        NotFoundError: The line or the other account is not the owner's.
        ValidationError: On any of this door's refusals, all fired before
            anything is written: a 400, each reachable from a stale page or
            an ordinary choice.
    """
    movement = _graded(creation, scope, review)
    transfer, payment = _made(movement, scope)
    accepted = record_match(
        scope,
        MatchContent(
            lines=[movement.line], rows=[payment],
            # **Created, and recorded as the TRANSFER** (task#5267): what
            # an undo takes back is the transfer and its definition, never
            # only this side's payment.  So both revisions are recorded
            # (task#5699): the owner edits the definition on the Transfers
            # page, an edit the settled transfer never takes.
            created=(
                CreatedSubject(
                    kind=RowKind.LEG, row_id=transfer.id,
                    version_id=transfer.version_id,
                    definition_version_id=transfer.template.version_id,
                ),
            ),
        ),
        # A standing rule never reaches this door (``ReviewedBatch`` refuses
        # a rule pass carrying a transfer): a person pressed it.
        filed_at_import=False,
    )
    made = MadeTransfer(
        transfer_id=transfer.id,
        match_id=accepted.match_id,
        name=transfer.name,
        amount=payment.cash_amount,
        posts_on=movement.line.posted_on,
        pay_period_id=movement.period.period_id,
    )
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_TRANSFER_MADE, BUSINESS,
        "A bank statement line was made the transfer it is.",
        user_id=scope.owner_id,
        account_id=scope.account_id,
        from_account_id=movement.source.id,
        to_account_id=movement.destination.id,
        line_id=movement.line.id,
        transfer_id=made.transfer_id,
        transfer_template_id=transfer.transfer_template_id,
        match_id=made.match_id,
        amount=str(made.amount),
        posts_on=made.posts_on.isoformat(),
        due_on=transfer.due_date.isoformat(),
        pay_period_id=made.pay_period_id,
    )
    return made
