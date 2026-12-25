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

* **Two placed transfers of one definition never answer one day**
  (:func:`reject_a_day_another_row_answers`, over
  :func:`another_transfer_answers`): the occurrence index
  ``idx_transfers_template_scenario_occurrence`` is unique on ``(template,
  scenario, occurs_on)`` over live rows, and a date write that would collide
  is refused as a designed :class:`~app.exceptions.ValidationError` -- a
  sentence the popover renders -- rather than met as an ``IntegrityError``
  the route answers with *Invalid reference*.  A cleared cadence's survivors
  are the rows this can happen to: several transfers, one definition, each
  answering the occurrence the cadence named.  It is the TRANSFER table's
  statement of the predicate ``one_off.another_row_answers`` states for the
  transaction table -- two indexes over two tables whose definition columns
  differ by name (``template_id`` / ``transfer_template_id``), so one body
  parameterised on the model would need the column registry plan step
  X-au-k deleted; two twins, one per index, is the honest shape.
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

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, or_

from app.enums import AmountSourceEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service
from app.services.amount_ownership import derived_ownership
from app.services.card_today import today_on_a_card
from app.services.one_off import (
    PlacedDates,
    RowToMove,
    dates_after_move,
    takes_the_day_back,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.repeating_row_move import repeating_date_after_move


@dataclass(frozen=True)
class DayLeft:
    """When an update leaves a transfer due.

    Attributes:
        shown: The day it is due once updated, given or worked out: the one its
            price and its loan's installment are read on.  ``None`` only for a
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


def re_place_and_grade_the_day(
    xfer: Transfer, updates: dict[str, object], target: DerivedPeriod | None,
    *, placed: bool, to_account: Account,
) -> DayLeft:
    """Re-place a transfer's dates on a move and grade the day it is left due.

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
    * whether the day it is DUE changes, or the day it was GIVEN, is the one
      predicate under which that day is graded against the definition's siblings
      (:func:`reject_a_day_another_row_answers`): a payday typed over a transfer
      already due that day becomes the occurrence it answers;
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
        ValidationError: The update leaves it no day of its own beside a sibling that
            has none (:func:`meets_an_undated_sibling`), or from
            :func:`reject_a_day_another_row_answers`.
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
    shown = dates.shown_in(target.start_date if moves else xfer.payday)
    if (shown, dates.stated) != (xfer.due_date, xfer.stated_due_date):
        reject_a_day_another_row_answers(xfer, shown)
    if re_placed and meets_an_undated_sibling(xfer, dates, target):
        raise ValidationError(
            "That paycheck already holds another transfer of this item with no due "
            "date, so this one needs a date of its own. Type one and save again."
        )
    return DayLeft(shown, re_keys=_re_keys(xfer, dates, shown))


def _re_keys(xfer: Transfer, dates: PlacedDates, shown: date) -> bool:
    """Whether *xfer*'s occurrence becomes what *dates* state (:attr:`DayLeft.re_keys`).

    Args:
        xfer: The placed transfer, before any write.
        dates: What the update leaves it with.
        shown: The day it is due with them.
    """
    return dates.stated != xfer.stated_due_date or (
        dates.stated is None and shown != xfer.due_date
    )


def another_transfer_answers(xfer: Transfer, day: date) -> bool:
    """Whether a live transfer of *xfer*'s definition other than *xfer* takes *day*.

    The transfer occurrence index's own predicate, and a transfer nobody gave a day
    that is due on *day*, which no index can see: the twin of
    :func:`one_off.another_row_answers` over the transaction table (the
    module docstring says why they are two).

    Args:
        xfer: The placed transfer, before any write.
        day: The day it would be due.

    Returns:
        ``True`` when the write would collide.
    """
    return (
        db.session.query(Transfer.id)
        .filter(
            Transfer.transfer_template_id == xfer.transfer_template_id,
            Transfer.scenario_id == xfer.scenario_id,
            or_(
                Transfer.occurs_on == day,
                and_(
                    Transfer.occurs_on.is_(None),
                    Transfer.stated_due_date.is_(None),
                    Transfer.due_date == day,
                ),
            ),
            Transfer.is_deleted.is_(False),
            Transfer.id != xfer.id,
        )
        .first()
    ) is not None


def meets_an_undated_sibling(
    xfer: Transfer, dates: PlacedDates, target: DerivedPeriod,
) -> bool:
    """Whether an update puts two of *xfer*'s item that answer no day in one paycheck.

    One answering no occurrence is known by its item and its paycheck (step#6536), so a
    paycheck holds one of them: ``idx_transfers_template_scenario_undated``.  Into a card
    two of them can be due on different days, each the day it came onto the card, so
    :func:`another_transfer_answers` does not see the pair.  A bill's twin is
    ``one_off.holds_a_row_in``, which counts a dated row too (**R-BAL24**).

    Args:
        xfer: The placed transfer, before any write.
        dates: What the update leaves it with (:func:`transfer_dates_after_move`).
        target: The paycheck the update leaves it in.

    Returns:
        ``True`` when the write would collide.
    """
    shown = dates.shown_in(target.start_date)
    answers = dates.stated if _re_keys(xfer, dates, shown) else xfer.occurs_on
    if answers is not None:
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


def reject_a_day_another_row_answers(xfer: Transfer, day: date) -> None:
    """Refuse *day* for placed *xfer* when a sibling of its definition already takes it.

    Asked by :func:`re_place_and_grade_the_day` for a placed transfer whose dates
    this update CHANGES; a save that leaves them alone collides with
    nothing and is not asked.

    Args:
        xfer: The placed transfer, before any write.
        day: The day the update leaves it due, given or not.

    Raises:
        ValidationError: Another live transfer of the same definition, in the
            same scenario, already takes *day*.
    """
    if another_transfer_answers(xfer, day):
        raise ValidationError(
            "Another transfer of this item is already due that day, so this "
            "one cannot be. Pick a different day."
        )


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
    be about.  The version the transfer's FINAL due date reads takes the
    figure (``template_amount_service.restate_in_effect``), the pair is
    declared priced by the definition (which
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
        on=due,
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
