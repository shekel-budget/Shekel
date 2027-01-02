"""
Shekel Budget App -- The amount on a recurring definition's edit form, for both kinds

The recurring-transaction edit page and the recurring-transfer edit page each
show what the definition costs today, or say what works it out
(:func:`edit_form_amount`), each refuses a figure typed for an amount that is
worked out (:func:`refuse_a_typed_worked_out_amount`), each states the figure
typed (:func:`state_the_typed_amount`), and each says when a save
dropped a later entry of the amount history (:func:`say_which_later_entry_went`).
The two pages differ only in which model they look the definition up on, so the
four answers and their words live here rather than twice.

Route-layer module (leading underscore = route-internal) rather than a service
because it consumes Flask ``flash``; ``CLAUDE.md::Architecture`` keeps services
isolated from Flask globals.  The price itself, and the history beside it, are
:mod:`app.services.template_amount_service`'s.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import Response, flash

from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.routes._recurrence_regenerate import PreEditTemplateState
from app.routes._redirect_target import RedirectTarget
from app.services import template_amount_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import is_card_payment_definition
from app.services.definition_price import todays_price
from app.services.generation_schedule import TakesEffect
from app.services.line_start import price_those_taken_from
from app.services.one_off import amounts_planned_last
from app.utils.dates import display_today


@dataclass(frozen=True)
class _WorkedOutWords:
    """What the app says about one kind of definition whose amount is worked out.

    Attributes:
        source: The line the edit form shows in place of the Amount box,
            naming what works the amount out (ruling#2694).
        refusal: The flash for an edit that types an amount anyway.
    """

    source: str
    refusal: str


#: The words for a card's worked-out payment, the one transfer template that
#: does not own its amount and does not follow a loan.
_CARD_WORKS_IT_OUT = _WorkedOutWords(
    source="Your card works out this payment from what it owes.",
    refusal=(
        "Your card works out this payment from what it owes, so its amount "
        "cannot be typed here. To pay a different amount once, type over that "
        "payment on the grid."
    ),
)

#: The words for a tax return's item: a year's refund, or the tax owed (step#7648).
_TAXES_TAB_WORKS_IT_OUT = _WorkedOutWords(
    source="Your Taxes tab works out this amount.",
    refusal=(
        "Your Taxes tab works out this amount, so it cannot be typed here. If you "
        "know what one year really comes to, type over that one on the grid."
    ),
)

#: The words for each other kind of worked-out definition, keyed by its model.  A
#: transaction template that does not own its amount is a salary profile's; a
#: transfer template that does not is a loan payment in derive mode, or a
#: card's payment (:func:`_worked_out_words`;
#: ``template_amount_service.owns_its_amount``).
_WORKED_OUT_WORDS: dict[type, _WorkedOutWords] = {
    TransactionTemplate: _WorkedOutWords(
        source="Your salary profile works out this amount.",
        refusal=(
            "Your salary profile works out this amount, so it cannot be "
            "typed here. Change the salary profile to change it."
        ),
    ),
    TransferTemplate: _WorkedOutWords(
        source="This payment follows the loan.",
        refusal=(
            "This payment follows the loan, so its amount cannot be typed "
            "here. It changes when the loan's payment does."
        ),
    ),
}


def _worked_out_words(template) -> _WorkedOutWords:
    """Return what the app says about *template*'s worked-out amount.

    Args:
        template: A definition that does not own its amount.

    Returns:
        Its :class:`_WorkedOutWords`.
    """
    if is_card_payment_definition(template):
        return _CARD_WORKS_IT_OUT
    if template_amount_service.is_tax_return_template(template):
        return _TAXES_TAB_WORKS_IT_OUT
    return _WORKED_OUT_WORDS[type(template)]


@dataclass(frozen=True)
class EditFormAmount:
    """What a recurring definition's edit form shows for its amount.

    The ONE decision behind both edit forms' Amount row (plan step X-bp,
    ruling#2694, fixing finding#2689): a definition that owns its
    price shows the Amount box, and one whose amount is worked out shows a
    line naming where it comes from, with no box.  The box was shown for
    both until then, prefilled for a worked-out one from its stored copy --
    or, where it had once owned a price (a payment fixed before it tracked
    its loan, a paycheck whose salary profile was archived and brought
    back), from that dormant history -- and saving the page wrote the box
    into the copy the Recurring page and the savings page then counted.

    Attributes:
        today: What the definition costs today.  For a definition that owns
            its price, the Amount box's prefill: its history on the owner's
            day (``template_amount_service.amount_as_of`` at
            ``display_today()``), the STATED price, never a loan payment's
            standing extra added to it, because saving the box restates it.
            A one-time bill's item states none, so the box offers what its newest
            purchase was planned to cost
            (:func:`~app.services.one_off.amounts_planned_last`), and ``None``,
            an empty box, where none was planned to cost anything.  For a
            worked-out one, the figure its rows are priced at on the read
            pass's day, the Recurring page's
            (``definition_price.todays_price``).
        worked_out_by: ``None`` for a definition that owns its price;
            otherwise the line naming what works the amount out, shown with
            *today* in place of the box.
        next_on: For a tax return's item, the day of the refund, or tax owed, that
            *today* is: its next one, a different figure each year (step#7648).
            ``None`` with none to come, and for every other definition.
        is_worked_out: ``False`` where *today* is the ``$0.00`` of a tax year that
            cannot be worked out, which the form says in its place.
    """

    today: Decimal | None
    worked_out_by: str | None
    next_on: date | None = None
    is_worked_out: bool = True


def edit_form_amount(
    template, ctx: BalanceContext, today: date,
) -> EditFormAmount:
    """Return what *template*'s edit form shows for its amount.

    **Each branch reads the day its figure answers to, and they are two
    days.**  The Amount box is read on *today*, the owner's day: a save
    that leaves "Amount effective from" blank restates the box on that day
    (both update routes default the date to ``display_today()``), and the
    history panel beside the box names Current and Scheduled by it.  Read
    on any other day, a box the owner leaves alone restates a price nobody
    stated.  It was read on the read pass's day (``BalanceContext.build``'s
    default, the process clock's ``date.today()``) from plan step X-bp's
    task#2698 until task#2732: where the process day ran ahead of the
    owner's (CI at UTC+14, a process without the ``TZ`` pin), a price
    scheduled for the owner's tomorrow prefilled the box, and a plain
    rename restated it as of the owner's today, repricing today's rows.
    The worked-out line keeps the read pass, because its figure is the
    Recurring page's (ruling#2693), priced by the same pass.

    Args:
        template: The owner-checked transaction or transfer template.
        ctx: The form's read pass, which prices a worked-out definition.
        today: The owner's day, ``display_today()``, resolved once by the
            route for this box and the history panel beside it.

    Returns:
        The :class:`EditFormAmount`.

    Raises:
        AmountUnresolvable: A worked-out definition its rows' rule cannot
            price today, from :func:`~app.services.definition_price.todays_price`,
            exactly where the Recurring page would refuse it too.
    """
    if template_amount_service.states_no_price(template):
        return EditFormAmount(
            today=amounts_planned_last([template.id]).get(template.id),
            worked_out_by=None,
        )
    if template_amount_service.owns_its_amount(template):
        return EditFormAmount(
            today=template_amount_service.amount_as_of(template, today),
            worked_out_by=None,
        )
    # A set of one: the form prices the definition it edits (task#4236).
    price = todays_price([template], ctx)[template]
    return EditFormAmount(
        today=price.amount,
        worked_out_by=_worked_out_words(template).source,
        next_on=(
            price.next_row_on
            if template_amount_service.is_tax_return_template(template) else None
        ),
        is_worked_out=price.is_worked_out,
    )


def refuse_a_typed_worked_out_amount(
    template, data: dict, back: RedirectTarget,
) -> Response | None:
    """Refuse an edit that types an amount for a definition that works one out.

    The edit form shows no Amount box for such a definition
    (:func:`edit_form_amount`), so only a crafted or stale submission
    carries one.  Refused rather than ignored: dropping the figure and
    saving the rest would tell the owner their figure was taken when
    nothing prices from it.  And refused HERE, ahead of the write door:
    ``template_amount_service.set_amount`` raises ``ValueError`` for such a
    definition, which neither update route catches, so a figure reaching it
    would answer the owner with a server error.

    Args:
        template: The owner-checked template being edited.
        data: The validated payload; ``amount`` is the form's Amount box.
        back: Where the refusal sends the owner (the edit form).

    Returns:
        ``None`` when the payload states no amount or the definition owns
        its price; else the redirect, with the reason flashed.
    """
    if "amount" not in data or template_amount_service.owns_its_amount(template):
        return None
    flash(_worked_out_words(template).refusal, "danger")
    return back.to_response()


def takes_effect_on(data: dict) -> date:
    """Return the day the form's "Amount effective from" says, or today where it is blank.

    Args:
        data: The validated payload.

    Returns:
        The day.
    """
    return data.get("effective_from", display_today())


def state_the_typed_amount(
    template, data: dict, before: PreEditTemplateState,
) -> TakesEffect:
    """State the Amount box as the definition's price, and return when the save takes effect.

    Asked once the rule is written: an amount changed beside a schedule added, or beside how
    often it repeats, is the new schedule's
    (``template_amount_service.state_an_edits_amount``).  And before the
    edit's other fields are, where writing them can flush: the amount stated afterwards
    would be a second dirty write, and the optimistic-lock counter would move twice for
    one edit.

    **Where the save began a schedule's line, a bill already due costs the new amount if the
    day typed for it reaches back that far**
    (:func:`~app.services.line_start.price_those_taken_from`).  Never on another save: an old
    bill taken in by an earlier one keeps the price it was left with.  A schedule added
    begins one, and so does another rhythm, which the definition's next price series says.

    Args:
        template: The owner-checked template being edited, its rule rewritten.
        data: The validated payload; ``amount`` is the form's Amount box, absent from a
            partial update, which leaves the price alone, and ``effective_from`` its
            "Amount effective from", absent where it was left blank for today.
        before: The template's pre-edit state.

    Returns:
        The :class:`~app.services.generation_schedule.TakesEffect` the save's
        regeneration and its messages read.
    """
    effective_from = takes_effect_on(data)
    amount_from = None if "amount" not in data else (
        template_amount_service.state_an_edits_amount(
            template, data["amount"], effective_from,
            series_before=before.series_number,
            adds_a_schedule=not before.had_recurrence_rule,
        )
    )
    begins_a_line = (
        template.recurs and not before.had_recurrence_rule
    ) or template_amount_service.current_series(template) != before.series_number
    if begins_a_line and amount_from is not None:
        price_those_taken_from(template, effective_from)
    return TakesEffect(
        on=effective_from, amount_from=amount_from,
        account_from=data.get("effective_from"),
    )


#: Why a later entry of the amount history went, by whether the save changed how often it
#: repeats or gave it a schedule.  ``name``, ``price`` and ``since`` are the definition's and
#: the entry's.
_ALREADY_THAT_PRICE = (
    "'{name}' no longer lists {price} from {since}, because it is already {price} by "
    "then. If you change the earlier amount and still want this one, enter it again."
)
_WAS_THE_OLD_SCHEDULES = (
    "'{name}' no longer lists {price} from {since}, because that was the amount for how "
    "often it repeated before. If the new amount changes then too, enter it again."
)
_WAS_SET_BEFORE_THE_SCHEDULE = (
    "'{name}' no longer lists {price} from {since}, because you set that amount before you "
    "added this schedule. If the new amount changes then too, enter it again."
)


def say_which_later_entry_went(
    template, before: PreEditTemplateState, takes_effect: TakesEffect,
) -> None:
    """Flash each entry a saved edit dropped from the history AFTER the day it names.

    An entry that states the price already in effect before it is dropped as the
    write that made it so is saved
    (``template_amount_service._keep_only_changes``), and that can be one the
    owner typed on another day.  Worked: $100.00, $80.00 from Apr 1, $100.00
    from Jun 1.  $100.00 typed from Apr 1 takes April's entry back, which was
    asked, and June's goes with it, which was not.  An owner MOVING the $80.00
    to May then has to type June's again, and one CALLING IT OFF does not; the
    save is the same for both, so it says what went and leaves that to them.
    It is short because a flash leaves the page after five seconds; the rule
    itself stays in the help under the history (``_amount_macros.html``).

    A save drops at most one such entry: no entry repeated the price before it
    when the save began, so the one after a dropped entry still states a change.

    **An amount stated beside a change of how often it repeats drops them all**
    (step#5216's task#6205), and so does one stated beside a schedule added (task#6441):
    $1,300.00 a month from June says nothing of what a paycheck costs in June.  Each is
    named, for its own reason.

    Args:
        template: The definition, its edit committed.
        before: Its pre-edit state: its price history, and which series that was.
        takes_effect: When the save did.  An entry on the day its amount starts is the
            one the owner typed over, so it is not named, and a save that changed no
            amount dropped nothing.
    """
    if takes_effect.amount_from is None:
        return
    if template_amount_service.current_series(template) == before.series_number:
        words = _ALREADY_THAT_PRICE
    elif before.had_recurrence_rule:
        words = _WAS_THE_OLD_SCHEDULES
    else:
        words = _WAS_SET_BEFORE_THE_SCHEDULE
    kept = {day for day, _ in template_amount_service.series_image(template)}
    for day, amount in before.series:
        if day is not None and day > takes_effect.amount_from and day not in kept:
            flash(
                words.format(
                    name=template.name, price=f"${amount:,.2f}",
                    since=day.strftime("%b %-d, %Y"),
                ),
                "info",
            )


__all__ = [
    "EditFormAmount",
    "edit_form_amount",
    "refuse_a_typed_worked_out_amount",
    "say_which_later_entry_went",
    "state_the_typed_amount",
    "takes_effect_on",
]
