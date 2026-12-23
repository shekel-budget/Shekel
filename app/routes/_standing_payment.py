"""
Shekel Budget App -- The Loan's STANDING PAYMENT After a Door's Write

Three route-layer helpers around the loan's standing payment -- the oldest
active recurring transfer into a loan, whose ``starts_on`` is a stored
DERIVED value (ruling **R-R29**: an installment of the loan's, the cadence
anchor a month-unit rule cannot fire without):

* :func:`sync_loan_payment_start_or_refuse` -- the ONE entry helper every
  door where a definition can BECOME the standing payment, or where the
  contract's first installment can move, calls once its write is flushed
  (plan step R7d-g-2, ruling **R-R85**): loan setup, the loan-params edit,
  archive, unarchive, hard-delete and the transfer update door.  It brings
  the standing payment's start onto the contract and its generated rows
  along, and refuses the door whole where the re-derived start would pass a
  stop the owner authored.
* :func:`regenerate_or_refuse` -- the transfer update door's MAINTAIN pass with
  the one arm the shared chooser flow leaves to its callers, the transfer
  service's own refusal translated into a flash.
* :func:`maintain_or_refuse` -- the same pass and the same arm for a definition no
  edit changed: the entry helper's moved payment, and an unarchived transfer.

Split from :mod:`app.routes._loan_destination` at plan step R7d-g-2 the
moment the rows-follow arm landed there and pushed that module past
pylint's 1,000 lines: what a loan destination decides at the transfer form's
two DOORS is one subject, and what happens to the standing payment after ANY
door's write is another.  Route-layer module (leading underscore =
route-internal) rather than a service because the helpers ``flash`` and
redirect; ``CLAUDE.md::Architecture`` keeps services isolated from Flask.
Nothing here creates or mutates transfer shadow transactions directly: the
maintain pass reaches rows through ``transfer_service``, so the transfer
invariants are its guarantee.
"""
from collections.abc import Callable

from flask import Response, flash

from app.exceptions import (
    NotFoundError,
    ValidationError as ShekelValidationError,
)
from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.routes._recurrence_regenerate import (
    PreEditTemplateState,
    regenerate_or_conflict_chooser,
    regenerate_unedited,
)
from app.routes._redirect_target import RedirectTarget
from app.routes._transfer_creation_helpers import TRANSFER_TEMPLATE_KIND
from app.services import loan_recurrence_sync
from app.services.generation_schedule import TakesEffect
from app.services.line_places import DefinitionLine


def sync_loan_payment_start_or_refuse(
    account_id: int, *, redirect: RedirectTarget, rows_follow: bool = True,
    before: DefinitionLine | None = None,
) -> Response | None:
    """Bring *account_id*'s standing payment's start onto its contract, or refuse.

    **The ONE entry helper every door where a definition can BECOME a loan's
    standing payment calls after its write is flushed** (plan step R7d-g-2,
    ruling **R-R85**; it began life as ``routes/loan/params.py``'s private
    at plan step R7d-g-1).  Under ruling **R-R29** the standing payment's
    ``starts_on`` is a stored derived value, so every door that can change
    WHICH definition is standing, or WHAT the contract says, re-derives it:

    * loan setup, where an account already holding a recurring transfer
      becomes a loan (ruling **R-R81**);
    * the loan-params edit, where ``payment_day`` moves the first
      installment;
    * archive and hard-delete, where the next-oldest transfer into the loan
      is PROMOTED;
    * unarchive, where the restored transfer is standing once more -- or
      newly, if it is older than the live payment, since the seam names the
      oldest active one;
    * the transfer update door, where the standing payment's cadence UNIT
      moves (every paycheck to monthly keeps a payday as the monthly day
      otherwise).

    Each door calls this with the loan the definition pays into, and the
    producer (:func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`)
    asks the seam who is standing NOW -- after the flush -- and writes for
    that one definition, idempotently: a door where nothing moved costs a
    lookup and writes nothing.  That is what closes plan ledger row **D35**'s
    residue: the contract is complete at every door rather than healed at
    the next params edit.  Rejected (developer 2026-09-13): binding the
    restored rule at unarchive only where the loan holds no OTHER active
    payment, which leaves the older-unarchived-beside-a-live-payment case
    with the seam naming a standing payment whose start is its owner's.

    **The moved definition's ROWS follow its rule** (developer 2026-09-13,
    after this leaf's adversarial review).  A rule whose start moved names
    different occurrences; rows left on the old ones are a second home for
    one derived fact, and at the unarchive door they were worse than stale:
    the restored rows sat on the owner's old dates while the plain
    fill-forward wrote the contract's beside them, two debits a month.  So
    where the producer reports a move, the transfer MAINTAIN pass runs for
    that definition from today (ruling **R-R19**'s pass, the update door's
    own: rows the rule still names are kept, missing ones created, rows it
    no longer names retired unless they carry the owner's records, which are
    retained and flashed).  No amount changes here, so nothing is asked
    (:func:`maintain_or_refuse`).  The transfer update door and the unarchive door pass
    ``rows_follow=False``: each runs that pass itself for the definition in
    hand afterwards -- the update door for the edited one, the only
    definition the sync can move there (the standing payment cannot move
    loans, R-R76; one moved INTO a loan is the edited one),
    and the unarchive door for the restored one whether or not it moved --
    and a second pass ahead of the update door's would flash a retained
    notice its chooser path then discards.

    **The one refusal.**  The stored closing bound is its owner's word
    (ruling **R-R82** honours one authored before the definition became the
    standing payment), and ``ck_recurrence_rules_valid_window`` refuses the
    pair a re-derived start moving past it would leave.  The producer
    refuses that pair before writing, naming the transfer; this rolls the
    door's pending write back, flashes the sentence and redirects, so the
    door is refused WHOLE rather than surfacing an ``IntegrityError`` from
    the flush.  The remedy is the owner's: archive that transfer, or set it
    up again without an end date.  The maintain pass's own refusals -- the
    transfer service's -- are translated the same way; a standing payment's
    rows start at the first installment or later, after origination by construction,
    so none is expected, and an unhandled one would be a 500 on a clean
    action.

    Args:
        account_id: The loan account the definition pays into, owner-checked
            by the route.  Any account may be passed: the producer returns
            before reading anything for one that is not a configured loan
            or holds no recurring transfer.
        redirect: Where a refusal sends the user.
        rows_follow: Whether a moved definition's rows are maintained here.
            ``True`` at every door but the transfer update door and the
            unarchive door, whose own passes follow.
        before: The transfer update door's edited line, as it stood before the
            save (:func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`).

    Returns:
        ``None`` when the start is in step (or nothing needed writing), else
        the refusal redirect with the pending write rolled back and the
        sentence flashed.
    """
    try:
        moved = loan_recurrence_sync.sync_loan_payment_start(
            account_id, before=before,
        )
    except ShekelValidationError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect.to_response()
    if moved is None or not rows_follow:
        return None
    return maintain_or_refuse(moved, redirect)


def maintain_or_refuse(
    template: TransferTemplate, redirect: RedirectTarget,
) -> Response | None:
    """Run the maintain pass for a transfer no edit changed, translating a service refusal.

    :func:`~app.routes._recurrence_regenerate.regenerate_unedited` over the transfer
    kind.

    Args:
        template: The transfer template as it stands, its writes flushed.
        redirect: Where a refusal sends the user.

    Returns:
        ``None`` when the pass ran through, or the refusal redirect
        (:func:`_translating_a_refusal`).
    """
    return _translating_a_refusal(
        lambda: regenerate_unedited(template, TRANSFER_TEMPLATE_KIND), redirect,
    )


def regenerate_or_refuse(
    template: TransferTemplate,
    before: PreEditTemplateState,
    takes_effect: TakesEffect,
    *,
    redirect: RedirectTarget,
    refuse: Callable[[], Response | None],
) -> Response | None:
    """Run the transfer maintain pass for *template*, translating a service refusal.

    :func:`~app.routes._recurrence_regenerate.regenerate_or_conflict_chooser`
    over the transfer kind, with the one arm that function leaves to its
    callers: the transfer service refuses a row it will not write and raises
    out of the pass.  The create path catches that at materialisation and
    rolls the pending create back
    (``transfers/_instances._rollback_and_refuse``); until plan step
    R7d-g-2 the update door did not, and this turns the refusal into the
    edit form's flash (developer 2026-09-13, after that leaf's adversarial
    review).

    **The refusal the update door reaches is a SOURCE the service models no
    transfer out of** (``transfer_service._validation.reject_unmodeled_source``):
    the door asks nothing of a source's kind, so an edit moving a recurring
    transfer's source onto a loan or a credit card meets the refusal here,
    where the pass moves a row's endpoints or creates one (measured at
    task#4235).  The service's other row refusal, a loan payment whose
    installment falls on or before its loan's origination (ruling **R-C**),
    is not reached through this pass for a configured loan: a recurring
    row's installment is its due date (``loan_loaders.installment_for``),
    a configured loan's books open on its origination (ruling#3954),
    and the walk drops every occurrence whose row would land on or before
    the books of an account it moves money in (ruling **R-PC85**), so it
    never writes such a row.  An every-paycheck rule's start typed the day
    after origination, whose first paycheck starts before it, now saves
    from the next paycheck instead (ruling#4233).

    Args:
        template: The transfer template whose rows follow its definition.
        before: The template's pre-edit state, as the chooser reads it.
        takes_effect: When the save does, which the pass is worked out from.
        redirect: Where a refusal sends the user.
        refuse: The update door's stranded-row refusal
            (:func:`~app.routes._recurrence_regenerate.regenerate_or_conflict_chooser`).

    Returns:
        The chooser response, a refusal redirect (rolled back, flashed), or
        ``None`` when the pass ran through.
    """
    return _translating_a_refusal(
        lambda: regenerate_or_conflict_chooser(
            template, before, takes_effect, TRANSFER_TEMPLATE_KIND,
            refuse=refuse,
        ),
        redirect,
    )


def _translating_a_refusal(
    pass_: Callable[[], Response | None], redirect: RedirectTarget,
) -> Response | None:
    """Run *pass_*, turning the transfer service's refusal of a row into a flash.

    Args:
        pass_: The maintain pass to run.
        redirect: Where a refusal sends the user.

    Returns:
        What *pass_* answers, or the refusal redirect with the door's pending write
        rolled back and the service's sentence flashed.
    """
    try:
        return pass_()
    except (NotFoundError, ShekelValidationError) as exc:
        db.session.rollback()
        flash(f"Could not update transfer: {exc}", "danger")
        return redirect.to_response()


__all__ = [
    "maintain_or_refuse",
    "regenerate_or_refuse",
    "sync_loan_payment_start_or_refuse",
]
