"""
Shekel Budget App -- The true-up form's DIFFERENCE preview

Ruling **R-EU** (plan step X-f2-a): the balance editor names what the
account's RECORDS produce for the day the form is about, what the user typed,
and the gap between them, BEFORE Save.

**Why it is not in :mod:`app.routes.accounts.anchor`.**  It was, and the
subject boundary was always there to cut along: ``anchor`` owns the WRITE DOOR
for a balance assertion -- form validation, the mutation, the rendered
refusals -- while everything here is a read-only PREVIEW of a save that has
not happened.  It writes nothing, it answers a GET, and its whole output is a
comparison.  The same cut :mod:`app.routes.accounts.reconcile` made one step
earlier, along the same seam.

**What forced the cut now is the 1000-line module ceiling**, which plan step
X-f2-b's acknowledgement re-key pushed ``anchor`` past (1023).  Findings
**N-152**, **N-156** and **N-201** record the same ceiling on three SERVICE
modules and rule the same answer -- a split, never another round of shaving
prose off a measured claim.  X-f2-a's own commit predicted this one: its
difference-preview family is what took ``anchor`` from 916 to the ceiling in
the first place.

The bodies are unchanged.  ``LOAN_ANCHOR_REFUSAL`` is imported rather than
copied -- the one sentence for "a loan's balance is not a cash anchor" (ruling
D4 / step A1, finding B-15), and a message with readers in two modules is part
of the interface, finding **N-33**'s shape stated rather than fenced by
convention.  It is read from :mod:`app.routes.accounts._door_meaning`, not from
``anchor``, by ruling **R-CC78**: importing ``anchor`` here closed a loop once
``anchor`` imported the cash page's draw, through ``detail`` and
``outstanding`` back to this module.  Plan step
credit_card:CC-5-5b's stale-form rule (ruling R-CC61) is not in ``anchor``: the
save, this preview and the books-opening POST all read it from
:mod:`app.routes.accounts._door_meaning`, one predicate with a sentence for
each surface.

The KIND TEST is not imported, and that is this step's review talking.  The
cut first promoted ``anchor._is_amortizing`` to public so both modules could
share it; that helper was ``classify_account(account) is AMORTIZING`` spelled a
second time, including its ``account_type is None`` case, so the cut was
widening a duplicate's visibility instead of deleting it.  Both modules ask the
shipped classifier now, which is the same door ``records_balance_at`` already
dispatches on.

Every URL, decorator, ownership check and template contract is preserved; the
blueprint and endpoint names are unchanged, so no ``url_for`` call site moved.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import render_template, request
from flask_login import current_user

from app.db_transaction import write_transaction
from app.exceptions import ValidationError
from app.models.account import Account
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._door_meaning import door_meaning_preview_refusal
from app.routes.accounts._door_meaning import LOAN_ANCHOR_REFUSAL
from app.routes.accounts._payment_questions import questions_drawn, submitted_answers
from app.services import (
    anchor_service,
    balance_at,
    cash_anchor_service,
    liability_sign,
    transfer_service,
)
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
    is_revolving,
    typed_balance_sets_it,
)
from app.utils.account_validation import _anchor_schema
from app.utils.auth_helpers import get_or_404, require_owner

#: What the difference preview says when the date box holds something that is
#: not a day.  Its own sentence rather than the schema's, which names the FIELD
#: (``observed_on``) the user has never seen -- the form labels that box
#: "Balance as of".
_UNREADABLE_DAY = "Enter a date to compare this balance against."


@dataclass(frozen=True)
class _Previewed:
    """What the form, or the window over it, holds as the preview is asked for.

    Attributes:
        recorded: The figure in the balance box, or ``None`` where it does not parse yet.
        observed_on: The day in the date box, or ``None`` where it is blank.
        asked_owed: What the form says its box asked (plan step
            credit_card:CC-5-5b, ruling R-CC61) -- read by the same schema the
            save reads it by.
        answers: What the window has been told of each payment so far, by transfer id;
            ``None`` where the form asks (ruling#6697).
        drawn: The payments the window asks about, by transfer id; none where the form
            asks.
    """

    recorded: Decimal | None
    observed_on: date | None
    asked_owed: bool
    answers: dict[int, transfer_service.PaymentAnswer] | None
    drawn: frozenset[int]


def _preview_submission() -> _Previewed | None:
    """Parse the editor's two boxes LENIENTLY, through the write door's schema.

    The preview fires while the user is still typing, so it must answer a
    half-finished form rather than refuse one -- and it must nonetheless read
    both boxes by exactly the rules ``true_up`` will apply, or it would preview
    a figure the save then rejects.  Sharing ``_anchor_schema`` is what makes
    that structural rather than a claim: the cent quantization
    (``fields.Decimal(places=2)``) and the empty-string normalizer that lets a
    cleared date box mean "today" are the SAME code both paths run.  The whole
    query string is handed in, exactly as ``true_up`` hands in the whole form:
    ``BaseSchema.Meta.unknown = EXCLUDE`` drops what the schema does not
    declare, so a hand-kept list of field names here would be a SECOND copy of
    the schema's own -- able to drift in one direction only, which is the shape
    this step exists to remove.

    Two leniencies, each for a state ordinary typing produces:

    * **A balance box that does not parse yet** -- mid-keystroke, or cleared --
      is ``None`` rather than an error.  ``partial=`` is what expresses that:
      the field is ``required=True`` for the save, and asking the schema to
      relax exactly that one requirement is narrower than a second parser.
    * **A blank date box** is ``None``, which the caller resolves to the user's
      today through the same :func:`~app.services.anchor_service.resolve_observation_day`
      the write door uses (ruling R-ER).  The default is NOT applied here: a
      route that invented the day would be the second answer to "when is an
      assertion dated" that ruling deleted.

    An UNPARSEABLE DATE is the one thing that is refused rather than defaulted,
    and the difference matters: blank means "now", while ``2026-13-40`` means
    the user is mid-edit on a day that is not a day, and silently previewing
    today's figure under a date box showing something else would caption a
    figure with the wrong day -- this arc's own root defect, rendered.

    Returns:
        The :class:`_Previewed`, or ``None`` where the DATE box holds something
        unparseable.
    """
    raw = dict(request.args)
    errors = _anchor_schema.validate(raw)
    if "observed_on" in errors:
        # Not ``flatten_schema_errors``: that renders "observed_on: Not a valid
        # date." -- a schema FIELD NAME, under a box the user sees labelled
        # "Balance as of".  The editor's own rejection surface can afford the
        # field name because it re-renders the labelled input beside it; a
        # caption floating under the form cannot.
        return None

    # A balance that does not parse yet is no figure.  A mark that is not a
    # boolean is a forged form, and dropped: absent, ``asks_owed`` reads as "the
    # box asked for the balance", so on a liability the caller refuses it (ruling
    # R-CC61) rather than ``load`` raising a 500 from a GET.
    for field in errors:
        raw.pop(field, None)
    data = _anchor_schema.load(raw, partial=("anchor_balance",))
    balance = data.get("anchor_balance")
    return _Previewed(
        recorded=None if balance is None else Decimal(str(balance)),
        observed_on=data.get("observed_on"),
        asked_owed=data["asks_owed"],
        answers=submitted_answers(raw) if data["payments_shown"] else None,
        drawn=questions_drawn(raw),
    )


#: What a difference MEANS, as a name the template maps to copy rather than
#: re-deriving from the sign.  The verdict is decided in Python -- where it is
#: under test -- for the reason ``pace_pill`` / ``dti_badge`` take a computed
#: label rather than a number: a ``{% elif %}`` chain over a Decimal is a
#: SECOND statement of the sign convention, in the one language this project
#: forbids financial reasoning in.
DIFF_AGREES = "agrees"
DIFF_UNRECORDED_SPEND = "unrecorded_spend"
DIFF_UNACCOUNTED_MONEY = "unaccounted_money"

#: The same three names, handed to the partial so its branches compare against
#: THESE values rather than against re-typed literals.  A template literal and a
#: module constant are two spellings of one name that drift silently -- the
#: partial would simply stop matching and fall to its else arm, rendering the
#: wrong sentence with no error anywhere.
#:
#: **PUBLIC since plan step balance:X-f3c-3**, with :func:`difference_verdict`
#: beside it, because a second route module asks the same QUESTION OF A SIGN:
#: ``accounts.outstanding``'s card names what an account's latest declaration
#: says its books cannot explain, and "declared above the records" means money
#: unaccounted for on both surfaces.  A helper with consumers in two modules is
#: part of this module's interface -- finding **N-33**'s shape stated rather
#: than fenced by a convention nobody can enforce, exactly as
#: ``reconcile.panel_id`` says one module over.
#:
#: **On a credit card what is shared is the CLASSIFIER and never the figure.**  This
#: preview measures against :func:`~app.services.balance_at.records_balance_at`, there
#: the running balance just before the day's assertion, which contains every EARLIER
#: assertion's reset, while the card measures against the records alone.  The two differ
#: by the net of every prior correction, so **each surface writes its own sentences**.
#: On checking, where nothing resets, they are one figure
#: (``balance_at._outstanding.could_hold``, step#1226).
DIFF_VERDICT_NAMES = {
    "DIFF_AGREES": DIFF_AGREES,
    "DIFF_UNRECORDED_SPEND": DIFF_UNRECORDED_SPEND,
    "DIFF_UNACCOUNTED_MONEY": DIFF_UNACCOUNTED_MONEY,
}


def difference_verdict(difference: Decimal) -> str:
    """Return what *difference* MEANS, as one of the ``DIFF_*`` names.

    The sign convention is ``recorded - records``, so:

    * **negative** -- the bank holds LESS than the records account for: money
      left that was never recorded, or a payment that moved earlier than it was
      budgeted to.
    * **positive** -- the bank holds MORE: income not recorded, or a budgeted
      bill that never left.
    * **zero** -- the records agree with the statement, which is the outcome the
      user is aiming for and which reads as an empty state unless it is named.

    Args:
        difference: ``recorded - records``, cent-exact.

    Returns:
        One of :data:`DIFF_AGREES`, :data:`DIFF_UNRECORDED_SPEND`,
        :data:`DIFF_UNACCOUNTED_MONEY`.
    """
    if difference == 0:
        return DIFF_AGREES
    return (
        DIFF_UNRECORDED_SPEND if difference < 0 else DIFF_UNACCOUNTED_MONEY
    )


def _previewed_day(
    account: Account, form: _Previewed | None,
) -> tuple[anchor_service.ObservationDay | None, str | None]:
    """Return the day the preview is for, or why the save it previews would be refused.

    Args:
        account: The owned, attached :class:`Account` being previewed.
        form: What the form holds, or ``None`` where its date box is unreadable.

    Returns:
        ``(day, None)``, or ``(None, refusal)``.
    """
    if classify_account(account) is AccountProjectionKind.AMORTIZING:
        return None, LOAN_ANCHOR_REFUSAL
    if form is None:
        return None, _UNREADABLE_DAY
    # Ruling R-CC61: the box was rendered under the other meaning, so the save
    # this previews would be refused -- say so, in the preview's own words,
    # rather than price the figure under a meaning the box never showed.
    refusal = door_meaning_preview_refusal(account, form.asked_owed)
    if refusal is not None:
        return None, refusal
    try:
        return anchor_service.resolve_observation_day(
            current_user.id, form.observed_on,
        ), None
    except ValidationError as exc:
        return None, str(exc)


def _records_and_questions(
    account: Account, day: anchor_service.ObservationDay, typed: Decimal,
) -> tuple[balance_at.RecordsBalance | None, transfer_service.PaymentsAsked | None]:
    """Return what the balance typed is compared with, and what its save would ask.

    **A card's is the save itself, taken back**
    (:func:`app.services.cash_anchor_service.what_a_card_is_asked`): what it asks about a
    payment is read once the balance stands.  A render may write only in a
    :func:`~app.db_transaction.write_transaction`, so it runs in one, and leaves nothing.

    Args:
        account: The owned, attached account.
        day: The day the balance is typed for.
        typed: The held balance typed.

    Returns:
        The records, ``None`` for a modelled account, and the questions, ``None`` for any
        account but a card.
    """
    if not is_revolving(account):
        ctx = balance_at.BalanceContext.build(current_user.id)
        return balance_at.records_balance_at(account, ctx, day.civil_day), None
    with write_transaction():
        would = cash_anchor_service.what_a_card_is_asked(account, typed, day)
    return would.records, would.asked


def _waits(form: _Previewed, asked: tuple[transfer_service.PaymentAsked, ...]) -> dict:
    """Return what the comparison says while a payment is still to be told of.

    In the window an answer can lead to one more question, a payment the card works out
    (:meth:`app.services.transfer_service.PaymentsAsked.asks`), which its Save asks: then
    every question in front of him is answered, and saying that they wait would be wrong.

    Args:
        form: What the form, or the window over it, holds.
        asked: The payments the save asks about.

    Returns:
        ``waits_for``, how many of them only the save will ask about; ``asked_here``,
        whether the window he is in asks about them all; ``more``, whether the save asks
        after a window he has answered.
    """
    unasked = sum(payment.transfer_id not in form.drawn for payment in asked)
    return {
        "waits_for": unasked, "asked_here": unasked == 0,
        "more": form.answers is not None,
    }


def _anchor_difference_context(account: Account) -> dict:
    """Assemble the difference preview's context for one account.

    Ruling **R-EU**: the form shows what the account's RECORDS produce for the
    day it names, what the user typed, and the gap -- before Save.

    **The figure is ``balance_at.records_balance_at``, not the account's current
    balance.**  On a credit card a typed balance RESETS what is owed, so "what the app
    reports for that day" becomes the figure typed the moment one is, and a difference
    measured against it is zero by construction.  On checking the balance is the records,
    but what is typed is SECU's available balance, which leaves out the purchases it has
    not posted, so the figure takes those off (step#1226's Decision).

    Five states, each a real one:

    * **a refusal** -- an amortizing loan (a raced kind change; see
      :func:`_anchor_kind_refusal`), or a day that cannot be asserted.
      Previewing a save guaranteed to be refused is the dead-end affordance
      ruling R-ET's corollary deletes, so the region says why instead.
    * **a MODELLED account** -- ``records_balance_at`` answers ``None``, because
      an HYSA accruing interest or a Property appreciating is not being
      reconciled against a bank statement (see that function for the scope
      argument and finding **N-213**).  The region renders empty rather than
      captioning a model-vs-market gap as untracked spend.
    * **a card with a payment still to be asked about** (**ruling#6697**).  The
      records come to one figure if the balance holds it and another if not, so
      the comparison waits, and says so.  In the window that asks, it is drawn
      once each payment is answered, each Yes counted in
      (:func:`app.services.transfer_service.counted_in`).
    * **a reconciliation** -- the ordinary state.
    * **nothing typed yet** -- the balance box holds nothing parseable, so there
      is no comparison to draw.

    **What it deliberately does NOT do is preview the form's PREFILL.**  The
    editor opens with the governing balance already in the box (ruling R-EE's
    one-click habit), so a preview fired on form-open would compare a figure the
    user has not entered against the records and caption the gap as the app's
    fault -- reproduced by an adversarial review: a settled, fully posted
    ``$150.00`` expense rendered as "money Shekel has not accounted for", and
    pressing Enter on that prefill drops the ``$150.00`` out of the projection.
    The region is therefore mounted EMPTY and fills on the first real edit; see
    ``grid/_anchor_edit.html`` for the trigger set that expresses it.

    Args:
        account: The owned, attached :class:`Account` being previewed.

    Returns:
        The template context: ``refusal`` (str or ``None``), and when there is a
        comparison to draw, ``observed_on`` / ``records`` / ``recorded`` /
        ``difference`` / ``verdict`` / ``only_checks`` / ``owes`` / ``on_top`` /
        ``not_posted``.  ``difference`` is ``None`` whenever there is nothing to
        compare, ``on_top`` whenever nothing counts on top of the balance typed
        (ruling#5060), and ``not_posted`` whenever no purchase was taken off the
        records, an amount spent, positive.  ``waits_for`` is how many payments the
        comparison waits to be told of, present only where it does, with
        ``asked_here`` and ``more`` (:func:`_waits`).  The figures are
        in the DOOR's language (the amount owed, for a liability; plan step
        credit_card:CC-5-5b) and ``verdict`` is decided on the HELD difference,
        so it means the same thing on every account.
    """
    form = _preview_submission()
    day, refusal = _previewed_day(account, form)
    empty = {"refusal": refusal, "difference": None}
    if day is None or form.recorded is None:
        return empty

    # **The comparison is HELD and the three figures are the door's** (plan
    # step credit_card:CC-5-5b, ruling R-CC57).  A liability's box holds the
    # amount OWED, so it crosses to the held sign the records are in -- the
    # SAME crossing the save makes -- and the verdict reads the held difference
    # exactly as it always has: a card whose records owe $1,000.00, typed as
    # owing $1,200.00, is -1,200.00 - (-1,000.00) = -200.00, spend Shekel has
    # not recorded.  What renders crosses back, so the owner reads $1,000.00 /
    # $1,200.00 / $200.00 in the words they typed in.  An asset crosses
    # nothing both ways.
    acct_type = account.account_type
    typed = liability_sign.held_balance(acct_type, form.recorded)
    records, could_ask = _records_and_questions(account, day, typed)
    if records is None:
        return empty
    answers = form.answers or {}
    asked = () if could_ask is None else could_ask.asks(answers)
    counted = transfer_service.counted_in(asked, answers)
    if counted is None:
        return {**empty, **_waits(form, asked)}
    records_come_to = records.balance + counted
    difference = typed - records_come_to
    return {
        "refusal": None,
        "observed_on": day.civil_day,
        "records": liability_sign.shown_figure(acct_type, records_come_to),
        "recorded": form.recorded,
        "only_checks": not typed_balance_sets_it(account),
        "owes": liability_sign.asks_owed(acct_type),
        "difference": liability_sign.shown_figure(acct_type, difference),
        "verdict": difference_verdict(difference),
        # Said, because the records above leave these out: $305.00 typed with a
        # posted $55.00 purchase not ticked reads $55.00 "not recorded" when it is
        # recorded, and waiting for its tick.
        "on_top": None if records.on_top == 0
        else liability_sign.shown_figure(acct_type, records.on_top),
        "not_posted": None if records.not_posted == 0 else -records.not_posted,
    }


@accounts_bp.route(
    "/accounts/<int:account_id>/anchor-difference", methods=["GET"],
)
@require_owner
def anchor_difference(account_id):
    """HTMX partial: the true-up editor's recorded-vs-ledger difference.

    Ruling **R-EU** (plan step X-f2-a).  A GET because it STORES NOTHING: it
    reads the two boxes off the query string, asks what the account was worth on
    the day they name, and renders the comparison.  A card's is the save itself,
    taken back (:func:`_records_and_questions`).

    **It is fetched by the editor rather than rendered with it.**
    ``anchor_form`` is one click on the grid, per account, and today it costs
    two cheap reads (``cash_ledger.resolve_anchor`` and the schedule floor);
    :func:`~app.services.balance_at.records_balance_at` assembles the account's
    whole event stream, which is dashboard-sized work.  Keeping it out of the
    editor's own render leaves the primary control as fast as it is now.  That
    is the FIRST-PAINT trade; it does not make the total cheaper, and the honest
    claim is the narrow one.

    **The preview cannot go stale against its FORM**: the region re-fetches on
    every change to the form it lives in, and the response carries the day it
    was computed for, so a figure and its caption move together.  It CAN go
    stale against the ledger -- another tab's true-up, or the reconcile panel's
    own POST, both fire ``balanceChanged``, which this region deliberately does
    not listen for (re-folding on every balance event would cost a fold per
    event for a figure nobody is looking at unless the editor is open).
    """
    account = get_or_404(Account, account_id)
    if account is None:
        return "Account not found", 404
    return render_template(
        "accounts/_anchor_difference.html",
        **DIFF_VERDICT_NAMES,
        **_anchor_difference_context(account),
    )
