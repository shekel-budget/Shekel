"""
Shekel Budget App -- Transfer Service: what a MOVE means for a PLACED transfer

A one-time transfer is a rule-less definition plus the one transfer it PLACED
(:attr:`~app.models.transfer.Transfer.is_placed`, plan step ``balance:X-ci-1``).
The transaction side states what a move and a date mean for such a row in
:mod:`app.services.one_off` and applies it at its two doors, because a
transaction has no service door of its own; a transfer HAS one --
:func:`~app.services.transfer_service.update_transfer`, the door every mover
passes through (Transfer Invariant 4) -- so the rules are applied INSIDE it
(ruling **R-BAL96**): no door, present or future, can move a placed transfer
without re-placing it, and none can date one without its occurrence following.
The two rules themselves are the transaction twin's, stated once there and
reused as they are:

* **A period move RE-PLACES the transfer** (ruling **R-BAL93**, the twin of
  **R-BAL33**): moved to another paycheck it is due on that paycheck's start
  unless its date was not its old paycheck's start -- an owner-stated day,
  read by position -- which is :func:`one_off.due_date_after_move`, taking
  plain dates and the target :class:`~app.services.pay_calendar.DerivedPeriod`.
  **Into a card it follows its paycheck** (**ruling#2976**): an extra
  payment is not sent until marked, so its date always moves, unless a new
  date is typed in the same save (:func:`date_after_move`).  **A standing
  transfer into a card moves the same way** (**ruling#2991**), its
  occurrence staying (``repeating_row_move``), and so does the card's
  worked-out payment on its due dates (**ruling#4823**).  The payment a
  card sends each payday does not move at all (:mod:`._payoff_move`).
  For a one-time payment INTO A LOAN the due date is the installment it
  satisfies, so the re-placed date is graded by the loan-installment guard
  exactly as a hand-typed one is (it reads ``updates["due_date"]``, which
  :func:`re_place_the_date` has written by then).
* **The transfer records its own due date as the occurrence it answers**
  (ruling **R-BAL94**, the twin of **R-BAL25**): ``occurs_on = due_date``,
  written at birth (``one_time_transfer.place_one_time_transfer``) and by
  :func:`~._update._apply_remaining_fields`' one due-date arm whenever the
  date MOVES, so a date moved since this leaf leaves the two columns equal.
  A placed transfer can hold them apart until an edit next moves its date:
  a cleared cadence's survivor answers the occurrence its cadence named and
  keeps the due date its cadence last gave it, which need not be that day (a
  Monthly First rule's occurrence is the 1st, and its row is dated from the
  paycheck it defers onto); a cleared cadence's pre-R17 legacy row answers
  none (R-BAL94); and a one-time transfer born before this leaf answers
  none, even one whose date moved before it (that move wrote no
  ``occurs_on``), until an edit moves its date or ``X-ci-3`` backfills it.
  A one-time transfer answered NO occurrence until this leaf -- the
  undated, definition-linked shape finding **REC-516** names, whose last
  writer on this table the one-time branch was -- which is what
  ``recurrence:R19-b`` waited on for this table.
* **A typed figure RESTATES the definition's price in place, inside the
  door** (ruling **R-BAL92**; **R-BAL96** as amended 2026-09-21 after this
  leaf's adversarial review): the popover sends the figure a human typed as
  ``definition_price=`` -- an explicit act, distinct from ``amount_ownership``
  so that value keeps its one meaning (**R-BAL11**) -- and
  :func:`restate_definition_price` corrects the version the transfer's FINAL
  due date reads (after the re-placing, the twin of ``one_off.restate_price``),
  declares the transfer definition-priced and clears the flag (**R-BAL37**'s
  heal), all BEFORE the settle dispatch.  As first built the popover restated
  after the door had run, and a figure typed beside Status = Paid booked the
  pre-restate price on both legs, `$50.00` wrong on each account in the
  worked case: the settle is the door's, so the restate had to be too.

* **Two placed transfers of one definition may fall on one day**
  (ruling#5996).  A schedule cleared leaves several transfers under one
  definition, and a change of its dates can have put two of them on one day,
  each a real payment (:func:`take_the_places_away`).  Nothing generates for a
  definition with no schedule, so its date guards no double write, and no door
  asks whether another transfer already holds a day.  Until task#5915 a date
  index held one live transfer per day and three guards kept each door off it;
  the TRANSACTION table keeps its own
  (:func:`~app.services.one_off.another_row_answers`), because a definition
  there places several one-off rows and no door clears a bill's schedule.
  **No per-paycheck refusal is twinned** either: ``one_off.holds_a_row_in``
  states **R-BAL24**'s one-row-per-paycheck rule for a bank-born envelope's
  definition, which no transfer definition is; the paycheck-keyed indexes on
  this table cover rows answering no occurrence (``..._undated``), which a
  placed transfer is only until ``X-ci-3`` backfills it (finding#2992), and
  template-less rows (``uq_transfers_adhoc_dedupe``), which it never is.

Flask-isolated like the rest of the package: ORM rows and plain data in,
``updates`` mutated in place, no flush or commit of its own.  Reading the
source paycheck is a lazy load, which may autoflush pending writes; every
caller runs this before the first write.  **The owner's day is read here**
(:func:`~app.services.card_today.today_on_a_card`), as ``._status`` reads it,
so that no door, present or future, can move a transfer into a card without it.
"""

from datetime import date

from app.enums import AmountSourceEnum
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.services.amount_ownership import derived_ownership
from app.services.card_row_dates import RowDates
from app.services.card_today import today_on_a_card
from app.services.one_off import RowToMove, due_date_after_move
from app.services.pay_calendar import DerivedPeriod
from app.services.repeating_row_move import repeating_date_after_move
from app.services.recurrence import FIRST_PLACE_IN_LINE


def date_after_move(
    xfer: Transfer, stated: date, target: DerivedPeriod, to_account: Account,
) -> date:
    """Return the day placed *xfer* is due once moved to *target*.

    The one assembly of what ``one_off.due_date_after_move`` reads for a placed
    transfer (a standing one's is ``repeating_row_move``), for this door and for
    the preview that says what the door will do.  Into a card
    the row is an extra payment (**ruling#2976**), asked of the account the
    update leaves it pointing at, as a one-time transfer's first date is
    (``routes/transfers/_instances``).

    Args:
        xfer: The placed transfer, before any write.
        stated: The date the update leaves on it.
        target: The paycheck it moves to.
        to_account: The account the update leaves it paying into.

    Returns:
        The date it is due after the move.
    """
    return due_date_after_move(
        RowToMove(
            stated=stated,
            held=xfer.due_date,
            source_start=xfer.pay_period.start_date,
            card_today=today_on_a_card(to_account),
            is_extra_payment=True,
        ),
        target,
    )


def re_place_the_date(
    xfer: Transfer, updates: dict[str, object], target: DerivedPeriod | None,
    *, placed: bool, to_account: Account,
) -> bool:
    """Re-place a placed transfer's date on a move, and say whether its date moves.

    The pre-write half of a placed transfer's update, asked by
    ``._update._apply_transfer_updates`` right after the endpoints and the
    target paycheck are resolved and BEFORE the loan-installment guard, so a
    one-time payment into a loan is graded on the installment the move
    leaves it with.  Two acts and one answer:

    * a period move RE-PLACES the due date (**R-BAL93**, and into a card
      **ruling#2976**): a no-op unless *updates* moves *xfer* to ANOTHER paycheck
      -- the popover posts its period select on every save -- and the date
      re-placed is the owner's typed one when the same edit carries a
      ``due_date`` (a day typed beside the move is the owner's, the twin's
      rule), else the transfer's own; the source paycheck's start is read off
      the row's ``pay_period`` while the foreign key still names it
      (:func:`date_after_move`);
    * whether the DATE MOVES -- the update leaves the transfer on a different
      day than it has -- is decided HERE, before any write, and returned:
      the due-date arm has the occurrence follow the date (**R-BAL94**) only
      then, so a moved date leaves the two equal.  A save that re-posts the
      day the transfer already has (the form posts every control it renders)
      moves nothing and re-keys nothing -- the twin's guard, which this
      leaf's adversarial review found missing from a first cut.

    Args:
        xfer: The transfer being updated, before any write.
        updates: The update kwargs, mutated in place: ``due_date`` is set (or
            replaced) with the re-placed date when the transfer moves.
        target: The paycheck the update leaves the transfer in, resolved off
            the owner's calendar by the caller; ``None`` when the update
            names none of the period-bearing fields.
        placed: Whether *xfer* is a rule-less definition's, read by the
            caller before any write.  A transfer that is not answers
            ``False``: its occurrence is its cadence's, so a date this writes
            leaves the occurrence where it is, and only a standing transfer into a
            card moved to another paycheck gets one (**ruling#2991**).
        to_account: The account the update leaves it paying into, resolved by
            the caller: an endpoint move in the same update changes it.

    Returns:
        Whether this update moves the placed transfer's date.
    """
    moves = target is not None and target.period_id != xfer.pay_period_id
    if not placed:
        re_dated = None if not moves else repeating_date_after_move(
            xfer, updates.get("due_date", xfer.due_date), target, account=to_account,
        )
        if re_dated is not None:
            updates["due_date"] = re_dated
        return False
    if moves:
        updates["due_date"] = date_after_move(
            xfer, updates.get("due_date", xfer.due_date), target, to_account,
        )
    return "due_date" in updates and updates["due_date"] != xfer.due_date


def take_the_places_away(
    template: TransferTemplate, *, from_place: int = FIRST_PLACE_IN_LINE,
) -> frozenset[int]:
    """Take *template*'s transfers out of the line its schedule kept, from one place on.

    **A definition with no schedule holds no place** (step#5216, decided on its
    card in "What a row with no place answers, and a cleared schedule's rows"):
    the act of clearing a schedule, beside the rule's own delete
    (``routes._recurrence_form_helpers._clear_recurrence_rule``), and of the
    template's hard delete, whose settled transfers outlive it
    (``routes._transfer_lifecycle.remove_transfer_definition``).  Each transfer
    is then a one-time transfer's shape, answering its date (**R-BAL94**), and
    a schedule added again later starts a line of its own at its first place,
    which a cleared line's place would otherwise hold: the claims read would
    count the old transfer as answering the new line's place, dropping that
    payment with no word, and the place index would refuse one written there.
    The new line takes in the transfer that answers each of its dates
    (:func:`take_into_the_line`).  Every transfer loses its place, whatever its
    state -- a paid or a deleted one too, since a deleted transfer's place
    blocks a write as a live one's does -- and in every scenario.  A transfer
    template is the one definition whose schedule a door clears: a transaction
    definition's update schema refuses "Does not repeat" (ruling **R-BAL23**).

    **Two of them may be left on one date** (ruling#5996): a transfer paid
    early, or one its owner put elsewhere, keeps its day while a change of the
    schedule's dates moves another place onto it, and both are real payments.
    The place told them apart while the schedule stood; without one, each is
    simply its own transfer.  A schedule added again takes one of the two into
    its line (:mod:`app.services.line_start`), and the pass that follows deletes
    the other where it is unpaid and nobody touched it.  One paid, changed by
    hand or holding its owner's records stays on its date.

    **A change of how often it repeats ends the line part way**
    (:func:`app.services.new_rhythm.end_the_old_line`, **ruling#5684**): the transfers
    from the new rhythm's first place on leave it, and those before keep their places.

    Args:
        template: The transfer template whose schedule is being cleared or replaced.
            Its transfers are written through the ORM, each its own UPDATE under its
            version counter; nothing is flushed here.
        from_place: The first place to leave; every one by default.

    Returns:
        The ids of the transfers that left, in every scenario.
    """
    leaving = db.session.query(Transfer).filter(
        Transfer.transfer_template_id == template.id,
        Transfer.user_id == template.user_id,
        Transfer.place_in_line >= from_place,
    ).all()
    for xfer in leaving:
        xfer.place_in_line = None
    return frozenset(xfer.id for xfer in leaving)


def take_into_the_line(
    xfer: Transfer, place_in_line: int, series_number: int,
) -> None:
    """Write *place_in_line* onto *xfer*, the transfer its schedule's line takes in there.

    **The other half of** :func:`take_the_places_away`: a line that begins takes in
    the transfer that answers each of its dates, so a later re-dating carries it
    with its place.  :func:`app.services.line_start.begin_the_line` calls it, which
    settles which transfer that is, and
    :func:`~app.services.line_start.price_those_taken_from` calls it again with the
    place the transfer has, where the save's amount reaches back to it.

    **It writes the columns itself rather than through**
    :func:`~app.services.transfer_service.update_transfer`, for the reason
    :func:`take_the_places_away` does: the act reaches every state, and that
    door refuses a deleted transfer (a deleted transfer takes no money, ruling
    **R-CC89**).  The place moves no money and no date.  The price series says which
    schedule's amount an unpaid one costs from now on (task#6205).  A transfer no
    repeat wrote takes the day it is due as its first, which has stood for it until now
    (``ck_transfers_place_has_a_first_day``).

    Args:
        xfer: A dated transfer of a definition with a schedule, in any state.  Written
            through the ORM under its version counter; nothing is flushed here.
        place_in_line: The place the schedule's walk gives the transfer's date.
        series_number: The price series it reads.
    """
    xfer.place_in_line = place_in_line
    xfer.series_number = series_number
    if xfer.first_due_on is None:
        xfer.first_due_on = xfer.due_date


def re_date(
    xfer: Transfer, occurs_on: date, pay_period_id: int, dates: RowDates,
) -> None:
    """Move unpaid *xfer* to the date its place in its schedule's line now has.

    **The schedule speaking, never the owner** (step#5216, **ruling#5682**: a change of
    when a transfer falls due re-dates the same transfer).  The maintain pass's writer
    calls it (``transfer_recurrence._apply_maintain_work``), and the pass that fills a new
    paycheck (``recurrence_engine.fill_the_line``), for the rows
    :meth:`~app.services._line_dates.LineDates.moves` decided, which holds the refusals:
    only an unpaid, live transfer its owner has not put elsewhere, to a date of today or
    later in a saved paycheck.

    **It writes the columns itself rather than through**
    :func:`~app.services.transfer_service.update_transfer`, whose paycheck is an owner's
    move: that raises the row's hold, dates it on a card by the day of the move and
    cancels a payoff row it takes to a later paycheck (**ruling#4909**), none of which a
    schedule's change of date does.  A Projected transfer has moved no money, so there is
    no record or posting to carry.

    Args:
        xfer: The transfer.  Written through the ORM under its version counter; nothing
            is flushed here.
        occurs_on: The date it answers from now on.
        pay_period_id: The saved paycheck that funds that date.
        dates: Its :class:`~app.services.card_row_dates.RowDates` there.
    """
    dates.put_on(xfer, occurs_on, pay_period_id)


def follow_its_paycheck(xfer: Transfer, pay_period_id: int) -> None:
    """Put *xfer* in the paycheck that took its own one's place, and change nothing else.

    A rebuild of the pay calendar deletes the paycheck a transfer sits in and records
    another in its place (:mod:`app.services.pay_period_lines`).  Like :func:`re_date` it
    is no move of the owner's, so none of what
    :func:`~app.services.transfer_service.update_transfer` does for one follows.

    Args:
        xfer: The transfer, in any state: one its owner put in this paycheck by hand, or
            one credited, cancelled or deleted, keeps its own date.  A paycheck holding
            one that moved money is never rebuilt.  Nothing is flushed here.
        pay_period_id: The paycheck.
    """
    xfer.pay_period_id = pay_period_id


def restate_definition_price(
    xfer: Transfer, updates: dict[str, object], *, placed: bool,
) -> None:
    """Perform a placed transfer's typed-figure act: restate, re-attach, unflag.

    A no-op when *updates* carries no ``definition_price``.  The transfer
    twin of ``one_off.restate_price``, as one act inside the door (ruling
    **R-BAL96** as amended): ``updates["definition_price"]`` is
    the figure a human typed on the popover of a one-time transfer, and it is
    a statement about the DEFINITION -- the one placed transfer IS the
    definition, so there is no "one occurrence among many" for the figure to
    be about.  The version the transfer's FINAL due date reads takes the
    figure (``template_amount_service.restate_in_effect``; the re-placing
    has already written that date into *updates* when the same save moves
    the transfer), the pair is declared priced by the definition (which
    ``_amount.apply_amount_ownership`` lands on the transfer, whose legs read
    it, re-attaching a transfer the pre-X-ci flip left OWN), and the flag comes
    off -- idempotent on a transfer never detached.  The ordering that makes
    this the door's act and not the popover's: it runs after every refusal
    and BEFORE the settle dispatch, so a figure typed beside Status = Paid is
    what the legs book.

    The key is READ and left in *updates* rather than popped, for the reason
    ``_apply_transfer_updates`` gives for ``amount_ownership``: the audit's
    ``fields_changed`` reads the keys, and a re-price that vanished from the
    audit trail is the defect a first revision of that block shipped.

    Args:
        xfer: The transfer being updated, before any write; its ``template``
            is the definition whose price is restated.
        updates: The update kwargs, mutated in place: ``amount_ownership``
            (the definition's) and ``is_override`` (``False``) are written
            beside ``definition_price``; ``due_date`` is read for the day.
        placed: Whether *xfer* is a rule-less definition's, read by the
            caller before any write.

    Raises:
        ValueError: *xfer* is not a placed transfer (a recurring definition's
            row is one occurrence among many, and restating its definition
            would re-price every occurrence -- the caller meant
            ``amount_ownership``); or the caller stated an ``amount_ownership``
            beside the figure, two answers to what prices the pair.  From
            ``restate_in_effect``: the definition holds no version, a state no
            producer of a rule-less transfer definition writes.
    """
    if "definition_price" not in updates:
        return
    if not placed:
        raise ValueError(
            "update_transfer was given definition_price on a transfer that is "
            "not a rule-less definition's: a recurring definition's transfer "
            "is one occurrence among many, and its typed figure is its OWN "
            "(amount_ownership), never a restatement of the definition."
        )
    if "amount_ownership" in updates:
        raise ValueError(
            "update_transfer was given definition_price beside amount_ownership: "
            "two statements of what prices this pair.  A one-time transfer's "
            "typed figure is the first alone (ruling R-BAL92); the second is "
            "for a transfer that owns its figure."
        )
    template_amount_service.restate_in_effect(
        xfer.template, updates["definition_price"],
        on=updates.get("due_date", xfer.due_date),
        series_number=xfer.series_number,
    )
    updates["amount_ownership"] = derived_ownership(AmountSourceEnum.TEMPLATE)
    updates["is_override"] = False


def file_every_transfer(template: TransferTemplate) -> None:
    """File every transfer of rule-less *template* under its category, whatever its state.

    The transfer twin of ``definition_edit._file_every_row`` (step#6229): a
    one-time transfer is one item, so its category reaches its paid,
    cancelled, overridden and hidden transfers too.  No balance reads a
    category, so no figure moves.  Through the ORM, so each transfer's version
    counter moves and a stale page of it is told so.

    Args:
        template: The definition, its new category already applied.
    """
    for xfer in db.session.query(Transfer).filter(
        Transfer.transfer_template_id == template.id,
        Transfer.category_id.is_distinct_from(template.category_id),
    ).order_by(Transfer.id):
        xfer.category_id = template.category_id


def refile_definition(
    xfer: Transfer, updates: dict[str, object], *, placed: bool,
) -> None:
    """Take a placed transfer's changed category to its definition and its siblings.

    A one-time transfer's category is its definition's, as a one-off bill's is
    (step#6229).  Written to the transfer alone, the definition kept the old one
    and the next save of the definition put it back on an unpaid transfer in
    silence.  **Only a category this transfer does not already have**: the
    popover posts the box on every save, and a transfer filed before its item
    was re-filed posts its own old category back.

    Before the transfer's own fields are written, like
    :func:`restate_definition_price`, so the read here flushes no half-applied
    transfer.

    Args:
        xfer: The transfer being updated, before any write; its ``template`` is
            the definition re-filed.
        updates: The update kwargs, read for ``category_id``, whose ownership
            the caller has checked.
        placed: Whether *xfer* is a rule-less definition's, read by the caller
            before any write.
    """
    if (
        not placed or "category_id" not in updates
        or updates["category_id"] == xfer.category_id
    ):
        return
    xfer.template.category_id = updates["category_id"]
    file_every_transfer(xfer.template)
