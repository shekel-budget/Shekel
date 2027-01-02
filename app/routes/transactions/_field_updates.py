"""The PATCH handler's FIELD-APPLICATION step.

**Split out of :mod:`.mutations` at plan step ``balance:X-bi-7a``**, whose
re-key of the override flip pushed that module to ``max-module-lines``; the
cut is the one X-au-j made for :mod:`._gates`, one step later in the same
handler: the gates run BEFORE this step, and what follows it
(``apply_requested_status`` and the commit) stays with the handler, as the
posting reconcile between them did until task#3097.

**This step forks on two questions** (plan step ``balance:X-bi-7b``, task#8006).

*Does the row's item repeat?*  The grid popover is a one-time item's whole
lifecycle (**R-BAL23**): the flags it posts are the DEFINITION's
and land there through the one act the template edit form calls
(:mod:`app.services.definition_edit`, ruling **R-BAL36**).  A repeating item has a
form of its own for those.

*Did a schedule write the row* (``Transaction.recurs``)?  One it did not is the owner's:
a name or category typed on it puts it in the row of that name, on an item that repeats too
(:mod:`app.services.purchase_row`, step#6532);
a figure typed on it is its own, as the one before was, and changes nothing else
(step#6532); a period move keeps the day somebody gave it, and
one given none follows its paycheck (step#6536), but on a card by whether the
bill was bought (**ruling#2976**).  One it did is detached by a typed figure or a period
move (OWN, ``is_override``), because that is a statement about one
occurrence among many; and on a card a move re-dates it by the one-time rule
(**ruling#2991**, ``repeating_row_move``), its occurrence staying.

Boundary discipline: this writes the loaded row from the request's
already-schema-loaded ``data``; it issues no query of its own beyond the
lazy loads the row's accessors make and the definition edit's own, and it
does not commit.
"""

from dataclasses import dataclass
from datetime import date

from app import ref_cache
from app.models.transaction import Transaction
from app.schemas.validation import (
    LEFTOVER_ANSWER_KEY,
    ONE_TIME_ANSWER_KEY,
    PAYCHECK_ANSWER_KEY,
)
from app.services import (
    definition_edit,
    status_seam,
    transaction_service,
)
from app.services.amount_ownership import state_own_amount
from app.services.card_row_dates import dates_once_turned
from app.services.card_today import today_on_a_card
from app.services.one_off import (
    PlacedDates,
    RowToMove,
    dates_after_move,
    meets_an_open_pot_in,
    state_dates,
    takes_the_day_back,
)
from app.services.leftover_setting_service import (
    AnswerSave,
    HeldByAnEnvelope,
    move_refusal,
    save_answer,
    what_only_an_envelope_holds,
)
from app.services.one_time_answer import (
    state_terms,
    terms_after_a_move,
    terms_as_picked,
    terms_of,
)
from app.services.pay_calendar import DerivedPeriod, calendar_for
from app.services.paycheck_leftover_service import choose_for_the_paycheck
from app.services.purchase_row import (
    ROW_FIELDS,
    RowAskedFor,
    SavedWith,
    put_in,
    refusal_to_put_in,
    row_asked_for,
)
from app.services.repeating_row_move import repeating_date_after_move
from app.utils.balance_predicates import is_projected
from app.utils.dates import display_today

from app.routes._authored_figure import keep_only_a_typed_due_date, take_a_pick
from app.routes.transactions._helpers import _error_transaction_response


# The PATCH fields the status seam writes, so the generic ``setattr`` loop in
# :func:`_apply_regular_update` must NOT.  They are one fact -- a row is settled
# if and only if a day says so, its payment's or the one it was closed on -- and
# ``status_seam.apply_status_change`` writes them in one act after
# verifying the transition and expiring the ``status`` relationship.  A bare
# ``setattr`` would skip all of that, and ``settled_on`` names no column of the
# row (step#6236), so the day would be set on the object and stored nowhere.
# The seam is its single door (findings **N-183** and **N-185**).  Naming the
# pair here is what keeps the loop from growing a third member silently.
#: The fields a SEAM owns, excluded from the field-application loop so it
#: cannot become a second writer of any of them.  ``settled_amount``
#: joined at plan step X-au-c3: it states WHAT MOVED, so a bare ``setattr``
#: could book money on a row that never settled and could do it beside a basis
#: saying something else.  It reaches the record only through
#: ``apply_requested_status``, which hands it to the settle verb or refuses it
#: with a designed 400 when no settle is happening.
#:
#: ``estimated_amount`` joined at plan step **X-au-k**, and it is the one
#: member this set no longer has to be TRUSTED about: the column is read-only
#: on the model now, so a ``setattr`` that reached it raises ``AttributeError``
#: rather than half-writing the amount-ownership pair.  It stays named here
#: because the loop must SKIP it deliberately rather than crash, and because a
#: reader asking which fields a seam owns should find all five in one place.
#:
#: ``tender_account_id`` joined at plan step ``credit_card:CC-5-3``: it names
#: WHICH ACCOUNT the money moved through -- the payment's, never a
#: column of the row -- so a ``setattr`` would land it nowhere the model
#: declares, and it reaches the record only through
#: ``apply_requested_status`` beside the figure it belongs with.
#:
#: ``days_paid`` joined at step#6537: the day each matched payment was paid, which is
#: the payment's and goes through ``transaction_service.correct_days_paid``.
_SEAM_OWNED_FIELDS = frozenset({
    "status_id", "settled_on", "settled_amount", "estimated_amount",
    "tender_account_id", "days_paid",
})

#: The PATCH fields that are a one-time row's DEFINITION's whichever row it ends in (ruling
#: **R-BAL23**): whether a companion sees it, and the rest a popover does not draw.
#: Taken out of the payload before the row loop for such a row and landed on
#: the definition through :func:`definition_edit.apply_fields`; the row reads each off its
#: definition, so none is written on the row at all.  What happens to money
#: left over is the item's too, and dated: :func:`_take_the_answer`.  Its name and category say
#: WHICH item, and so are asked first (:func:`_take_the_row_asked_for`).  DERIVED from
#: :data:`definition_edit.EDITABLE_FIELDS` rather than spelled beside it, so
#: a field this door pops is one that act ``apply_fields`` writes: the other it
#: leaves out is the type, which the popover does not offer.
_ITEM_FIELDS = definition_edit.EDITABLE_FIELDS - ROW_FIELDS - {"transaction_type_id"}


def _re_files_the_row(txn, data) -> bool:
    """Whether this PATCH moves a placed row to ANOTHER grid row.

    The grid's row is a name and a category, so a placed row renamed or
    re-categorised at the popover leaves the row it was drawn in -- which an
    in-place cell swap cannot express, exactly as a period move cannot.  The
    handler asks this BEFORE :func:`_apply_field_updates` lands the new
    values, and triggers ``gridRefresh`` when it answers ``True``.

    Args:
        txn: The row being edited.
        data: The schema-loaded PATCH payload, before the field write.

    Returns:
        ``True`` for a row no schedule wrote whose submitted name or category differs
        from its own; ``False`` for every
        other row, whose grid row a PATCH does not move.
    """
    return txn.is_placed and any(
        field in data and data[field] != getattr(txn, field) for field in ROW_FIELDS
    )


def _take_the_row_asked_for(txn: Transaction, data: dict) -> RowAskedFor | None:
    """Take a placed row's name and category out of *data*, and return the row they ask for.

    Act 0 of :func:`_apply_field_updates`.  **Either posted as the row
    already holds it states nothing** (step#5160, step#6229): the popover posts both boxes
    on every save.

    Args:
        txn: The placed row being edited, before any write.
        data: The PATCH payload; both leave it.

    Returns:
        The row, or ``None`` where the save leaves it in its own.
    """
    return row_asked_for(
        txn, {field: data.pop(field) for field in ROW_FIELDS if field in data},
    )


@dataclass(frozen=True)
class _WhereItEnds:
    """Where a save leaves a placed row, read before any write.

    Attributes:
        moves_to: The paycheck it moves to; ``None`` when it stays in its own.
        row: The row a name or category typed puts it in; ``None`` when it stays in its own.
        item: The other fields of its item's the save states, by field.
        answered: The answer for money left over the save states, if any.
        payday: The first day of the paycheck it ends in.
        is_envelope: Whether it is money set aside there once the save is done.
    """

    moves_to: DerivedPeriod | None
    row: RowAskedFor | None
    item: dict
    answered: AnswerSave | None
    payday: date
    is_envelope: bool

    @classmethod
    def read(
        cls, txn: Transaction, *, moves_to: DerivedPeriod | None = None,
        row: RowAskedFor | None = None, item: dict | None = None,
        answered: AnswerSave | None = None,
    ) -> "_WhereItEnds":
        """Return where the save leaves *txn*, by what it states.

        Args:
            txn: The placed row being edited.
            moves_to: As :attr:`moves_to`.
            row: As :attr:`row`.
            item: As :attr:`item`.
            answered: As :attr:`answered`.
        """
        payday = txn.payday if moves_to is None else moves_to.start_date
        if row is not None and row.joins_another:
            is_envelope = row.another.leftover_setting.is_envelope_on(payday)
        elif answered is not None:
            is_envelope = ref_cache.leftover_answer_is_pooled(answered.answer_id)
        else:
            is_envelope = txn.template.leftover_setting.is_envelope_on(payday)
        return cls(moves_to, row, item or {}, answered, payday, is_envelope)

    @property
    def leaves_its_item(self) -> bool:
        """Whether the row ends in another item than its own."""
        return self.row is not None and not self.row.renames_its_item

    def saved_with(self, txn: Transaction, dates: PlacedDates) -> SavedWith:
        """Return what :mod:`~app.services.purchase_row` asks of a row that leaves its item.

        **A name no row has takes the settings of the save**, and where that changes none,
        those of the item the row leaves (a Decision on step#6532).

        Args:
            txn: The placed row, before any write.
            dates: The dates the save leaves it with (:func:`_dates_left`).
        """
        left = txn.template
        return SavedWith(
            day=self.payday if dates.stated is None else dates.stated,
            is_envelope=self.is_envelope,
            leftover_answer_id=(
                left.leftover_setting.answer_on(self.payday) if self.answered is None
                else self.answered.answer_id
            ),
            companion_visible=self.item.get("companion_visible", left.companion_visible),
        )

    def changes_a_setting(self, txn: Transaction) -> bool:
        """Whether the save states another answer, or another flag, than the row was drawn with.

        Args:
            txn: The placed row, before any write.
        """
        return self.answered is not None or any(
            value != getattr(txn.template, field) for field, value in self.item.items()
        )


def _take_the_answer(
    txn: Transaction, data: dict, target_period: DerivedPeriod | None,
    *, moves: bool,
) -> AnswerSave | None:
    """Take a placed row's answer for money left over out of *data*.

    Act 0 of :func:`_apply_field_updates` (step#6530).  It starts from the
    paycheck the save leaves the row in, so an item with rows in earlier ones
    keeps those as they were.  **The answer the card was drawn with states
    nothing**, for the reason the row's own category does not
    (:func:`_take_the_item_fields`): the card posts its dropdown on every save,
    and a move into a paycheck where the item says otherwise would carry the
    old paycheck's answer along with the row.

    Args:
        txn: The placed row being edited, before any write.
        data: The PATCH payload; the answer leaves it.
        target_period: The paycheck the payload names, or ``None`` where it
            names none and the row stays in its own.
        moves: Whether that is another paycheck than the row's.  A move states the
            row's day, and so does one typed on the card or taken back there: act 2
            writes each, and the answer leaves it alone.

    Returns:
        The save, or ``None`` when the card states no new answer.
    """
    answer_id = data.pop(LEFTOVER_ANSWER_KEY, None)
    if answer_id is None or answer_id == txn.leftover_answer_id:
        return None
    return AnswerSave(
        answer_id=answer_id,
        type_id=txn.template.transaction_type_id,
        payday=txn.payday if target_period is None else target_period.start_date,
        dated_row_id=txn.id if moves or "due_date" in data else None,
    )


def _write_the_rows_fields(txn: Transaction, data: dict, *, placed: bool) -> None:
    """Assign what is left of *data* onto the row's own columns.

    Act 1 of :func:`_apply_field_updates`, whose docstring says why the status
    and its day are the verb's to write, and a placed row's date act 2's.

    Args:
        txn: The Transaction being edited.  Mutated, not flushed.
        data: The PATCH payload, everything act 0 takes out already gone.
        placed: Whether a rule-less definition placed the row, read before any
            write.
    """
    for field, value in data.items():
        if field in _SEAM_OWNED_FIELDS:
            continue
        if field == "due_date":
            # The form's word for it; the row states it under a name of its own.
            if not placed:
                txn.stated_due_date = value
            continue
        setattr(txn, field, value)


def _dates_left(txn: Transaction, data: dict, ends: _WhereItEnds) -> PlacedDates:
    """Return the dates this save leaves placed *txn* with, read before any write.

    The date is the owner's typed one, else what the row holds.  A period move keeps
    or drops it by ``one_off.dates_after_move`` (**ruling#2976** on a card), and so
    does an emptied Due Date box, in the paycheck the save leaves the row in
    (``one_off.takes_the_day_back``, step#6885).  **An unpaid one that a name typed turns
    from a bill into money set aside, or back, is dated as one an answer turns**
    (``card_row_dates.dates_once_turned``), unless the save types its day.

    Args:
        txn: The placed row being edited.
        data: The PATCH payload, its ``due_date`` one typed or taken back.
        ends: Where the save leaves it.
    """
    if ends.moves_to is not None or takes_the_day_back(txn, data):
        return dates_after_move(_row_to_date(txn, data, ends), ends.payday)
    if (
        ends.leaves_its_item
        and "due_date" not in data
        and is_projected(txn)
        and ends.is_envelope != txn.tracks_purchases
    ):
        turned = dates_once_turned(txn, is_envelope=ends.is_envelope)
        return PlacedDates(turned.due_date, turned.on_card_from)
    return PlacedDates(data.get("due_date", txn.stated_due_date), txn.on_card_from)


def the_date_must_stay(txn: Transaction) -> bool:
    """Whether the Due Date box of *txn*'s card may be typed over but not emptied.

    For the browser to say before anything is sent (step#6885).  A repeating row whose
    box a move opened: empty, it would show its paycheck's day and not its repeat's.  And
    a bill its card counts from its date, that day having come (**ruling#2976**).

    **Judged on the row as it is drawn**, so it stops one save the door would take: a bill
    made an envelope and emptied at once, which two saves do.

    Args:
        txn: The row the card is drawn for.
    """
    if txn.recurs:
        return True
    emptied = _dates_left(txn, {"due_date": None}, _WhereItEnds.read(txn))
    return txn.stated_due_date is not None and emptied.stated is not None


def _state_what_it_says_of_unplanned(
    txn: Transaction, data: dict, moves_to: DerivedPeriod | None,
) -> None:
    """Write what one-time *txn* says of Unplanned money once this save is done.

    The end of act 0 of :func:`_apply_field_updates` (step#6129), its paycheck not yet
    written.  **An answer picked on the card stands wherever the save leaves the
    expense**: a move alone would set it again
    (:func:`~app.services.one_time_answer.terms_after_a_move`).  It was picked for the
    paycheck the card was drawn in, so the move is asked of it, and one that has ended
    is still the one it comes out of.

    Args:
        txn: The placed row being edited.
        data: The PATCH payload; the answer and its companion leave it.
        moves_to: The paycheck it moves to; ``None`` when it stays in its own.
    """
    picked = take_a_pick(data, ONE_TIME_ANSWER_KEY)
    terms = terms_as_picked(terms_of(txn), picked)
    if moves_to is not None:
        terms = terms_as_picked(
            terms_after_a_move(
                terms, calendar_for(txn.user_id),
                left_id=txn.pay_period_id, entered_id=moves_to.period_id,
                today=display_today(),
            ),
            picked,
        )
    state_terms(txn, terms)


def _refuse_its_row(
    txn: Transaction, ends: _WhereItEnds, dates: PlacedDates, chosen: int | None,
):
    """Refuse a name or category that puts placed *txn* in a row it cannot go in.

    Beside what :func:`~app.services.purchase_row.refusal_to_put_in` refuses: a setting
    changed in the same save as a name that has a row already.  Both settings are that row's,
    and this window said nothing of it (a Decision on step#6532).

    Args:
        txn: The placed row being edited.
        ends: Where the save leaves it.
        dates: The dates it leaves it with (:func:`_dates_left`).
        chosen: What the save chose for this paycheck's money left over, if anything.

    Returns:
        A designed 400 response tuple, or ``None`` when it may go there.
    """
    if ends.row is None:
        return None
    if ends.row.joins_another and (chosen is not None or ends.changes_a_setting(txn)):
        return _error_transaction_response(
            txn.id,
            f"You already have a {ends.row.another.name} row, and what happens to its money "
            "left over and who sees it are set for the whole row. Save the name by itself "
            "first, then change them there.",
        )
    refusal = refusal_to_put_in(txn, ends.row, ends.saved_with(txn, dates))
    return None if refusal is None else _error_transaction_response(txn.id, refusal)


def _refuse_a_second_pot(txn: Transaction, ends: _WhereItEnds):
    """Refuse to put placed *txn* beside money set aside for its item, still open.

    A move does it, and so does a name typed (``one_off.meets_an_open_pot_in``).  **A paid
    one named so sits beside it**: it holds nothing back.

    Args:
        txn: The placed row being edited.
        ends: Where the save leaves it.

    Returns:
        A designed 400 response tuple, or ``None`` when there is none there.
    """
    joins = ends.row is not None and ends.row.joins_another
    if not ends.is_envelope or not (
        ends.moves_to is not None or (joins and is_projected(txn))
    ):
        return None
    item = ends.row.another if joins else txn.template
    if not meets_an_open_pot_in(
        item,
        txn.pay_period_id if ends.moves_to is None else ends.moves_to.period_id,
        scenario_id=txn.scenario_id, besides=txn,
    ):
        return None
    way_out = "use another name" if joins else "pick another paycheck"
    return _error_transaction_response(
        txn.id,
        f"That paycheck already has money set aside for {item.name}. Change that "
        f"amount instead, or {way_out}.",
    )


def _refuse_where_it_lands(
    txn: Transaction, data: dict, dates: PlacedDates, ends: _WhereItEnds,
    chosen: int | None,
):
    """The end of act 0 of :func:`_apply_field_updates`: what a placed row may not do.

    Go in a row it cannot (:func:`_refuse_its_row`);
    have a day taken back that it keeps all the same, being the day a card counts it from;
    or, as money set aside, go beside an open amount of its item's
    (:func:`_refuse_a_second_pot`).  **Before the first write**, since the questions'
    own queries would flush it.

    Args:
        txn: The placed row being edited.
        data: The PATCH payload, its ``due_date`` one typed or taken back.
        dates: What the save leaves it with (:func:`_dates_left`).
        ends: Where the save leaves it.
        chosen: What the save chose for this paycheck's money left over, if anything.

    Returns:
        A designed 400 response tuple, or ``None`` when the save may go on.
    """
    refused = _refuse_its_row(txn, ends, dates, chosen)
    if refused is not None:
        return refused
    if takes_the_day_back(txn, data) and dates.stated is not None:
        noun = "deposit" if txn.is_income else "bill"
        return _error_transaction_response(
            txn.id,
            f"This {noun}'s due date has come, so your card already counts it from "
            "that day and the date cannot be taken away. You can type a different "
            "day.",
        )
    return _refuse_a_second_pot(txn, ends)


def _re_date_a_repeating_row(
    txn: Transaction, data: dict, target_period: DerivedPeriod,
) -> None:
    """Put the date a move leaves on a repeating row on a card into *data*.

    **ruling#2991**.  Into the payload for act 1 to write, which leaves the occurrence it
    answers.  Read at act 0, for the source paycheck.

    Args:
        txn: The repeating row being moved.
        data: The PATCH payload, its ``due_date`` set where the move writes one.
        target_period: The paycheck it moves to.
    """
    re_dated = repeating_date_after_move(
        txn, data.get("due_date"), target_period,
    )
    if re_dated is not None:
        data["due_date"] = re_dated


def _refuse_what_the_purchases_answer(txn: Transaction, data: dict):
    """Act 5 of :func:`_apply_field_updates`: refuse a figure or an account typed over purchases.

    Args:
        txn: The row, every field written.
        data: The PATCH payload.

    Returns:
        A designed 400 response tuple, or ``None`` when the save types neither.
    """
    if (
        data.get("settled_amount") is not None
        and transaction_service.states_no_amount(txn)
    ):
        return _error_transaction_response(
            txn.id,
            "This row's actual comes from the purchases recorded against it, "
            "so an amount typed here would be discarded. Record the purchase "
            "instead, or correct one that is already there.",
        )
    tender_account_id = data.get("tender_account_id")
    if (
        tender_account_id is not None
        and transaction_service.states_no_amount(txn)
        and tender_account_id != status_seam.tender_account_id_of(txn)
    ):
        return _error_transaction_response(
            txn.id,
            "This row's money is recorded as its purchases, each on its own "
            "account, so a 'Paid from' account chosen here would be "
            "discarded. Pick the account on the purchase instead.",
        )
    return None


def _row_to_date(txn: Transaction, data: dict, ends: _WhereItEnds) -> RowToMove:
    """Return a placed row as a move, or a day taken back, finds it, before any write.

    Args:
        txn: The placed row being dated.
        data: The PATCH payload, read for a ``due_date`` typed or taken back.
        ends: Where the save leaves it, and whether it is money set aside there: a card
            counts a bill's row from its date and an envelope's never.
    """
    return RowToMove(
        typed=data.get("due_date"),
        given=data.get("due_date", txn.stated_due_date),
        shown=txn.due_date,
        on_card_from=txn.on_card_from,
        card_today=today_on_a_card(txn.account, is_envelope=ends.is_envelope),
        was_envelope=txn.tracks_purchases,
    )


def _save_the_answer(
    txn: Transaction, answered: AnswerSave | None, *,
    held: HeldByAnEnvelope | None, target_period: DerivedPeriod | None,
):
    """Store a placed row's new answer, and refuse a move only an envelope could make.

    The end of act 2 of :func:`_apply_field_updates`, the row where the save
    leaves it.

    Args:
        txn: The row being edited.
        answered: What the save states of its item's money left over, if anything.
        held: What an envelope the save MOVES holds that a bill cannot, if anything.
        target_period: The paycheck it moves to.  Never ``None`` beside *held*.

    Returns:
        A designed 400 response tuple, or ``None``.

    Raises:
        ValidationError: Where the answer itself would make a bill of such a row.
    """
    if answered is not None:
        save_answer(txn.template, answered)
    if held is None:
        return None
    refusal = move_refusal(txn, held, target_period.start_date)
    return None if refusal is None else _error_transaction_response(txn.id, refusal)


def _edit_its_item(txn: Transaction, ends: _WhereItEnds) -> None:
    """Write what a save states of placed *txn*'s own item, and bring its rows into line.

    Act 3 of :func:`_apply_field_updates`, for a row that stays in its item.  One act for a
    name, a category and a flag, so the item's counter advances once.

    **A category typed is the row's own whatever its item's rows take.**  A paid purchase of a
    repeating item keeps the one it was paid under when the item is filed under another, and
    typing the item's there changes nothing of the item.

    Args:
        txn: The row being edited.
        ends: Where the save leaves it.
    """
    fields = ends.item if ends.row is None else {**ends.item, **ends.row.typed}
    if not fields:
        return
    definition_edit.apply_fields(txn.template, fields)
    definition_edit.propagate_to_unruled_rows(
        txn.template, refiled="category_id" in fields,
    )
    txn.category_id = fields.get("category_id", txn.category_id)


def _apply_field_updates(
    txn, data, *, amount_authored, period_changed, target_period,
):
    """Write the submitted fields onto *txn*, refusing what may not be written.

    The FIELD half of :func:`_apply_regular_update`, extracted so the handler
    keeps one exit per concern rather than growing a branch per rule.  SEVEN
    acts, numbered 0 to 6, and the order is load-bearing.  **This enumeration
    once said "three" and listed three while the body performed four** (found
    by X-au-j's adversarial review, in the one helper whose whole discipline
    is that its order matters), so every act is numbered below.

    0. **The reads the later acts need, made BEFORE the loop.**  The item's own
       may lazy-load it, and a load after the
       loop autoflushes the moved period with the flag still False (act 4);
       the day the row is due is read while the foreign key still names the
       paycheck it leaves, which a row nobody gave a day takes its day from;
       and whether a card counts this row from its date, by the flag the save
       leaves it with (**ruling#2976**).  **The date the card was drawn with
       is dropped first** (:func:`~app.routes._authored_figure
       .keep_only_a_typed_due_date`): its box posts on every save.  For a
       one-time item's row the ITEM fields (:data:`_ITEM_FIELDS`) are taken out of
       ``data`` here, so the row loop never
       writes a definition's field onto the row, and for any row no schedule wrote
       so are the name and category, which say what row it goes in
       (:func:`_take_the_row_asked_for`, step#6532).  Its answer for money left over is
       taken out beside them (:func:`_take_the_answer`, step#6530), all of which say where
       the save leaves the row (:class:`_WhereItEnds`), and whether a move
       takes an envelope holding purchases or carried money is read here, before
       it.  What the
       save chose for this paycheck alone is taken out too, on any row
       (:func:`~app.routes._authored_figure.take_a_pick`).  **Last, once no refusal of
       act 0 stands**: what a one-time expense says of Unplanned money, picked on the
       card or set again by a move, from the paycheck it leaves
       (:func:`_state_what_it_says_of_unplanned`, step#6129).
    1. the ``setattr`` loop over the ROW's fields.  ``status_id`` and
       ``settled_on`` are BOTH excluded and routed through the status verb
       instead: a bare ``setattr`` would assign the column but skip the
       transition check, the settle-day stamp/clear, and the
       status-relationship expire that ``status_seam.apply_status_change``
       owns -- and ``settled_on`` is no column of the row, so the day would be
       lost: the seam is its single door (finding **N-185**).  A placed row's
       ``due_date``
       is excluded too: act 2 writes it.
    2. **A placed row's DATE, through the one writer**
       (``one_off.state_dates``).  The date is the
       owner's typed one, else what the row holds; a period move keeps the
       day somebody gave, and a row with none, or whose box was emptied
       (step#6885), follows its paycheck
       (``one_off.dates_after_move``), but on a card by
       **ruling#2976**.  **Its refusals are asked at the end of act 0**
       (:func:`_refuse_where_it_lands`): a row its name asks for that cannot take it, a day
       a card already counts from, and money
       set aside put beside an open amount of its item's
       (``one_off.meets_an_open_pot_in``).  Before act 3, whose
       propagation states the row again at its date.  **Then the item's answer for
       money left over** (``leftover_setting_service.save_answer``), here
       because it asks which paychecks the item has rows in, so the row must
       be where the save leaves it, and before the item's fields, so
       the item's counter advances once.  It dates again each row it turns from
       an envelope into a bill or back, this one too unless the save typed its day
       or moved it.  It raises where the answer would make a bill of a row holding
       purchases or carried money, and a move that would is refused beside it
       (``move_refusal``, finding#6570), for a repeating row too.
    3. **The row's item.**  **A name or category that puts the row in another**
       (:func:`~app.services.purchase_row.put_in`, step#6532) takes that row alone out of
       its item and into the one of that name, found or made, and changes nothing else of
       either.  Otherwise it stays in its own, and **the DEFINITION's fields**
       (:func:`_edit_its_item`, rulings **R-BAL23** / **R-BAL36**) are applied to
       ``txn.template``: its flags, and the name and category typed on its only row, which
       reach every row of
       the definition, paid, cancelled and overridden ones too (step#6229), each keeping
       its amount.
       The flags need no propagation: the row reads them off its definition.  **Here, BEFORE the
       status arm, because the settings govern the settle**: a save that picks
       "Unpaid until paid" beside Status = Paid settles the row on
       its own figure, which needs the definition's
       answer written first.  A PATCH that REVERTS a finalised placed row and
       re-categorises it in one request -- the "revert and correct" edit
       ``state_machine.edit_is_locked`` admits; the card disabled
       the select on a locked row, any HTTP client posts the pair -- met the
       other side of that order until plan step ``balance:X-bi-7c``: the
       propagation ran while the row was still locked and skipped it, so
       the definition took the category and the row kept the old one, and
       the next settle posted to it.  Found by 7b-2's adversarial review and
       left as crafted-only; the suite's own posting-lifecycle cases posted
       the pair once their rows became placed, and the handler now applies a
       lock-lifting transition before this step (*unlock, edit, lock*,
       ruling **R-BAL58**; it reconciled the ledger after it too until
       task#3097), so the propagation finds the row projected.
    4. **The figure typed, and ``is_override``.**  The figure is the row's OWN
       (``amount_ownership.state_own_amount``).  A schedule's bill is released by it from
       the price it read (X-au-c2b, X-au-k); any other row owned its amount already, and
       nothing of its item or of another purchase changes (step#6532).  The flag sits
       with the field writes and ABOVE both the
       refusal below and the status work: act 5 FLUSHES, so a flag written
       after it is written after the UPDATE it belongs in.
       **The flag says ONE thing
       since plan step X-au-h: this row is the OWNER's, not the rule's** --
       so a figure or a move makes it ONLY where a schedule wrote the row
       (**R-BAL28**'s stated end): no pass reads any other, and a flag there
       would only hide the row from the propagation of act 3.  Both
       acts were presence tests before -- the amount's is finding **N-248**,
       and the period's had the identical shape, because the popover renders
       a period dropdown on every row and posts it whether or not it was
       touched; ``period_changed`` is computed by the caller BEFORE the loop
       rewrites ``pay_period_id``.
    5. the derived-amount refusal, asked of the row as the save leaves it.  **It reads
       a LAZY relationship and therefore autoflushes**, which is why this
       whole helper is called from inside the caller's exception net rather
       than above it.
    6. **The owner's choice for this paycheck's money left over**
       (:func:`~app.services.paycheck_leftover_service.choose_for_the_paycheck`,
       step#6530).  Last, because it asks what the row is in the paycheck the
       save leaves it in, and its question flushes: the row's flag (act 4) must
       be written by then.  It raises where that paycheck offers no choice.

    **The refusal is ruling R-FF's**, the same sentence the reconcile panel
    already obeys ("a tick is correctable exactly when the settle verb takes its
    MANUAL branch"), applied to the second door that offers an amount box.  An
    envelope carrying purchases settles at ``sum(entries)``, so a figure typed
    beside it is not a correction the app can honour: it would be written here,
    overwritten by the settle, and never mentioned.  The popover no longer
    renders the input for such a row (``amount_correctable``), so this is the
    crafted-request and stale-form backstop.  Only a REAL figure is refused: an
    empty box loads as an explicit ``None`` (the field is ``allow_none``), which
    states no amount at all.  **The "Paid from" account takes the same
    refusal on the same row** (plan step ``credit_card:CC-5-3``): such a row
    records its money as its purchases, each on its own account, so there is
    no ONE payment to book elsewhere -- the settle verb's entries branch would
    ignore the tender as it ignores the figure, and the popover renders no
    picker for the row (the same ``amount_correctable`` gate).  **An UNTOUCHED
    picker is no choice, so it is let through** (step#5160): the popover is not
    redrawn when a purchase is added in it, so its Save and its Paid still post
    the account it was drawn with, and refusing that echo refused every press
    on the open card.  The echo is the tender the row records
    (``status_seam.tender_account_id_of``, what the picker is preselected from),
    which both arms of the status verb drop.

    A refused call has already staged the ``setattr`` loop's mutations;
    ``_error_transaction_response`` rolls them back, exactly as the settle-day
    refusal in the caller already relies on.

    Args:
        txn: The Transaction being edited.
        data: The schema-loaded PATCH payload, with the rendered-figure
            companion already removed by the caller.  A placed row's item
            fields are REMOVED from it here (act 0).
        amount_authored: Whether a HUMAN typed the ``estimated_amount`` this
            payload carries (ruling **R-JR**), so whether the row takes the figure.
        period_changed: Whether this payload MOVES the row to another period.
            Passed in because the caller computes it before the loop below
            rewrites ``pay_period_id``, at which point it can no longer be
            asked.
        target_period: The paycheck the row moves to, as the owner's
            calendar derived it for the FK probe, or ``None`` when the
            payload names none.  Never ``None`` when *period_changed*.

    Returns:
        A designed 400 response tuple, or ``None`` when every field was
        written.
    """
    # Act 0.
    keep_only_a_typed_due_date(data)
    chosen = take_a_pick(data, PAYCHECK_ANSWER_KEY)
    placed = txn.is_placed
    ends = _WhereItEnds.read(
        txn,
        moves_to=target_period if period_changed else None,
        row=_take_the_row_asked_for(txn, data) if placed else None,
        item=(
            {} if txn.template.recurs
            else {field: data.pop(field) for field in _ITEM_FIELDS if field in data}
        ),
        answered=(
            None if txn.template.recurs
            else _take_the_answer(txn, data, target_period, moves=period_changed)
        ),
    )
    held = (
        what_only_an_envelope_holds(txn)
        if period_changed and txn.tracks_purchases and not ends.leaves_its_item
        else None
    )
    if period_changed and not placed:
        _re_date_a_repeating_row(txn, data, target_period)
    left = _dates_left(txn, data, ends) if placed else None
    refused = (
        None if left is None
        else _refuse_where_it_lands(txn, data, left, ends, chosen)
    )
    if refused is not None:
        return refused
    saved = ends.saved_with(txn, left) if ends.leaves_its_item else None
    if placed:
        _state_what_it_says_of_unplanned(txn, data, ends.moves_to)

    # Act 1.
    _write_the_rows_fields(txn, data, placed=placed)

    # Act 2.
    if left is not None:
        state_dates(txn, left)
    refused = _save_the_answer(
        txn, None if ends.leaves_its_item else ends.answered,
        held=held, target_period=target_period,
    )
    if refused is not None:
        return refused

    # Act 3.
    if saved is not None:
        put_in(txn, ends.row, saved)
    else:
        _edit_its_item(txn, ends)

    # Act 4.  The value is never ``None`` here: ``estimated_amount`` is not
    # ``allow_none`` on any of the transaction schemas, so
    # ``_normalize_empty_inputs`` DROPS an empty box rather than loading it
    # as an explicit nothing.  **Gated on AUTHORSHIP rather than on the
    # field's PRESENCE since plan step X-au-h** (ruling **R-JR**): the
    # popover renders this box on every correctable row and an HTML form
    # posts every input it renders, so presence was true of a notes-only
    # save -- which took ownership of a figure nobody chose (finding
    # **N-248**).
    if amount_authored:
        state_own_amount(txn, data["estimated_amount"])
    if not placed and (amount_authored or period_changed):
        txn.is_override = True

    # Act 5.
    refused = _refuse_what_the_purchases_answer(txn, data)

    # Act 6.
    if refused is None and chosen is not None:
        choose_for_the_paycheck(txn, chosen)
    return refused
