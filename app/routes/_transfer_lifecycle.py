"""
Shekel Budget App -- A Recurring Transfer's ARCHIVE and UNARCHIVE, One Act Each

The acts that take a transfer definition out of the owner's active set, bring
it back, or delete it for good, each ONE function every door performing it
calls (task#3697, plan step ``credit_card:CC-6``):

* :func:`archive_transfer_definition` -- the transfer archive door, the
  transfer hard-delete's history arm, an account's archive, which takes a
  card's one payment with it, and the re-type of an archived account into a
  card, which archives the payment it just made.
* :func:`unarchive_transfer_definition` -- the transfer unarchive door, and an
  account's unarchive, which brings the card's payment back.
* :func:`destroy_transfer_definition` -- the transfer hard-delete's
  no-history arm, moved here beside the other two because the three share
  their ending: the loan's standing payment re-derived, then the commit.
  Its writes are :func:`remove_transfer_definition`, which an account's
  delete calls for a card's one payment (task#3754).

They lived in :mod:`app.routes.transfers.lifecycle` (the archive as its
private ``_archive`` since plan step R7d-g-2, the unarchive written out in
its door) until a card's own doors needed them: an account door that copied
either body would inherit its writes and none of its refusals.  Route-layer
module (leading underscore = route-internal) rather than a service, because
both acts answer a refusal as a flash and a redirect, as
:mod:`app.routes._standing_payment`, which they call, does; ``CLAUDE.md``
(Architecture) keeps services isolated from Flask.  Nothing here writes a
transfer row directly: every soft-delete and restore goes through
``transfer_service``.

**Each act takes the door's stale-race context and refuses through it**, its
redirect included, so a refusal returns the owner to the page they pressed.
**Each act ends with the door's commit**, under that same guard: every door
performing one commits straight after it, the door's own writes made before
the call riding in the same transaction, so the commit is part of the act
rather than six copies of it.  **The one door that writes AFTER an act is an
account's delete**, which deletes the card the payment's template keys onto:
the template's ``DELETE`` must flush before the card's, so that door calls
:func:`remove_transfer_definition`, the delete's writes, and commits once
its own are made.  The door owns its flash, made once the act has committed.
"""

from flask import Response, flash
from flask_login import current_user

from app.extensions import db
from app.models.account import Account
from app.models.ref import Status
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.routes._commit_helpers import (
    StaleConflictContext,
    commit_or_handle_stale,
    flush_or_handle_stale,
)
from app.routes._standing_payment import (
    maintain_or_refuse,
    sync_loan_payment_start_or_refuse,
)
from app.routes._unarchive_act import UnarchiveActs, unarchive_definition
from app.services import transfer_recurrence, transfer_service
from app.services.account_use import is_on_it_from_now
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import accounts_of, accounts_on
from app.utils.balance_predicates import is_projected_clause
from app.utils.dates import display_today

#: The refusal of an unarchive while an account the transfer moves money
#: between is archived (task#3697).  Formatted with the transfer's name,
#: its two accounts, the archived one(s), and the verb that agrees with them.
#: Until then the transfer door answered a 500 when a row was to come back
#: (``transfer_service.restore_transfer`` refuses one onto an archived
#: account, finding F-164, and nothing caught it) and, when none was, wrote
#: fresh rows onto the archived account, the state an account's own archive
#: refuses to leave behind.
UNARCHIVE_NEEDS_ITS_ACCOUNTS = (
    "Nothing was unarchived: '{transfer}' moves money from '{source}' to "
    "'{destination}', and {archived} {verb} archived. Unarchive {archived} "
    "first."
)

#: The same, of an account *transfer* was on before the ones it names now.
UNARCHIVE_NEEDS_ITS_EARLIER_ACCOUNTS = (
    "Nothing was unarchived: '{transfer}' still has transfers into or out of "
    "{archived}, which {verb} archived. Unarchive {archived} first."
)


def archive_transfer_definition(
    template: TransferTemplate, ctx: StaleConflictContext,
) -> int | Response:
    """Archive *template*: stop generation, retire its projected rows, promote the next.

    The one spelling of a transfer definition's archive (plan step R7d-g-2
    first made it one for the transfer doors' two arms; task#3697 for an
    account's archive too).  Three steps, in the one order they can run in:

    1. The day it is archived, FLUSHED under the stale guard: the
       version-pinned ``UPDATE`` lands here, with any write the door made
       before calling (an account's own ``is_active``), before the service's
       soft-deletes flush and before anything reads the active set.
    2. Every projected, non-deleted transfer of the template is
       soft-deleted THROUGH the transfer service, which every write of a
       transfer goes through (``CLAUDE.md``, Architecture).  Its
       two shadow transactions went with it (a three-level cascade: template
       archival -> transfer soft-delete -> shadow soft-delete) until plan
       step ``balance:X-bi-6-4d-2`` deleted the shadows.  None holds a
       payment to keep it: only a settled transfer does (step#6229).  Routed
       through the centralized ``is_projected_clause`` (D6-09 / MED-02)
       parameterised on ``Transfer`` so the rule "what does a Projected filter look like in
       SQL" is shared with the Transaction filter sites.
    3. The loan this template pays into, if it is one, has its standing
       payment re-derived (ruling **R-R85**): with this template out of the
       active set the next-oldest transfer into the loan is PROMOTED and its
       start becomes the contract's -- honouring a stop its owner authored
       (ruling **R-R82**), or refusing the archive whole where the derived
       start would pass that stop.  For any other destination, a card
       included, the producer reads nothing and writes nothing.

    Then the commit, under the same guard.

    Args:
        template: The owner-checked :class:`TransferTemplate` to archive,
            active.
        ctx: The door's stale-race context; a refusal redirects to its
            ``redirect``.

    Returns:
        The number of projected transfers retired, committed -- or a refusal
        :class:`Response` (the stale race, or the promotion's refusal) the
        caller returns verbatim, the session rolled back.
    """
    template.archive(display_today())
    stale = flush_or_handle_stale(ctx)
    if stale is not None:
        return stale

    transfers_to_delete = (
        db.session.query(Transfer)
        .filter(
            Transfer.transfer_template_id == template.id,
            is_projected_clause(Transfer),
            Transfer.is_deleted.is_(False),
        )
        .all()
    )
    for xfer in transfers_to_delete:
        transfer_service.delete_transfer(xfer.id, current_user.id, soft=True)

    refused = sync_loan_payment_start_or_refuse(
        template.newest_to_account_id, redirect=ctx.redirect,
    )
    if refused is not None:
        return refused
    conflict = commit_or_handle_stale(ctx)
    if conflict is not None:
        return conflict
    return len(transfers_to_delete)


def _archived_endpoint_refusal(
    template: TransferTemplate, ctx: StaleConflictContext,
) -> Response | None:
    """Refuse an unarchive while either account *template* names is archived.

    Asked before anything is written, as the account's own archive asks
    before it leaves an active transfer on an archived account.  The two
    accounts are read through the session, so an account its door has just
    set active (an account's unarchive bringing its card's payment back)
    reads active.

    Args:
        template: The archived :class:`TransferTemplate` to restore.
        ctx: The door's stale-race context, for its redirect.

    Returns:
        ``None`` when both accounts are active; otherwise the refusal
        redirect, the session rolled back so the door's pending write goes
        too, with :data:`UNARCHIVE_NEEDS_ITS_ACCOUNTS` flashed.
    """
    source = db.session.get(Account, template.newest_from_account_id)
    destination = db.session.get(Account, template.newest_to_account_id)
    archived = [
        account.name for account in (source, destination)
        if not account.is_active
    ]
    if not archived:
        return None
    sentence = UNARCHIVE_NEEDS_ITS_ACCOUNTS.format(
        transfer=template.name,
        source=source.name,
        destination=destination.name,
        archived=" and ".join(f"'{name}'" for name in archived),
        verb="is" if len(archived) == 1 else "are",
    )
    db.session.rollback()
    flash(sentence, "warning")
    return ctx.redirect.to_response()


def unarchive_transfer_definition(
    template: TransferTemplate, ctx: StaleConflictContext,
) -> tuple[int, str | None] | Response:
    """Unarchive *template*: restore the rows the archive hid, then maintain its rows.

    The one spelling of a transfer definition's unarchive (task#3697:
    the transfer door's body until then, now the account unarchive's too), over the
    act a bill's unarchive is too
    (:func:`~app.routes._unarchive_act.unarchive_definition`, task#6143).

    **Refused first while either account is archived**
    (:func:`_archived_endpoint_refusal`), or an account it was on earlier is and money
    would still move there (:func:`_restore_through_the_service`).  Then the transfers the
    archive hid come back, less any the books now drop.  Then --
    BEFORE anything generates from it -- it re-derives the standing payment
    of the loan it pays into (ruling **R-R85**): the restored definition is
    that payment once more, or newly if it is older than the live one, and
    its start is the contract's from this moment.  A stop its owner authored
    earlier is honoured (ruling **R-R82**); a start that would pass it
    refuses the unarchive whole.  This is where plan ledger row **REC-522**'s
    start half closes: until plan step R7d-g-2 the restored rule regenerated
    from whatever start it stored, with no sync.

    **The rows are then brought in line by the MAINTAIN pass, not a plain
    fill-forward** (developer 2026-09-13, after plan step R7d-g-2's
    adversarial review).  Restored rows sit on the dates the rule named when
    it was archived; where the sync has just moved the rule -- a promoted
    second transfer restored as the standing payment -- a fill-forward wrote
    the contract's dates BESIDE them, two debits a month.  The maintain pass
    (``_standing_payment.maintain_or_refuse``, ruling **R-R19**'s) keeps
    the rows the rule still names, creates the missing ones and retires the
    rest unless they carry the owner's records, from the owner's civil day
    forward -- for a rule that did not move, exactly the fill-forward it
    replaces.  Then the commit, under the same guard.

    Args:
        template: The owner-checked :class:`TransferTemplate` to unarchive,
            archived (the caller has asked; an active one's soft-deleted
            transfers are its owner's own deletions).
        ctx: The door's stale-race context; a refusal redirects to its
            ``redirect``.

    Returns:
        :func:`~app.routes._unarchive_act.unarchive_definition`'s answer: the number of
        transfers brought back and the sentence naming those that stay deleted, or a
        refusal :class:`Response` the caller returns verbatim, the session rolled back.
    """
    refused = _archived_endpoint_refusal(template, ctx)
    if refused is not None:
        return refused

    return unarchive_definition(
        template, ctx,
        UnarchiveActs(
            transfer_recurrence.put_hidden_rows_on_their_accounts,
            lambda transfers: _restore_through_the_service(template, transfers, ctx),
            lambda: _settle_the_loan_then_maintain(template, ctx),
        ),
    )


def _restore_through_the_service(
    template: TransferTemplate, transfers: list[Transfer], ctx: StaleConflictContext,
) -> Response | None:
    """Restore each of *transfers* by the transfer service, which every write goes through.

    Refused, before one is restored, while an account *template* was on earlier is archived
    and money would still move there (:func:`_archived_where_it_still_pays`).

    Args:
        template: Their definition, set active and flushed.
        transfers: The hidden transfers an unarchive brings back.
        ctx: The door's stale-race context, for its redirect.

    Returns:
        ``None``, or the refusal redirect, the session rolled back and
        :data:`UNARCHIVE_NEEDS_ITS_EARLIER_ACCOUNTS` flashed.
    """
    archived = _archived_where_it_still_pays(template, transfers)
    if archived:
        sentence = UNARCHIVE_NEEDS_ITS_EARLIER_ACCOUNTS.format(
            transfer=template.name,
            archived=" and ".join(f"'{account.name}'" for account in archived),
            verb="is" if len(archived) == 1 else "are",
        )
        db.session.rollback()
        flash(sentence, "warning")
        return ctx.redirect.to_response()
    for xfer in transfers:
        transfer_service.restore_transfer(xfer.id, current_user.id)
    return None


def _archived_where_it_still_pays(
    template: TransferTemplate, transfers: list[Transfer],
) -> list[Account]:
    """Return the archived accounts *template* would still move money in, once unarchived.

    A transfer moved to another account from a later date pays the account it leaves until
    then (step#5218), and one changed by hand can sit on an account its definition has left
    for good.  An account's archive is held up by neither while the transfer is archived.

    Args:
        template: The definition being unarchived, the accounts it names now both active.
        transfers: The hidden transfers that would come back, each on the account it was on.

    Returns:
        The accounts, by name.  Empty when every payment to come has an active account.
    """
    holding = {account_id for xfer in transfers for account_id in accounts_on(xfer).ids}
    left = {
        account_id for _until_day, held in accounts_of(template).ended
        for account_id in held.ids
    }
    archived = (
        db.session.query(Account)
        .filter(Account.id.in_(holding | left), Account.is_active.is_(False))
        .order_by(Account.name)
        .all()
    )
    if not archived:
        return []
    read, today = BalanceContext.build(current_user.id), display_today()
    return [
        account for account in archived
        if account.id in holding or is_on_it_from_now(template, account.id, read, today)
    ]


def _settle_the_loan_then_maintain(
    template: TransferTemplate, ctx: StaleConflictContext,
) -> Response | None:
    """Settle the loan *template* pays into, if it is one, then bring its rows into line.

    Args:
        template: The definition just set active, its rows restored.
        ctx: The door's stale-race context, for its redirect.

    Returns:
        ``None``, or either step's refusal :class:`Response`, the session rolled back.
    """
    # ``rows_follow=False``: the pass just below brings this definition's
    # rows along whether or not the sync moved it.
    refused = sync_loan_payment_start_or_refuse(
        template.newest_to_account_id, redirect=ctx.redirect, rows_follow=False,
    )
    if refused is not None:
        return refused
    return maintain_or_refuse(template, ctx.redirect)


def remove_transfer_definition(
    template: TransferTemplate, ctx: StaleConflictContext,
) -> Response | None:
    """Permanently delete *template* and its unsettled transfers, flushed; no commit.

    The writes of :func:`destroy_transfer_definition`, which the transfer
    hard-delete's no-history arm performs and then commits, and which an
    account's delete performs for a card's one payment BEFORE its own writes
    (task#3754): the card's ``DELETE`` must flush after the template's,
    whose ``to_account_id`` keys onto it (``RESTRICT``), so the account door
    commits once its own writes are made.

    Permanently deletes the linked transfers through the transfer service,
    which every write of a transfer goes through (``CLAUDE.md``,
    Architecture); the delete CASCADE-deleted their shadow transactions too
    until plan step ``balance:X-bi-6-4d-2`` deleted the shadows.  None of them
    holds a payment, being unsettled (step#6229), so the service's removal act
    takes nothing.
    ``transfer_service.delete_transfer`` flushes but does not commit, so all
    deletions are atomic within a single DB transaction.

    Defense in depth (F-14 / commit C-21 mirror): the bulk delete is
    additionally constrained to ``Status.is_settled = False`` rows via the
    semantic ``Status.is_settled`` boolean -- the same shape
    ``templates.py::hard_delete_template`` applies after CRIT-05.  Even if
    ``transfer_template_has_paid_history`` regresses, is bypassed, or races
    a concurrent mark-done that lands between the guard check and the loop
    below, settled transfers (Paid, Received) cannot be physically
    destroyed by this act.  Survivors retain their
    ``transfer_template_id``; the column's FK is ``ON DELETE SET NULL`` (see
    ``app/models/transfer.py``) so they become detached settled history when
    the parent template is removed below.

    Args:
        template: The owner-checked :class:`TransferTemplate`, with no
            settled history.
        ctx: The door's stale-race context; a refusal redirects to its
            ``redirect``.

    Returns:
        ``None`` once flushed, or a refusal :class:`Response` (the stale
        race, or the promotion's refusal) the caller returns verbatim, the
        session rolled back.
    """
    # Read before the DELETE flushes: the promotion below is asked of the
    # loan this template paid into, once it is out of the active set.
    to_account_id = template.newest_to_account_id
    settled_status_ids = db.session.query(Status.id).filter(
        Status.is_settled.is_(True)
    ).scalar_subquery()
    deletable_transfers = (
        db.session.query(Transfer)
        .filter(
            Transfer.transfer_template_id == template.id,
            Transfer.status_id.notin_(settled_status_ids),
        )
        .all()
    )
    for xfer in deletable_transfers:
        transfer_service.delete_transfer(xfer.id, current_user.id, soft=False)

    # The settled transfers kept above outlive the template, which their key
    # lets go of (``transfers.transfer_template_id`` is ``ON DELETE SET NULL``),
    # and a transfer of no definition answers no place in a line
    # (``ck_transfers_place_is_a_dated_occurrence``, step#5216).  So they leave
    # the template's line first, through the act a cleared schedule takes.
    transfer_service.take_the_places_away(template)
    db.session.delete(template)
    # The version-pinned DELETE lands here, under the guard, so the
    # promotion below reads an active set this template has left.
    stale = flush_or_handle_stale(ctx)
    if stale is not None:
        return stale
    return sync_loan_payment_start_or_refuse(
        to_account_id, redirect=ctx.redirect,
    )


def destroy_transfer_definition(
    template: TransferTemplate, ctx: StaleConflictContext,
) -> Response | None:
    """Permanently delete *template* and its unsettled transfers, then commit.

    The transfer hard-delete's no-history arm, moved here from
    ``routes/transfers/lifecycle._destroy`` beside the archive and the
    unarchive (task#3697): the three acts of a transfer definition's
    lifecycle, each ending with the loan's standing payment re-derived and
    the door's commit.  The writes are :func:`remove_transfer_definition`'s.

    Args:
        template: The owner-checked :class:`TransferTemplate`, with no
            settled history.
        ctx: The door's stale-race context; a refusal redirects to its
            ``redirect``.

    Returns:
        ``None`` once committed, or a refusal :class:`Response` (the stale
        race, or the promotion's refusal) the caller returns verbatim, the
        session rolled back.
    """
    refused = remove_transfer_definition(template, ctx)
    return refused if refused is not None else commit_or_handle_stale(ctx)


__all__ = [
    "UNARCHIVE_NEEDS_ITS_ACCOUNTS",
    "UNARCHIVE_NEEDS_ITS_EARLIER_ACCOUNTS",
    "archive_transfer_definition",
    "destroy_transfer_definition",
    "remove_transfer_definition",
    "unarchive_transfer_definition",
]
