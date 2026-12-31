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

* **A period move keeps the day somebody gave the transfer, and one nobody
  gave a day follows its paycheck** (step#6536), which is
  :func:`one_off.dates_after_move`.  **Into a card it follows its paycheck
  whoever dated it** (**ruling#2976**): an extra
  payment is not sent until marked, so its date always moves, unless a new
  date is typed in the same save (:func:`transfer_dates_after_move`).  **One whose
  day is taken back follows its paycheck too**, moved or not (step#6885,
  :func:`one_off.takes_the_day_back`).  **A
  standing transfer into a card moves the same way** (**ruling#2991**), its
  occurrence staying (``repeating_row_move``), and so does the card's
  worked-out payment on its due dates (**ruling#4823**).  The payment a
  card sends each payday does not move at all (:mod:`._payoff_move`).
  For a one-time payment INTO A LOAN the due date is the installment it
  satisfies, so the day the move leaves it due is graded by the
  loan-installment guard exactly as a hand-typed one is
  (:attr:`DayLeft.shown`).
* **The transfer records the day given as the occurrence it answers**
  (ruling **R-BAL94**, the twin of **R-BAL25**), written at birth
  (``one_time_transfer.place_one_time_transfer``) and by
  :func:`~._update._apply_the_plan`'s one due-date arm whenever this
  module says the occurrence follows (:attr:`DayLeft.re_keys`).  One nobody
  gave a day answers none.  A placed transfer can hold the two apart until
  an edit next moves its date: a cleared cadence's survivor answers the
  occurrence its cadence named and keeps the due date its cadence last gave
  it, which need not be that day (a Monthly First rule's occurrence is the
  1st, and its row is dated from the paycheck it defers onto).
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
  definition, and a change of its dates, a move or a date typed can put two of
  them on one day, each a real payment (:func:`take_the_places_away`).  Nothing
  generates for a definition with no schedule, so its date guards no double
  write, and no door asks whether another transfer already holds a day.  Until
  task#5915 a date index held one live transfer per day and three guards kept
  each door off it; the TRANSACTION table keeps its own
  (:func:`~app.services.one_off.another_row_answers`), because a definition
  there places several one-off rows and no door clears a bill's schedule.
* **A paycheck holds one transfer of a definition that answers no
  occurrence** (:func:`meets_an_undated_sibling`, step#6536), refused before
  ``idx_transfers_template_scenario_undated`` can: nothing but its item and
  its paycheck tells such a transfer from another.  A dated one beside it is
  allowed, where ``one_off.holds_a_row_in`` states **R-BAL24**'s
  one-row-per-paycheck rule for a bill's rule-less definition.

Flask-isolated like the rest of the package: ORM rows and plain data in,
``updates`` mutated in place, no flush or commit of its own.  Reading the
source paycheck is a lazy load, which may autoflush pending writes; every
caller runs this before the first write.  **The owner's day is read here**
(:func:`~app.services.card_today.today_on_a_card`), as ``._status`` reads it,
so that no door, present or future, can move a transfer into a card without it.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import or_

from app.enums import AmountSourceEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.services.amount_ownership import derived_ownership
from app.services.card_row_dates import RowDates
from app.services.card_today import today_on_a_card
from app.services.definition_accounts import accounts_taken
from app.services.definition_goals import DefinitionSays, goals_followed, goals_of
from app.services.one_off import (
    PlacedDates,
    RowToMove,
    dates_after_move,
    takes_the_day_back,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.repeating_row_move import repeating_date_after_move
from app.services.transfer_service._endpoints import (
    _apply_endpoint_move,
    _resolve_endpoints,
)
from app.services.transfer_service._goal_sides import write_goals
from app.utils.due_days import day_before_its_card


@dataclass(frozen=True)
class DayLeft:
    """When an update leaves a transfer due.

    Attributes:
        shown: The day it is due once updated, given or worked out: the one its
            loan's installment is read on.  ``None`` only for a
            transfer naming no definition, whose loan reads that as its own monthly
            day.
        re_keys: Whether the occurrence it answers becomes the day it states
            (**R-BAL94**), ``None`` where it states none.
    """

    shown: date | None
    re_keys: bool


def transfer_dates_after_move(
    xfer: Transfer, target: DerivedPeriod, to_account: Account,
    *, updates: Mapping[str, object],
) -> PlacedDates:
    """Return the dates placed *xfer* holds once moved to *target*, or its day taken back.

    The one assembly of what ``one_off.dates_after_move`` reads for a placed
    transfer (a standing one's is ``repeating_row_move``), for this door and for
    the preview that says what the door will do.  Into a card
    the row is an extra payment (**ruling#2976**), asked of the account the
    update leaves it pointing at, as a one-time transfer's first date is
    (``routes/transfers/_instances``).

    Args:
        xfer: The placed transfer, before any write.
        target: The paycheck the update leaves it in.
        to_account: The account the update leaves it paying into.
        updates: The update kwargs, read for a ``due_date`` given or taken back;
            empty for a move that states none, as Carry Forward's does.

    Returns:
        Its :class:`~app.services.one_off.PlacedDates`.
    """
    return dates_after_move(RowToMove(
        typed=updates.get("due_date"),
        given=updates.get("due_date", xfer.stated_due_date),
        shown=xfer.due_date,
        on_card_from=xfer.on_card_from,
        card_today=today_on_a_card(to_account),
        is_extra_payment=True,
    ), target.start_date)


def re_place_the_date(
    xfer: Transfer, updates: dict[str, object], target: DerivedPeriod | None,
    *, placed: bool, to_account: Account,
) -> DayLeft:
    """Re-place a transfer's dates on a move and say when it is left due.

    The pre-write half of an update that dates or moves a transfer, asked by
    ``._update._apply_transfer_updates`` right after the endpoints and the
    target paycheck are resolved and BEFORE the loan-installment guard, so a
    one-time payment into a loan is graded on the installment the move
    leaves it with:

    * a period move states the dates it leaves (:func:`transfer_dates_after_move`):
      a no-op unless *updates* moves *xfer* to ANOTHER paycheck -- the popover
      posts its period select on every save.  A ``due_date`` beside the move is
      the owner's, so **a door that posts back the date it was drawn with drops
      it first**.  A day taken back states them too, in the paycheck the update
      leaves it in;
    * whether the OCCURRENCE follows is asked of the day it STATES: a new one is
      the occurrence it answers, and one nobody gave a day answers none once it
      moves.  A save that states neither re-keys nothing, so a cleared cadence's
      survivor keeps the occurrence its cadence named.

    Args:
        xfer: The transfer being updated, before any write.
        updates: The update kwargs, mutated in place: a move sets ``due_date``
            and ``on_card_from``.
        target: The paycheck the update leaves the transfer in, resolved off
            the owner's calendar by the caller; ``None`` when the update
            names none of the period-bearing fields, ``due_date`` among them.
        placed: Whether *xfer* is a rule-less definition's, read by the
            caller before any write.  A transfer that is not keeps the
            occurrence it answers, its cadence's, and only a standing transfer
            into a card moved to another paycheck gets a date here
            (**ruling#2991**).
        to_account: The account the update leaves it paying into, resolved by
            the caller: an endpoint move in the same update changes it.

    Returns:
        The :class:`DayLeft`.

    Raises:
        ValidationError: The update leaves it answering no day beside a sibling that
            answers none (:func:`meets_an_undated_sibling`).
    """
    moves = target is not None and target.period_id != xfer.pay_period_id
    if not placed:
        re_dated = None if not moves else repeating_date_after_move(
            xfer, updates.get("due_date"), target, account=to_account,
        )
        if re_dated is not None:
            updates["due_date"] = re_dated
        return DayLeft(updates.get("due_date", xfer.due_date), re_keys=False)
    re_placed = moves or takes_the_day_back(xfer, updates)
    if re_placed:
        dates = transfer_dates_after_move(xfer, target, to_account, updates=updates)
        updates["due_date"] = dates.stated
        updates["on_card_from"] = dates.on_card_from
    else:
        dates = PlacedDates(
            updates.get("due_date", xfer.stated_due_date),
            updates.get("on_card_from", xfer.on_card_from),
        )
    if re_placed and meets_an_undated_sibling(xfer, dates, target):
        raise ValidationError(
            "That paycheck already holds another transfer of this item with no due "
            "date, so this one needs a date of its own. Type one and save again."
        )
    return DayLeft(
        dates.shown_in(target.start_date if moves else xfer.payday),
        re_keys=_re_keys(xfer, dates, target if moves else None),
    )


def _re_keys(
    xfer: Transfer, dates: PlacedDates, target: DerivedPeriod | None,
) -> bool:
    """Whether *xfer*'s occurrence becomes what *dates* state (:attr:`DayLeft.re_keys`).

    Args:
        xfer: The placed transfer, before any write.
        dates: What the update leaves it with.
        target: The paycheck it moves to, or ``None`` where it stays in its own.
    """
    shown = dates.shown_in(xfer.payday if target is None else target.start_date)
    return dates.stated != xfer.stated_due_date or (
        dates.stated is None and shown != xfer.due_date
    )


def answers_none_once_moved(
    xfer: Transfer, dates: PlacedDates, target: DerivedPeriod,
) -> bool:
    """Whether moving *xfer* leaves it answering no occurrence.

    Args:
        xfer: The placed transfer, before any write.
        dates: What the move leaves it with (:func:`transfer_dates_after_move`).
        target: The paycheck it moves to.

    Returns:
        ``False`` for one given a day, and for one whose occurrence the move leaves alone.
    """
    answers = dates.stated if _re_keys(xfer, dates, target) else xfer.occurs_on
    return answers is None


def meets_an_undated_sibling(
    xfer: Transfer, dates: PlacedDates, target: DerivedPeriod,
) -> bool:
    """Whether an update puts two of *xfer*'s item that answer no day in one paycheck.

    One answering no occurrence is known by its item and its paycheck (step#6536), so a
    paycheck holds one of them: ``idx_transfers_template_scenario_undated``.  A bill's
    twin is ``one_off.holds_a_row_in``, which counts a dated row too (**R-BAL24**).

    Args:
        xfer: The placed transfer, before any write.
        dates: What the update leaves it with (:func:`transfer_dates_after_move`).
        target: The paycheck the update leaves it in.

    Returns:
        ``True`` when the write would collide.
    """
    if not answers_none_once_moved(xfer, dates, target):
        return False
    return (
        db.session.query(Transfer.id)
        .filter(
            Transfer.transfer_template_id == xfer.transfer_template_id,
            Transfer.scenario_id == xfer.scenario_id,
            Transfer.pay_period_id == target.period_id,
            Transfer.occurs_on.is_(None),
            or_(
                Transfer.is_override.is_(False),
                Transfer.stated_due_date.is_(None),
            ),
            Transfer.is_deleted.is_(False),
            Transfer.id != xfer.id,
        )
        .first()
    ) is not None


def take_the_places_away(template: TransferTemplate) -> None:
    """Take every one of *template*'s transfers out of the line its schedule kept.

    **A definition with no schedule holds no place** (step#5216, decided on its
    card in "What a row with no place answers, and a cleared schedule's rows"):
    the act of clearing a schedule, beside the rule's own delete
    (``routes._recurrence_form_helpers._clear_recurrence_rule``), and of the
    template's hard delete, whose settled transfers outlive it
    (``routes._transfer_lifecycle.remove_transfer_definition``).  Each transfer
    is then a one-time transfer's shape, answering its date (**R-BAL94**, until a
    move: :func:`~app.services.transfer_service.undate_transfers_of_a_stopped_repeat`),
    and a schedule added again later starts a line of its own at its first place,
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
    (:func:`app.services.new_rhythm.end_the_old_line`, **ruling#5684**), which says which
    transfers leave it and hands them to :func:`take_out_of_the_line`.

    Args:
        template: The transfer template whose schedule is being cleared.
    """
    take_out_of_the_line(db.session.query(Transfer).filter(
        Transfer.transfer_template_id == template.id,
        Transfer.user_id == template.user_id,
        Transfer.place_in_line.isnot(None),
    ))


def take_out_of_the_line(xfers: Iterable[Transfer]) -> None:
    """Take *xfers* out of the line their schedule kept, each then answering its date alone.

    Args:
        xfers: Transfers of one definition, owner-checked by the caller, in any state
            (:func:`take_the_places_away`).  Written through the ORM, each its own UPDATE
            under its version counter; nothing is flushed here.
    """
    for xfer in xfers:
        xfer.place_in_line = None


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

    **And onto the two accounts its item is between that day** (step#5218): the transfer
    twin of :func:`~app.services.card_row_dates.re_date_a_bill`, whose docstring says why.
    With them come the goals its item is for that day, where it is not for ones its owner
    picked (:func:`~app.services.definition_goals.goals_followed`).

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

    Raises:
        NotFoundError: An account is not its owner's.
        ValidationError: See ``_endpoints._resolve_endpoints``.
    """
    taken = accounts_taken(xfer, dates.off_a_card)
    goals = goals_followed(
        xfer, taken, goals_of(xfer.template).on(xfer.day_off_a_card),
        DefinitionSays.on(xfer.template, dates.off_a_card),
    )
    # Read first: the look-up can flush, and must not flush the transfer half written.
    endpoints = _resolve_endpoints(xfer, xfer.user_id, {
        "from_account_id": taken.from_account_id, "to_account_id": taken.to_account_id,
    })
    dates.put_on(xfer, occurs_on, pay_period_id)
    _apply_endpoint_move(xfer, endpoints)
    write_goals(xfer, goals)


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


def follow_its_payday(
    xfer: Transfer, occurs_on: date | None, pay_period_id: int, dates: RowDates, *,
    held: bool,
) -> None:
    """Date *xfer* again as its payday is put on another day, and change nothing it paid.

    The writer of every transfer that act dates but the ones its schedule speaks for, which
    :func:`re_date` moves onto their accounts of the day: one paid, cancelled or hidden is on
    the accounts it was on and for the goals it was for, and one its owner put elsewhere, or a
    typed balance holds to its day, is on its own (:mod:`app.services.rows_on_a_payday`).  A
    paid one's money moved when it did: its event is not asked.

    Args:
        xfer: The transfer, in any state.  Written through the ORM under its version counter;
            nothing is flushed here.
        occurs_on: The date it answers from now on, ``None`` for one answering none.
        pay_period_id: The paycheck it is in from now on.
        dates: Its :class:`~app.services.card_row_dates.RowDates`.
        held: Whether to mark it as changed by hand.  One marked already stays so.
    """
    dates.put_on(xfer, occurs_on, pay_period_id)
    xfer.is_override = xfer.is_override or held


def restate_definition_price(
    xfer: Transfer, updates: dict[str, object], *, placed: bool, due: date | None,
) -> None:
    """Perform a placed transfer's typed-figure act: restate, re-attach, unflag.

    A no-op when *updates* carries no ``definition_price``.  The transfer
    twin of ``one_off.restate_price``, as one act inside the door (ruling
    **R-BAL96** as amended): ``updates["definition_price"]`` is
    the figure a human typed on the popover of a one-time transfer, and it is
    a statement about the DEFINITION -- the one placed transfer IS the
    definition, so there is no "one occurrence among many" for the figure to
    be about.  The version its FINAL dates price it by
    (:attr:`~app.models._due_date.DueDatedMixin.priced_on`) takes the figure
    (``template_amount_service.restate_in_effect``), the pair is declared priced
    by the definition (which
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
            beside ``definition_price``.
        placed: Whether *xfer* is a rule-less definition's, read by the
            caller before any write.
        due: The day the update leaves it due (:attr:`DayLeft.shown`).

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
        on=day_before_its_card(
            due, given=xfer.first_due_on,
            on_card_from=updates.get("on_card_from", xfer.on_card_from),
        ),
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
