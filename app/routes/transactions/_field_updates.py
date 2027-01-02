"""The PATCH handler's FIELD-APPLICATION step.

**Split out of :mod:`.mutations` at plan step ``balance:X-bi-7a``**, whose
re-key of the override flip pushed that module to ``max-module-lines``; the
cut is the one X-au-j made for :mod:`._gates`, one step later in the same
handler: the gates run BEFORE this step, and what follows it
(``apply_requested_status`` and the commit) stays with the handler, as the
posting reconcile between them did until task#3097.

**Since plan step ``balance:X-bi-7b`` (leaf 7b-2) this step forks on the
row's SHAPE.**  A one-off is a rule-less definition plus its placed row
(ruling **R-BAL20**), and the grid popover is its whole lifecycle
(**R-BAL23**): the name, category and flags it posts are the DEFINITION's
and land there through the one act the template edit form calls
(:mod:`app.services.definition_edit`, ruling **R-BAL36**); a typed figure
corrects the definition's price IN PLACE and never detaches the row
(**R-BAL29**, **R-BAL37**); a period move keeps the day somebody gave the row, and
one given none follows its paycheck (step#6536), but on a card by whether the
bill was bought (**ruling#2976**); and a moved due date
carries ``occurs_on`` with it (**R-BAL25**).  A RECURRING
definition's row keeps every act it had: a typed figure or a period move
detaches it (OWN, ``is_override``), because that is a statement about one
occurrence among many; and on a card a move re-dates it by the one-time rule
(**ruling#2991**, ``repeating_row_move``), its occurrence staying.  Every
row names a definition (``Transaction.recurs`` says why), so the two shapes
are every row this door reaches.

Boundary discipline: this writes the loaded row from the request's
already-schema-loaded ``data``; it issues no query of its own beyond the
lazy loads the row's accessors make and the definition edit's own, and it
does not commit.
"""

from datetime import date

from app import ref_cache
from app.models.transaction import Transaction
from app.schemas.validation import (
    LEFTOVER_ANSWER_KEY,
    ONE_TIME_ANSWER_KEY,
    PAYCHECK_ANSWER_KEY,
)
from app.services import (
    definition_delete,
    definition_edit,
    status_seam,
    transaction_service,
)
from app.services.amount_ownership import state_own_amount
from app.services.card_today import today_on_a_card
from app.services.one_off import (
    PlacedDates,
    RowToMove,
    another_row_answers,
    dates_after_move,
    holds_a_row_in,
    restate_price,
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
from app.services.repeating_row_move import repeating_date_after_move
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

#: The PATCH fields that are a placed row's DEFINITION's (ruling **R-BAL23**):
#: what the item is called, what it is, and whether a companion sees it.
#: Taken out of the payload before the row loop for such a row and landed on
#: the definition through :func:`definition_edit.apply_fields`, so the row's
#: copies of the first two are written by the propagation that brings every row
#: of the definition into line, and the flag -- which the row reads off its
#: definition -- is written nowhere on the row at all.  What happens to money
#: left over is the item's too, and dated: :func:`_take_the_answer`.  DERIVED from
#: :data:`definition_edit.EDITABLE_FIELDS` rather than spelled beside it, so
#: a field this door pops is one that act ``apply_fields`` writes: the one it
#: leaves out is the type, which the popover does not offer.
_ITEM_FIELDS = definition_edit.EDITABLE_FIELDS - {"transaction_type_id"}


def _re_files_the_row(txn, data) -> bool:
    """Whether this PATCH moves a placed row to ANOTHER grid row.

    The budget grid groups a rule-less definition's rows by
    ``(category_id, name)`` (ruling **R-BAL34**), so a placed row renamed or
    re-categorised at the popover leaves the row it was drawn in -- which an
    in-place cell swap cannot express, exactly as a period move cannot.  The
    handler asks this BEFORE :func:`_apply_field_updates` lands the new
    values, and triggers ``gridRefresh`` when it answers ``True``.  Compared
    against the ROW's current values because those are the grid's key.

    Args:
        txn: The row being edited.
        data: The schema-loaded PATCH payload, before the field write.

    Returns:
        ``True`` for a placed row whose submitted name or category differs
        from what the grid currently files it under; ``False`` for every
        other row, whose grid row a PATCH does not move.
    """
    if not txn.is_placed:
        return False
    return (
        ("name" in data and data["name"] != txn.name)
        or ("category_id" in data and data["category_id"] != txn.category_id)
    )


def _take_the_item_fields(
    txn: Transaction, data: dict, *, rejoins: bool,
) -> dict:
    """Take a placed row's ITEM fields out of *data*, and return those it states.

    Act 0 of :func:`_apply_field_updates`.  **A category posted as the row
    already holds it states nothing about the item** (step#5160, step#6229).
    The popover preselects the ROW's category, and a row filed before its item
    was re-filed can hold another than the item's.  Paid, Credit or Save on that
    row then posts the category it was drawn with, and written to the item it
    put the item and its other rows back to the old one.  The category is the
    one item field that can differ so: a rename reaches every row, and the two
    flags are read off the item.

    *rejoins* is the save that prices the row by its item again (act 3 of
    :func:`_apply_field_updates`).  Act 4 then copies the item's category onto
    the row, so the item is given the one the row is drawn with, or the row
    would change category with no word.

    Args:
        txn: The placed row being edited, before any write.
        data: The PATCH payload; every :data:`_ITEM_FIELDS` key leaves it.
        rejoins: Whether act 3 restates the item's price from this row.

    Returns:
        The fields to write to the item, empty when the save states none.
    """
    item = {field: data.pop(field) for field in _ITEM_FIELDS if field in data}
    if not rejoins and item.get("category_id") == txn.category_id:
        item.pop("category_id", None)
    return item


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


def _dates_left(
    txn: Transaction, data: dict, *,
    moves_to: DerivedPeriod | None, answered: AnswerSave | None,
) -> PlacedDates:
    """Return the dates this save leaves placed *txn* with, read before any write.

    The date is the owner's typed one, else what the row holds.  A period move keeps
    or drops it by ``one_off.dates_after_move`` (**ruling#2976** on a card), and so
    does an emptied Due Date box, in the paycheck the save leaves the row in
    (``one_off.takes_the_day_back``, step#6885).

    Args:
        txn: The placed row being edited.
        data: The PATCH payload, its ``due_date`` one typed or taken back.
        moves_to: The paycheck it moves to; ``None`` when it stays in its own.
        answered: The answer for money left over this save states, if any.
    """
    if moves_to is None and not takes_the_day_back(txn, data):
        return PlacedDates(
            data.get("due_date", txn.stated_due_date), txn.on_card_from,
        )
    payday = txn.payday if moves_to is None else moves_to.start_date
    return dates_after_move(_row_to_date(txn, data, payday, answered), payday)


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
    emptied = _dates_left(txn, {"due_date": None}, moves_to=None, answered=None)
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


def _refuse_the_dates_left(
    txn: Transaction, data: dict, dates: PlacedDates, moves_to: DerivedPeriod | None,
):
    """The end of act 0 of :func:`_apply_field_updates`: dates a placed row may not hold.

    A day taken back that the row keeps all the same, being the day a card counts it
    from; then its item's other rows: the target paycheck
    (``one_off.holds_a_row_in``), and the day the row would be due, given or not
    (``one_off.another_row_answers``).  **Before the first write**: a row nobody gave a
    day is keyed on its paycheck, so with the new one written the question's own query
    would flush it into the index.

    Args:
        txn: The placed row being edited.
        data: The PATCH payload, its ``due_date`` one typed or taken back.
        dates: What the save leaves it with (:func:`_dates_left`).
        moves_to: The paycheck the row moves to; ``None`` when it does not.

    Returns:
        A designed 400 response tuple, or ``None`` when the row may hold them.
    """
    taken_back = takes_the_day_back(txn, data)
    if taken_back and dates.stated is not None:
        noun = "deposit" if txn.is_income else "bill"
        return _error_transaction_response(
            txn.id,
            f"This {noun}'s due date has come, so your card already counts it from "
            "that day and the date cannot be taken away. You can type a different "
            "day.",
        )
    if moves_to is not None and holds_a_row_in(
        txn.template_id, txn.scenario_id, moves_to.period_id,
        except_row_id=txn.id,
    ):
        return _error_transaction_response(
            txn.id,
            "That paycheck already holds this item's row, and an item "
            "holds one row per paycheck. Record into that row instead.",
        )
    due = dates.shown_in(
        txn.payday if moves_to is None else moves_to.start_date,
    )
    # The day GIVEN too, which is the occurrence the row answers: a payday typed over a
    # row already due that day takes it from another that answers it.
    if (due, dates.stated) != (txn.due_date, txn.stated_due_date) and another_row_answers(
        txn.template_id, txn.scenario_id, due, except_row_id=txn.id,
    ):
        return _error_transaction_response(
            txn.id,
            "Another row of this item is already due that day, so "
            "this one cannot be. Pick a different day.",
        )
    if taken_back and moves_to is None and holds_a_row_in(
        txn.template_id, txn.scenario_id, txn.pay_period_id,
        except_row_id=txn.id, undated=True,
    ):
        return _error_transaction_response(
            txn.id,
            "This paycheck already holds another row of this item with no due "
            "date, so this one needs a date of its own.",
        )
    return None


def _re_date_a_repeating_row(
    txn: Transaction, data: dict, target_period: DerivedPeriod,
) -> None:
    """Put the date a move leaves on a repeating row on a card into *data*.

    **ruling#2991**.  Into the payload for act 1 to write, because only a placed
    row's date carries ``occurs_on``.  Read at act 0, for the source paycheck.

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
    """Act 7 of :func:`_apply_field_updates`: refuse a figure or an account typed over purchases.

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


def _row_to_date(
    txn: Transaction, data: dict, payday: date, answered: AnswerSave | None,
) -> RowToMove:
    """Return a placed row as a move, or a day taken back, finds it, before any write.

    Args:
        txn: The placed row being dated.
        data: The PATCH payload, read for a ``due_date`` typed or taken back.
        payday: The first day of the paycheck the save leaves it in.
        answered: The answer for money left over this save states, if any: a card
            counts a bill's row from its date and an envelope's never, and the row
            is what its item says it is in the paycheck the save leaves it in.
    """
    return RowToMove(
        typed=data.get("due_date"),
        given=data.get("due_date", txn.stated_due_date),
        shown=txn.due_date,
        on_card_from=txn.on_card_from,
        card_today=today_on_a_card(
            txn.account,
            is_envelope=(
                txn.template.leftover_setting.is_envelope_on(payday)
                if answered is None
                else ref_cache.leftover_answer_is_pooled(answered.answer_id)
            ),
        ),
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


def _apply_field_updates(
    txn, data, *, amount_authored, period_changed, target_period,
):
    """Write the submitted fields onto *txn*, refusing what may not be written.

    The FIELD half of :func:`_apply_regular_update`, extracted so the handler
    keeps one exit per concern rather than growing a branch per rule.  NINE
    acts, numbered 0 to 8, and the order is load-bearing.  **This enumeration
    once said "three" and listed three while the body performed four** (found
    by X-au-j's adversarial review, in the one helper whose whole discipline
    is that its order matters), so every act is numbered below; leaf 7b-2 of
    ``X-bi-7b`` added the pop in act 0 and acts 2 and 4, and leaf 7b-3 split
    the figure act in two around act 4 (acts 3 and 5), each marked NEW.

    0. **The reads the later acts need, made BEFORE the loop.**  ``recurs``
       and ``is_placed`` may lazy-load the template, and a load after the
       loop autoflushes the moved period with the flag still False (act 5);
       the day the row is due is read while the foreign key still names the
       paycheck it leaves, which a row nobody gave a day takes its day from;
       and whether a card counts this row from its date, by the flag the save
       leaves it with (**ruling#2976**).  **The date the card was drawn with
       is dropped first** (:func:`~app.routes._authored_figure
       .keep_only_a_typed_due_date`): its box posts on every save.  NEW: for a
       placed row the ITEM fields (:data:`_ITEM_FIELDS`) are taken out of
       ``data`` here (:func:`_take_the_item_fields`), so the row loop never
       writes a definition's field onto the row (nor, until task#3097, did
       the handler's posting pre-filter see a ``category_id`` the propagation
       had already reconciled).  Its answer for money left over is taken out
       beside them (:func:`_take_the_answer`, step#6530), and whether a move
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
    2. **NEW -- a placed row's DATE, through the one writer**
       (``one_off.state_dates``, ruling **R-BAL25**: the row answers the day
       somebody gave it, so ``occurs_on`` moves with it).  The date is the
       owner's typed one, else what the row holds; a period move keeps the
       day somebody gave, and a row with none, or whose box was emptied
       (step#6885), follows its paycheck
       (``one_off.dates_after_move``), but on a card by
       **ruling#2976**.  **Its refusals are asked at the end of act 0**
       (:func:`_refuse_the_dates_left`), a day a card already counts from
       among them, and two of its siblings
       (leaf 7b-3, found by adversarial review at this door): a period move
       into a paycheck that already holds a row of the definition
       (``one_off.holds_a_row_in``, R-BAL24's one row per paycheck), and a
       day another row of the definition already takes
       (``one_off.another_row_answers``) -- each a designed 400 where the
       index alone gave a bare *Invalid reference*.  Before act 3 and act 4
       because both read the
       row's date -- the restate corrects the version it reads, and the
       propagation re-declares the row at it.  **Then the item's answer for
       money left over** (``leftover_setting_service.save_answer``), here
       because it asks which paychecks the item has rows in, so the row must
       be where the save leaves it, and before the item's price and fields, so
       the item's counter advances once.  It dates again each row it turns from
       an envelope into a bill or back, this one too unless the save typed its day
       or moved it.  It raises where the answer would make a bill of a row holding
       purchases or carried money, and a move that would is refused beside it
       (``move_refusal``, finding#6570), for a repeating row too.
    3. **NEW -- a placed row's typed figure, the ONLY-row half**
       (rulings **R-BAL21** / **R-BAL29**; the fork is **R-BAL43**'s):
       ``one_off.restate_price`` corrects the version the row's due date
       reads, in place, and declares the row priced by it with no flag --
       which is also what re-attaches a row the interim between leaves 7b-1
       and 7b-2 left OWN (**R-BAL37**).  BEFORE act 4, and an adversarial
       review of 7b-2 is why: the propagation there selects rows that are
       not overridden, so a residue row re-attached here is reached by it in
       the same request (its category follows); and the definition's amount
       and fields then flush together, so its optimistic-lock counter bumps
       once per edit rather than twice -- the same reason the template edit
       form states the amount BEFORE ``apply_fields``.
    4. **NEW -- the DEFINITION's fields** (:mod:`app.services.definition_edit`,
       rulings **R-BAL23** / **R-BAL36**): the item fields taken out at act 0
       are applied to ``txn.template`` -- a changed name reaches every row of
       the definition through the bulk rename -- and the rows it holds are
       brought into line, the row's own category and TEMPLATE ownership
       included (their postings were reconciled with them until
       task#3097).  The flags need no
       propagation: the row reads them off its definition.  **A changed
       category files EVERY row of the definition**, paid, cancelled and
       overridden ones too (step#6229), as a changed name reaches them.
       Changed is asked of THIS row (act 0 drops the one it already has):
       a paid row filed before the item was re-filed shows its own old
       category, and a save of its notes posts that back, which would have
       put the whole item under it.  **Here, BEFORE the
       status arm, because the settings govern the settle**: a save that picks
       "Unpaid until paid" beside Status = Paid settles the row on
       its own figure (act 6's own sentence), which needs the definition's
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
    5. **NEW -- the figure's OTHER half.**  A placed row whose definition
       holds ANOTHER row (a bank-born envelope's, one per paycheck) takes
       the figure as its OWN with the flag beside it, one occurrence among
       many (**R-BAL43**), exactly as a RECURRING row's typed figure makes
       that row its OWN through ``amount_ownership.state_own_amount``
       (shipped at X-au-c2b, restated at X-au-k: a hand-priced row OWNS its
       figure, so storing it RELEASES the relation that priced it, one act
       over one attribute).  **AFTER act 4**, and an adversarial review of 7b-3 is why: an
       OWN row is one the propagation skips, so a category typed beside the
       figure on a sibling's card reached the definition and every other
       row but not the row it was typed on.  A sibling that was ALREADY the
       owner's from an earlier figure is skipped by act 4 as any overridden
       row is -- the engine's rule, and reported at the leaf.
    6. ``is_override``, which sits with the field writes and ABOVE both the
       refusal below and the status work: act 7 FLUSHES, so a flag written
       after it is written after the UPDATE it belongs in -- which for a
       period move leaves the row inside the generation index's partial
       predicate (``is_override = FALSE``) while its period is already the
       new one.  **Plan step R17 narrowed what that can collide with but
       did not remove it**: the dated index is keyed
       ``(template, scenario, occurs_on)`` and a move of a RECURRING row
       does not touch ``occurs_on``, so a DATED row no longer collides with
       whatever the engine put in the target period; an UNDATED
       template-linked row is still keyed on its paycheck by
       ``idx_transactions_template_scenario_undated``, so there the ordering
       is exactly as load-bearing as it was.  (For a PLACED row act 4 has
       already flushed, and correctly: a move never flags such a row, and a
       figure flags it at act 5, before this.)  **The flag says ONE thing
       since plan step X-au-h: this row is the OWNER's, not the rule's** --
       and since leaf 7b-2 a MOVE makes it ONLY where the definition RECURS
       (**R-BAL28**'s stated end): a rule-less definition runs no pass to
       keep off the row, and a flag there would only hide the row from the
       propagation of act 4 and from a rule added later (**R-BAL25**).  Both
       acts were presence tests before -- the amount's is finding **N-248**,
       and the period's had the identical shape, because the popover renders
       a period dropdown on every row and posts it whether or not it was
       touched; ``period_changed`` is computed by the caller BEFORE the loop
       rewrites ``pay_period_id``.
    7. the derived-amount refusal, asked of the row as the save leaves it.  **It reads
       a LAZY relationship and therefore autoflushes**, which is why this
       whole helper is called from inside the caller's exception net rather
       than above it.
    8. **NEW -- the owner's choice for this paycheck's money left over**
       (:func:`~app.services.paycheck_leftover_service.choose_for_the_paycheck`,
       step#6530).  Last, because it asks what the row is in the paycheck the
       save leaves it in, and its question flushes: the row's flag (act 6) must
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
            payload carries (ruling **R-JR**).  Decides whether the row takes
            ownership of the figure (a recurring row) or its definition is
            restated (a placed row).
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
    recurs = txn.recurs
    placed = txn.is_placed
    only_row = placed and definition_delete.is_last_row_of_its_definition(txn)
    item = (
        _take_the_item_fields(txn, data, rejoins=amount_authored and only_row)
        if placed else {}
    )
    answered = (
        _take_the_answer(txn, data, target_period, moves=period_changed)
        if placed else None
    )
    held = (
        what_only_an_envelope_holds(txn)
        if period_changed and txn.tracks_purchases else None
    )
    moves_to = target_period if period_changed else None
    if recurs and period_changed:
        _re_date_a_repeating_row(txn, data, target_period)
    left = (
        _dates_left(txn, data, moves_to=moves_to, answered=answered)
        if placed else None
    )
    refused = (
        None if left is None else _refuse_the_dates_left(txn, data, left, moves_to)
    )
    if refused is not None:
        return refused
    if placed:
        _state_what_it_says_of_unplanned(txn, data, moves_to)

    # Act 1.
    _write_the_rows_fields(txn, data, placed=placed)

    # Act 2.
    if left is not None:
        state_dates(txn, left)
    refused = _save_the_answer(
        txn, answered, held=held, target_period=target_period,
    )
    if refused is not None:
        return refused

    # Act 3.  The value is never ``None`` here: ``estimated_amount`` is not
    # ``allow_none`` on any of the transaction schemas, so
    # ``_normalize_empty_inputs`` DROPS an empty box rather than loading it
    # as an explicit nothing.  **Gated on AUTHORSHIP rather than on the
    # field's PRESENCE since plan step X-au-h** (ruling **R-JR**): the
    # popover renders this box on every correctable row and an HTML form
    # posts every input it renders, so presence was true of a notes-only
    # save -- which took ownership of a figure nobody chose (finding
    # **N-248**).
    if amount_authored and only_row:
        restate_price(txn, data["estimated_amount"])

    # Act 4.
    if item:
        definition_edit.apply_fields(txn.template, item)
        definition_edit.propagate_to_unruled_rows(
            txn.template, refiled="category_id" in item,
        )

    # Act 5.
    if amount_authored and not only_row:
        state_own_amount(txn, data["estimated_amount"])
        if placed:
            txn.is_override = True

    # Act 6.
    if recurs and (amount_authored or period_changed):
        txn.is_override = True

    # Act 7.
    refused = _refuse_what_the_purchases_answer(txn, data)

    # Act 8.
    if refused is None and chosen is not None:
        choose_for_the_paycheck(txn, chosen)
    return refused
