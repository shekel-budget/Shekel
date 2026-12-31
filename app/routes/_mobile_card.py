"""
Shekel Budget App -- The phone card a card-targeted request is answered with.

The mobile / companion card's action bar posts ``render=mobile_card`` (with
its tab prefix and its edit flag) to a row's door or to a transfer's, and
either door answers with that ONE card re-rendered in place.  This module is
the shared home of both halves of that answer, beside
``app/routes/_render_helpers.py`` and on its package-level convention:
:class:`RenderTarget`, which surface a request asked to be answered on, and
:func:`render_mobile_card`, the one card renderer for a plan row and a
transfer side alike (**ruling#1983**, "price the parent, draw the
side").  Until that ruling the transaction routes held the first as a
private ``_RenderTarget`` and the second as ``_render_mobile_card``, and the
transfer routes re-spelled each (``_LegRequest`` re-read two of the three
fields off the form; ``_render_helpers.render_transfer_leg_card`` repeated
the categories query, the row key, the error card and the amounts).
"""

from dataclasses import dataclass

from flask import render_template, request
from flask_login import current_user

from app.extensions import db
from app.models.category import Category
from app.routes._render_helpers import (
    fragment_pass,
    render_transaction_cell,
    what_is_drawn,
)
from app.services import grid_view_service, transaction_service
from app.services.card_payment_notes import payment_notes_by_key
from app.services.cash_ledger import money_by_key
from app.services.entry_service import (
    ListViewer,
    build_entry_lists_dict,
    build_entry_sums_dict,
)
from app.services.hand_paid_bills import marks_by_part
from app.services.movement_account import owner_accounts
from app.services.planned_and_spent import planned_amounts
from app.services.transfer_legs import PlanItem
from app.utils.dates import display_today


@dataclass(frozen=True)
class RenderTarget:
    """The response surface a request renders into.

    Bundles the three render-routing fields the mobile / companion card
    action bar posts (``render=mobile_card`` plus the per-tab
    ``card_prefix`` and the ``can_edit`` flag) so a door and its helpers
    thread one value instead of three parallel arguments.  The desktop grid
    and full-edit popover omit these, so the default (empty
    ``render_mode``) resolves to the cell.  The transaction doors read it
    for a row; the transfer doors hold it inside their ``_LegRequest`` for
    a side, because the card's one form posts the same three fields for
    both shapes (``grid/_mobile_card_actions.html``).
    """

    render_mode: str
    card_prefix: str
    can_edit: bool

    @classmethod
    def from_form(cls) -> "RenderTarget":
        """Read the surface this request asked to be answered on off its form.

        The mobile / companion card action bar posts ``render=mobile_card``
        plus the per-tab ``card_prefix`` and the ``can_edit`` flag so the
        response is a single re-rendered card (in-place swap, no reload); the
        desktop grid and full-edit popover omit these, so the response
        defaults to the cell.  Read off ``request.form`` directly -- these are
        render-routing fields, not part of any money schema -- and before
        any validation, so a refusal renders the right surface too.

        Returns:
            The surface, read once for the request.
        """
        return cls(
            request.form.get("render", ""),
            request.form.get("card_prefix", ""),
            request.form.get("can_edit") == "1",
        )


def render_mobile_card(
    item: PlanItem, *, card_prefix: str, can_edit: bool,
    error: str | None = None,
) -> str:
    """Render a single mobile card -- a row's or a transfer side's -- for an HTMX swap.

    The mobile / companion Mark Paid form targets the card wrapper
    (``hx-target="#card-<prefix-><id>"``, ``hx-swap="outerHTML"``), so
    this returns exactly that one card re-rendered in its post-action
    state -- the settled badge shows and the Mark Paid button drops --
    without the full-page reload the desktop ``gridRefresh`` path uses.

    Reuses the canonical producers so the swapped-in card is identical
    to the page-load card: :func:`grid_view_service.build_row_keys` for
    the row label, :func:`~app.routes._render_helpers.what_is_drawn` for what
    the item has in the card's paycheck and which one the card says it is in,
    :func:`build_entry_sums_dict` for the progress aggregate, and
    :func:`build_entry_lists_dict` for the inline
    envelope entries.  Ownership scoping uses ``item.user_id`` (the data
    owner; a side's is its transfer's) so the companion path resolves the
    linked owner's categories, not the companion's own (empty) set.  It read
    that value off the paycheck (``txn.pay_period.user_id``) until plan step
    ``pay_calendar:C13-b``; the walk hydrated a whole ``budget.pay_periods``
    row to learn one integer the transaction carries.

    **One renderer for both shapes** (**ruling#1983**): every input is
    one call over the item or its part, so a
    side's card is drawn by the code a row's is.  A side tracks no purchases
    and holds none (:attr:`~app.services.transfer_legs.TransferLeg.purchases`),
    so its sums and its purchase list are empty by the same predicates a
    bill's are.  A side's card renders on its OWNER's grid alone -- a
    transfer names no definition, so no companion sees one
    (:attr:`~app.models.transaction.Transaction.visible_to_companion`'s rule,
    ruling **R-BAL73**) -- and its form posts ``can_edit=1`` as the owner's
    row card does, so *can_edit* reads ``True`` for it as it did when the
    transfer twin hard-coded it.

    **It reads the owner's accounts, since plan step ``credit_card:CC-5-2``**,
    for the envelope's add-purchase account picker and CC tick, and for what is
    on a card -- the owner's, whatever page the card is on, the purchase door's
    own predicate (``movement_account.owner_accounts``, task#3232).

    Args:
        item: The row or transfer side just acted on, with a row's
            its purchases and ``template`` accessible.  A transfer door hands
            the side :func:`~app.services.transfer_legs.leg_of` builds after
            the act; a card reads no side's record (**ruling#2136**).
        card_prefix: The per-tab id namespace the requesting card used
            (``"tp"`` for This Period and the companion view; ``""`` for
            prefix-less direct renders).  Drives the wrapper id so the
            outerHTML swap resolves.
        can_edit: ``True`` for the owner card, ``False`` for companion.
        error: Optional rejection message.  When set, the card renders
            a danger banner naming why the mutation was refused (the
            designed error-fragment path; see
            ``routes/transactions/_helpers._error_transaction_response`` and
            ``routes/transfers/_helpers._error_transfer_response``).

    Returns:
        Rendered HTML string for one ``grid/_mobile_card_single.html``, the
        banner-only ``grid/_mobile_card_error.html``, or the item's desktop
        cell (see the comment at the row-key guard).

    Raises:
        AmountUnresolvable: From the resolver, for a parent whose rule cannot
            answer (:func:`~app.services.cash_ledger.amounts_by_key`).
    """
    owner_id = item.user_id
    categories = (
        db.session.query(Category)
        .filter_by(user_id=owner_id)
        .all()
    )
    row_keys = grid_view_service.build_row_keys(
        [item], categories, is_income_section=item.is_income,
    )
    # ``build_row_keys`` skips a deleted row and no other, so a row key is
    # missing only in finding BAL-565's race: the answer is drawn in a
    # transaction of its own after Mark Paid's commit or rollback, and a
    # Delete queued behind it can hide a recurring row first (plan step
    # ``balance:X-dc`` owns it).  The guard degrades rather than raising
    # IndexError: a refusal swaps in a banner-only wrapper that keeps the
    # requesting card's id and says why the action was refused, and a
    # success the item's desktop cell.
    #
    # A card gone stale because another device CANCELLED the item was the
    # refusal's ordinary case until ruling#6683; that item has a card now,
    # drawn with the refusal's banner on it.
    #
    # **Both shapes take this rule** (ruling#1983, decided by the lane
    # under R-BAL207 and reported in its pull request).
    if not row_keys:
        if error is not None:
            return render_template(
                "grid/_mobile_card_error.html",
                card_id=grid_view_service.card_dom_id(item, card_prefix),
                error=error,
            )
        return render_transaction_cell(item)
    owns_it = owner_id == current_user.id
    read_pass = fragment_pass(item)
    part, shown_in = what_is_drawn(item, read_pass)
    money = money_by_key([item], read_pass.amounts())
    # The purchase list, drawn for an item that TRACKS PURCHASES and for no
    # other: the builder's own filter (``build_entry_lists_dict`` emits an
    # entry only for such an item) and this guard read the one predicate.
    # The build is gated rather than left to that filter because the builder
    # asks every item it is handed for its purchase controls, which reads a
    # row's id, and a side has none.
    #
    # **The READ ORDER, stated here because a part's paycheck is asked of the
    # calendar by ``require_period``, which requires every caller to state its
    # own**: the ROW is read first (the refresh after a
    # save's commit, or the re-fetch after its rollback), the paydays second,
    # and both in ONE transaction holding the owner's write lock.  Every
    # caller is a save's answer (Mark Paid, and a companion's close, Undo and
    # changes to a purchase), drawn in the command transaction its
    # commit or rollback opens, which takes that lock before its first read
    # (plan step ``balance:X-bn``, ``app.db_transaction``); a door that
    # DELETES paydays -- reset, regenerate and truncate among them -- is a
    # command too and takes the same lock, so it cannot land between the two
    # reads.  What is reachable is the gap
    # BEFORE this transaction: a door queued on the lock commits between Mark
    # Paid's commit or rollback and this read (finding **BAL-565**, ruled to
    # ship so, **R-BAL156**); plan step ``balance:X-dc`` makes each save one
    # transaction.
    #
    # The accounts (plan step credit_card:CC-5-2; task#3232) are the OWNER's too,
    # because the purchase door admits the row's own account plus every account
    # of the owner's that holds cash whatever page the card is on (ruling#3227).
    accounts = owner_accounts(owner_id)
    # **A companion's card alone** (step#7082, ruling#7345), and whose row it
    # is decides, never ``can_edit``, which the browser posts back.
    reopen_refusals = (
        None if owns_it
        else transaction_service.companion_reopen_refusals([item], money)
    )
    entry_lists = {}
    if item.tracks_purchases:
        entry_lists = build_entry_lists_dict(
            [part], money, read_pass.calendar(), accounts,
            # The SESSION's user decides whether the card's purchase list may
            # name the owner's bank lines, never ``can_edit`` below, which the
            # browser posts back (plan step ``credit_card:CC-5-4a-5``).
            ListViewer(current_user.id, reopen_refusals or {}),
        )
    return render_template(
        "grid/_mobile_card_single.html",
        rk=row_keys[0],
        part=part,
        shown_in=shown_in,
        budgets=planned_amounts(money),
        payment_notes=payment_notes_by_key([item], read_pass),
        # The owner's own bills to pay (step#7066): a companion is shown none.
        bill_marks=(
            marks_by_part([part], money, read_pass, display_today()) if owns_it else {}
        ),
        entry_sums=build_entry_sums_dict([part], money, accounts),
        entry_lists=entry_lists,
        can_edit=can_edit,
        id_prefix=card_prefix,
        # The USER's civil day, never the process's.  This reaches
        # ``grid/_transaction_entries.html``'s date pickers as their ``max``,
        # and ``entry_service._reject_future_purchase_date`` judges what they
        # post against ``display_today()`` (ruling R-M).  With ``date.today()``
        # here the two clocks disagree on any process not pinned to
        # ``America/New_York`` -- CI runs ``TZ=Pacific/Kiritimati`` precisely to
        # catch this -- and the app's own form would offer a date its own
        # server rejects.  Prod pins the zone, so this was latent rather than
        # live; it is the same two-clock shape as finding N-133 / R2.
        today=display_today(),
        error=error,
        reopen_refusals=reopen_refusals,
        # A companion's card is answered OPEN: an envelope closed by mistake shows its
        # Undo at once, and a reopened one its form.  The owner's folds as it did.
        is_open=not owns_it,
    )
