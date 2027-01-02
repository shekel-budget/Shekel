"""
Shekel Budget App -- Transaction Entry Routes

CRUD operations for individual purchase entries on entry-capable
transactions.

**What a purchase is answered with is whose row it is under.**  Its owner buys in the item's
window, whatever they hold (step#7758), and is answered with the window: adding, changing or
deleting one changes what it says of closing, skipping and undoing the envelope, and not its
list alone.  A companion buys in their page's card, and is answered with the card.
"""

import logging
import re
from typing import Any

from flask import Blueprint, render_template, request
from flask.typing import ResponseReturnValue
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.extensions import db
from app.models.mixins import is_out_of_date
from app.models.transaction import Transaction
from app.routes._mobile_card import answer_a_companion
from app.routes._purchase_form import compose_the_amount, pair_the_posting_day
from app.routes._purchase_list import purchase_controls_of, purchase_list_of
from app.routes._refused_press import answer_a_vanished_row
from app.enums import CardItemKindEnum
from app.routes._render_helpers import (
    fragment_of,
    fragment_pass,
    refresh_after,
    render_changed_cells,
)
from app.routes.transactions import PurchaseNotice, render_window, window_dom_id
from app.schemas.validation import (
    EntryCreateSchema,
    EntryUpdateSchema,
)
from app.services import entry_service
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import short_after_the_press
from app.services.card_item import item_kind_of_row
from app.services.grid_view_service import card_dom_id
from app.services.money_moved import Share, recorded_for
from app.exceptions import MatchedToABankLine, NotFoundError, ValidationError
from app.utils.auth_helpers import (
    get_accessible_transaction,
    get_accessible_transaction_or_deleted,
)
from app.utils.dates import display_today
from app.utils.digit_strings import integer_arg
from app.utils.error_fragments import (
    INVALID_REFERENCE_MSG,
    ROW_NO_LONGER_EXISTS_MSG,
    designed_error,
    flatten_schema_errors,
    refusal_for_a_gone_row,
)

logger = logging.getLogger(__name__)

entries_bp = Blueprint("entries", __name__)
answer_a_vanished_row(entries_bp, ROW_NO_LONGER_EXISTS_MSG)

# Marshmallow schema instances -- reused across requests.
_create_schema = EntryCreateSchema()
_update_schema = EntryUpdateSchema()

# Accepted shape of the ``host`` query param: a short lowercase id-prefix
# token.  Today the only value the templates emit is ``tp`` (a companion's
# card); 16 chars is generous headroom
# for future prefixes while keeping free-form input out of DOM ids.
_HOST_TOKEN_RE = re.compile(r"[a-z0-9-]{1,16}")

# What the owner's window says over a purchase saved or deleted since it was drawn.
_CHANGED_SINCE = (
    "This purchase was changed after this page was drawn, so nothing was saved. "
    "Here it is as it is now."
)


def _request_host() -> str:
    """Read the validated ``host`` query param for this request.

    Every entries-CRUD control in ``grid/_transaction_entries.html``
    carries ``?host=<prefix>`` so the route's re-render reconstructs the
    same entry-list root id the request's ``hx-target`` named.  A companion's
    card sends ``tp``; the owner's window sends none, and nothing it answers
    reads one.  A value outside the short-token
    shape degrades to ``""`` instead of echoing free-form input into a DOM id.

    Returns:
        The validated host prefix segment, possibly ``""``.
    """
    host = request.args.get("host", "")
    if host and _HOST_TOKEN_RE.fullmatch(host) is None:
        return ""
    return host


def _owner_asks(txn: Transaction) -> bool:
    """Return whether whoever asks owns the row, and so is answered with its window.

    **Never the request's to say**, since a companion may reach these doors too
    (:func:`~app.utils.auth_helpers.get_accessible_transaction`): the window, and the grid's
    cells sent with it, hold the row's notes, its other acts and the bank lines it is matched
    to, which are its owner's alone.

    Args:
        txn: The row the purchase is under.
    """
    return txn.user_id == current_user.id


def _entry_list_host_id(txn_id: int, host: str) -> str:
    """Compose the entry-list root DOM id from a txn id and host prefix.

    Single Python-side source of truth that mirrors the Jinja default in
    ``grid/_transaction_entries.html`` (and the inline-card host set in
    ``_grid_row_macros.html``).  A host (``"tp"``) yields
    ``entry-list-<host>-<txn_id>``.
    The route reconstructs the id this way so an entries-CRUD re-render
    lands on the same element the request's ``hx-target`` named.

    Args:
        txn_id: The parent transaction id.
        host: The host prefix segment, or ``""``.

    Returns:
        The DOM id string for the entry-list root element.
    """
    return "entry-list-" + (host + "-" if host else "") + str(txn_id)


def _render_entry_list(
    txn: Transaction, host: str, editing_id: int | None = None, **banner: "bool | str",
) -> str:
    """Render the entry list partial for a transaction.

    Everything bought from the envelope and what is left of it
    (:func:`~app.routes._purchase_list.purchase_list_of`), whichever paycheck it was
    opened from.

    Args:
        txn: The parent Transaction, on a request whose door has checked who asks
            (:func:`~app.utils.auth_helpers.get_accessible_transaction`).
        host: The validated ``host`` id-prefix for this request
            (:func:`_request_host`), threaded through so a companion's re-rendered
            list keeps the DOM id of the element HTMX is swapping
            (:func:`_entry_list_host_id`).
        editing_id: Optional entry ID currently being edited.
            When set, the template shows an inline edit form
            for that entry: under its line in the window, in its place on a card.
        **banner: The ONE banner a companion's list draws about their last submission
            (:func:`_redraw_refused`); the window says its own at its top.

    Returns:
        Rendered HTML string.
    """
    # The row's OWNER's pass (:func:`fragment_pass`), because this fragment also
    # serves the COMPANION, who has no schedule and no accounts of their own.
    #
    # **The READ ORDER: the row first, the paydays second, and no door that
    # deletes paydays can commit between them**, so the paycheck a part is in is
    # always one the pass's calendar holds (``require_period``).  Four routes
    # reach here.  The GET (:func:`list_entries`) is a query, so one
    # ``REPEATABLE READ`` snapshot holds both reads (``app.db_transaction``).
    # The three writes, refused,
    # draw the list in the command transaction their rollback
    # opens, which takes the owner's write lock before its first read (plan
    # step ``balance:X-bn``); every door that deletes paydays, ``POST
    # /pay-periods/{reset,regenerate,truncate}`` among them, is a command too
    # and takes the same lock.  What is reachable is the gap BEFORE that
    # transaction: a door queued on the lock commits between the write's
    # rollback and this redraw (finding **BAL-565**, ruled to ship
    # so, **R-BAL156**); plan step ``balance:X-dc`` makes each save one
    # transaction.
    drawn = {
        "txn": txn,
        "purchase_list": purchase_list_of(txn, fragment_pass(txn)),
        "editing_id": editing_id,
        # Every date picker's ``max``.  It is the USER's today (``display_today``), not the
        # server's UTC one, because the service refuses a future purchase date
        # on that same clock (ruling R-M): with two clocks here the app's own form would
        # offer a value its own guard rejects.
        "today": display_today(),
    }
    if _owner_asks(txn):
        return render_template(
            "item_window/_purchase_list.html", card_id=window_dom_id(txn.id), **drawn,
        )
    return render_template(
        "grid/_transaction_entries.html",
        entry_list_host=host,
        entry_list_host_id=_entry_list_host_id(txn.id, host),
        **drawn,
        **banner,
    )


def _redraw_refused(txn: Transaction, host: str, why: str | None) -> str:
    """Return what a refused purchase is answered with, saying why: the window, or the list.

    Args:
        txn: The parent Transaction, read again after the rollback.
        host: The validated host prefix from :func:`_request_host`.
        why: The sentence, or ``None`` where the purchase was changed since the page was
            drawn (commit C-18), which each of the two says in words of its own.
    """
    if _owner_asks(txn):
        return render_window(txn, purchase_notice=PurchaseNotice(
            _CHANGED_SINCE if why is None else why, refused=True,
        ))
    if why is None:
        return _render_entry_list(txn, host, conflict=True)
    return _render_entry_list(txn, host, error=why)


def _error_entry_response(
    txn: Transaction, message: str, host: str, status: int = 400,
) -> ResponseReturnValue:
    """Roll back and answer with a designed error fragment.

    The rejected-mutation twin of :func:`_stale_entry_response` (the
    marker-header convention, closeout plan session 4): every
    entries-CRUD 400/422 a user can reach re-renders the requesting
    surface (:func:`_redraw_refused`) with current data plus a danger banner naming
    the rejection, and stamps the designed-fragment header so the body
    swaps instead of being silently dropped by the app-wide htmx
    config.  The rollback discards any changes the service staged
    before rejecting; SQLAlchemy re-loads the expired ``txn`` on
    attribute access, so the re-render reads committed state.

    Args:
        txn: The parent Transaction whose entry list is re-rendered.
        message: The user-facing rejection message for the banner.
        host: The validated host prefix from :func:`_request_host`, so
            the re-render reconstructs the requesting surface's id.
        status: The HTTP error status (400 domain rejection, 422
            validation failure, 404 for a submitted account that is not the
            row's owner's -- plan step ``credit_card:CC-5-2``).

    Returns:
        A designed-fragment Flask response tuple.
    """
    db.session.rollback()
    return designed_error(
        _redraw_refused(txn, host, message), status,
    )


def _refused_entry_response(
    txn: Transaction, exc: ValidationError, name: str, host: str,
) -> ResponseReturnValue:
    """Roll back and answer a refused X or edit with the list as it is now.

    The exception's own words, but for a COMPANION over a purchase matched to a bank
    line (:class:`~app.exceptions.MatchedToABankLine`): those say to undo the match,
    which only the account owner can do, and a companion is told that instead (ruling
    **R-CC132**; ruling#7558).

    Args:
        txn: The parent Transaction whose entry list is re-rendered.
        exc: What the service refused the press with.
        name: What the purchase is called.
        host: The validated host prefix from :func:`_request_host`.

    Returns:
        A designed-fragment Flask response tuple at 400.
    """
    message = str(exc)
    if isinstance(exc, MatchedToABankLine) and txn.user_id != current_user.id:
        message = (
            f"{name} is matched to a line on the bank statement, so only the account "
            "owner can change or delete it."
        )
    return _error_entry_response(txn, message, host)


def _gone_entry_list_response(
    txn_id: int, host: str, message: str,
) -> ResponseReturnValue:
    """Render the purchase list of a row that is GONE: the red banner alone.

    Plan step ``credit_card:CC-5-4a-4``, ruling **R-CC103** (developer
    2026-09-23, "Banner only, both kinds"): *"For recurring and one-off rows
    alike, the list and its Add form are replaced by the red banner alone"*
    (``grid/_transaction_entries_gone.html``).  Keyed by the id in the URL,
    the only thing left of a one-off row its delete removed; the root keeps
    the list's id, so the request's outerHTML swap lands.  In the owner's window the
    request names the whole window, so there the banner is sent to the part that holds
    the form and the list.  Designed and a
    404: the door answers the row "not found" (ruling **R-CC89**), and the
    body says why rather than being dropped.

    Args:
        txn_id: The row id the request named.
        host: The validated host prefix from :func:`_request_host`.
        message: The sentence -- the purchase refusal naming the row, or
            :data:`~app.utils.error_fragments.ROW_NO_LONGER_EXISTS_MSG`.

    Returns:
        A designed-fragment Flask response tuple at 404.
    """
    root_id = _entry_list_host_id(txn_id, host) if host else f"purchases-{txn_id}"
    return designed_error(
        render_template(
            "grid/_transaction_entries_gone.html", entry_list_host_id=root_id, error=message,
        ),
        404,
        retarget=None if host else f"#{root_id}",
    )


def _cash_back_notice(
    txn: Transaction, read_pass: BalanceContext,
) -> PurchaseNotice | None:
    """Say where a saved redemption leaves its card's cash back short, or ``None``.

    task#6168: the answer Redeem gives (``routes.card.cash_back``), in the same
    sentence, to an edit or a delete in a Cash back row's list.  What the owner
    says the card paid out is saved either way.

    Args:
        txn: The row, after the write is committed.
        read_pass: Its owner's pass, opened after that.

    Returns:
        The notice; ``None`` for any row that is not a card's Cash back item's,
        and while the cash back covers every redemption.
    """
    if item_kind_of_row(txn) is not CardItemKindEnum.CASH_BACK:
        return None
    short = short_after_the_press(txn.account, read_pass)
    return None if short is None else PurchaseNotice(short, refused=False)


def _entry_mutation_response(txn: Transaction, host: str) -> ResponseReturnValue:
    """Build the shared success response for an entries mutation.

    **A companion's card is answered whole and open**, in place of the list alone
    (step#7082's Decision): its figure, its progress, its close and its Undo each
    follow what was bought, and ``HX-Retarget`` puts it where the card was, whichever
    of the list's controls asked.  Their page loaded itself again until then, which
    folded the card and lost their place.

    The owner is answered with the window drawn again
    (:func:`~app.routes.transactions.render_window`) and, out of band, the grid cells the
    mutation moved: the parent's ("spent / budget") and those of the rows its
    budget was carried into (:func:`render_changed_cells`), without which the grid
    shows old figures until it reloads.  On a card's Cash back row it says where a redemption
    is left short (:func:`_cash_back_notice`).

    A purchase may take the place of the amount an envelope was closed at (ruling#7829), and
    the window's figure, its Undo and the version it posts back were about the payment that is
    gone: drawn again whole, it says what stands now.

    The ``balanceChanged`` trigger drives the grid's reads:
    the table's totals and balances (``/grid/table``), and below 768 px
    what a phone shows (``grid.partials.phone_figures``).  An owner's change
    that one cell cannot say reads the page again, once the window is shut
    (:func:`refresh_after`): one that takes the row off the grid it was made on,
    or an envelope bought from in two paychecks.

    Args:
        txn: The parent transaction, post-mutation and post-commit.
        host: The validated host prefix from :func:`_request_host`.

    Returns:
        Flask response tuple ``(html, 200, headers)``.
    """
    if not _owner_asks(txn):
        card, status, headers = answer_a_companion(txn, host)
        return card, status, {**headers, "HX-Retarget": f"#{card_dom_id(txn, host)}"}
    # One pass for all of it, opened after the save: nothing below writes.
    fragment = fragment_of(txn)
    window = render_window(
        txn, read_pass=fragment.read_pass,
        purchase_notice=_cash_back_notice(txn, fragment.read_pass),
    )
    cells = render_changed_cells(
        fragment, txn.rolled_into, wrap_div=True, wrap_oob=True,
    )
    return window + cells, 200, {"HX-Trigger": refresh_after(txn, fragment.standing)}


def _refused_reference_response(txn_id: int, host: str) -> ResponseReturnValue:
    """Answer a write the database refused at flush with a 400.

    Shared between :func:`create_entry`, :func:`update_entry` and
    :func:`delete_entry`: an ``IntegrityError`` there is a reference the
    database refused, a backstop behind the door's own refusals, never one to
    swallow.  What asked is drawn as it is now with
    :data:`~app.utils.error_fragments.INVALID_REFERENCE_MSG`.  It also
    answered a duplicate CC payback at HTTP 200 (commit C-19) until
    step#1034 deleted the payback sync.

    Args:
        txn_id: Parent transaction ID for re-fetching after rollback.  An id
            the caller held BEFORE its write, never ``txn.id`` read in its
            ``except`` arm: that read raises ``PendingRollbackError``, a 500
            (finding#1529).
        host: The validated host prefix from :func:`_request_host`.

    Returns:
        Flask response tuple suitable for direct return from the
        calling route.

    Side effects:
        Calls ``db.session.rollback()`` -- the caller has already
        seen the flush fail, so leaving pending changes in the
        session would block subsequent commits.
    """
    db.session.rollback()
    rejected = get_accessible_transaction(txn_id)
    if rejected is None:
        return "Not found", 404
    return _error_entry_response(rejected, INVALID_REFERENCE_MSG, host)


def _stale_entry_response(
    txn: Transaction | None, host: str,
) -> ResponseReturnValue:
    """Roll back the session and answer a purchase changed since the page was drawn.

    Used by every entry-mutating PATCH/DELETE handler to convert a
    stale form or ``StaleDataError`` flush failure into a coherent
    UI response instead of a 500.  Re-fetches the entries so the
    user's view shows the winner's state -- never the loser's
    stale in-memory copies -- and says that it was changed
    (:func:`_redraw_refused`).

    Args:
        txn: The parent Transaction whose entry list is being
            rendered.  The transaction itself is reloaded as well
            so any sibling-level changes (e.g. a concurrent paid
            event) are reflected.
        host: The validated host prefix from :func:`_request_host`,
            so the conflict re-render reconstructs the same
            entry-list root id the request's ``hx-target`` named.

    Returns:
        Flask response tuple ``(html, 409)``.
    """
    db.session.rollback()
    db.session.expire_all()
    fresh_txn = db.session.get(Transaction, txn.id) if txn is not None else None
    if fresh_txn is None:
        return "Not found", 404
    return _redraw_refused(fresh_txn, host, None), 409


def _accessible_txn_and_entry(
    txn_id: int, entry_id: int,
) -> tuple[Transaction, Share] | None:
    """Resolve the parent transaction and its owned entry, or ``None``.

    The shared ownership preamble for the per-entry mutation routes
    (:func:`update_entry`, :func:`delete_entry`):
    the parent must be accessible to the requester
    (:func:`get_accessible_transaction` -- owner, or companion with
    visibility) AND the entry must belong to that parent.  The second
    check prevents parameter-confusion attacks where a visible
    transaction's URL is paired with another transaction's entry id.
    A single ``None`` covers every failure -- missing transaction,
    missing entry, or an entry on a different transaction -- so the
    caller's one guard clause returns the uniform 404 (the "404 for
    both not-found and not-yours" security response rule), and the
    security check has exactly one definition.

    Args:
        txn_id: Parent transaction id from the URL.
        entry_id: Entry id from the URL.

    Returns:
        ``(txn, entry)`` when both checks pass; ``None`` otherwise.
    """
    txn = get_accessible_transaction(txn_id)
    if txn is None:
        return None
    entry = next(
        (share for share in recorded_for(txn) if share.side.id == entry_id), None,
    )
    return None if entry is None else (txn, entry)


@entries_bp.route("/transactions/<int:txn_id>/entries", methods=["GET"])
def list_entries(txn_id):
    """HTMX partial: return the entry list for a transaction.

    Accepts an optional ``editing`` query parameter (entry ID) to
    render an inline edit form for the specified entry.
    """
    txn = get_accessible_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    editing_id = request.args.get("editing", type=integer_arg)
    return _render_entry_list(txn, _request_host(), editing_id=editing_id)


@entries_bp.route("/transactions/<int:txn_id>/entries", methods=["POST"])
def create_entry(txn_id):
    """Create a new entry and return the updated entry list.

    Validates input via EntryCreateSchema, delegates to
    entry_service.create_entry (a ticked purchase goes on the owner's card),
    then commits atomically.
    Returns the owner's window with the grid's cells and a balanceChanged trigger,
    or a companion's whole card -- see :func:`_entry_mutation_response`.

    A purchase posted with no day was made today, by the user's clock, the one
    the door refuses a later day on (step#7082's Decision).

    **A row that is gone gets the banner alone** (plan step
    ``credit_card:CC-5-4a-4``, rulings **R-CC101**, **R-CC103**,
    **R-CC104**): a purchase on a row deleted in another tab answers
    "Groceries was deleted: a purchase cannot be recorded under it.  Reload
    the page." where the list stood -- "Groceries was archived: ..." where
    its recurring item is (ruling **R-CC107**) --
    :func:`_gone_entry_list_response`, before the door serves the row.  That
    answers a Delete that committed BEFORE the request.  Since plan step
    ``balance:X-bn`` (ruling **R-CC106**) the request's transaction takes its
    owner's write lock before the door reads the row, so a Delete either
    committed before that read or waits for THAT TRANSACTION to end -- which
    is not the request's end: the success path commits and then draws the
    list, and a refusal rolls back and then redraws it, each in a second
    transaction, and a queued Delete commits in between (finding BAL-565).
    A one-off row then answers a server error, and a recurring row's answer,
    a refusal or a success, draws the list and its Add form under the deleted
    row.  The answer for
    that moment (the race ruling **R-CC96** let a door see) was deleted with
    the row lock at that step and stays deleted (**R-BAL156**); plan step
    ``balance:X-dc`` makes each save one transaction.
    """
    host = _request_host()
    answer = get_accessible_transaction_or_deleted(txn_id)
    if not isinstance(answer, Transaction):
        return _gone_entry_list_response(
            txn_id, host,
            refusal_for_a_gone_row(
                answer, entry_service.deleted_row_purchase_refusal,
            ),
        )
    txn = answer

    errors = _create_schema.validate(request.form)
    if errors:
        return _error_entry_response(
            txn, flatten_schema_errors(errors), host, status=422,
        )

    data = _create_schema.load(request.form)
    data.setdefault("purchased_on", display_today())
    # **The sign is COMPOSED, never typed** (developer ruling
    # **bank_import:R-IK**, 2026-09-01, plan
    # step ``bank_import:X-gj-2b-3``).  The form posts a MAGNITUDE and a
    # direction; ``purchase_amount`` is the one place the pair becomes a stored
    # figure, the signed value the column holds.
    data["figure"] = entry_service.purchase_amount(
        data.pop("amount"),
        records_a_refund=data.pop("direction") == entry_service.REFUND,
    )
    try:
        # The list draws no Add form where it has this to say, so only a stale page or a
        # crafted post reaches it (step#1038).
        refused = purchase_controls_of(txn).closed
        if refused is not None:
            raise ValidationError(refused)
        entry_service.create_entry(
            transaction_id=txn.id,
            user_id=current_user.id,
            details=entry_service.EntryDetails(**data),
        )
        db.session.commit()
    except IntegrityError:
        return _refused_reference_response(txn_id, host)
    except NotFoundError as exc:
        # A submitted ``account_id`` that is not the ROW's owner's -- or does
        # not exist -- is the door's 404 (plan step ``credit_card:CC-5-2``;
        # the security response rule: one answer for "not found" and "not
        # yours").  Rendered as the same designed fragment a domain refusal
        # is, so the surface reads the reason, at the status the rule names.
        # Through CC-5-1 no ``NotFoundError`` could reach this arm at all:
        # the row is resolved above, so every 404 the door could raise was
        # already answered, and the 400 this shared with ``ValidationError``
        # was never exercised.
        return _error_entry_response(txn, str(exc), host, status=404)
    except ValidationError as exc:
        return _error_entry_response(txn, str(exc), host)

    return _entry_mutation_response(txn, host)


def _execute_entry_update(
    entry: Share, txn: Transaction, data: dict[str, Any], host: str,
) -> ResponseReturnValue:
    """Run the entry update + commit, translating service outcomes to HTTP.

    ``StaleDataError`` at flush -> 409 conflict entry list; an
    ``IntegrityError`` -> the refused reference's 400
    (:func:`_refused_reference_response`); ``NotFoundError`` /
    ``ValidationError`` -> 400 (:func:`_refused_entry_response`).  On success, the
    shared mutation response (:func:`_entry_mutation_response`).  Extracted so
    ``update_entry`` keeps only its ownership guards + form validation;
    this owns the service-call/commit/error-translation tail (the
    ``transfers._execute_transfer_update`` precedent).  ``host`` is the
    validated surface prefix from :func:`_request_host`.
    """
    # Read before the write: a failed flush expires the row, and the session
    # answers no read until it is rolled back.
    txn_id = txn.id
    try:
        entry_service.update_entry(entry.side.id, current_user.id, **data)
        db.session.commit()
    except StaleDataError:
        logger.info(
            "Stale-data conflict on update_entry id=%d", entry.side.id,
        )
        return _stale_entry_response(txn, host)
    except IntegrityError:
        return _refused_reference_response(txn_id, host)
    except NotFoundError as exc:
        return _error_entry_response(txn, str(exc), host, status=404)
    except ValidationError as exc:
        return _refused_entry_response(txn, exc, entry.name, host)

    return _entry_mutation_response(txn, host)


@entries_bp.route(
    "/transactions/<int:txn_id>/entries/<int:entry_id>",
    methods=["PATCH"],
)
def update_entry(txn_id, entry_id):
    """Update an entry and return the updated entry list.

    Verifies the entry belongs to the specified transaction before
    calling the service, preventing parameter confusion attacks
    where a companion could modify entries on non-visible
    transactions by using a visible transaction's URL with a
    different entry ID.

    Optimistic locking (commit C-18 / F-010): the inline edit form
    ships ``version_id`` as a hidden input.  When the submitted
    value differs from the entry's current counter, the handler
    short-circuits with a 409 + entry list refreshed in conflict
    mode so the user sees the winner's values.  ``StaleDataError``
    raised at flush time is caught and produces the same response.
    """
    target = _accessible_txn_and_entry(txn_id, entry_id)
    if target is None:
        return "Not found", 404
    txn, entry = target
    host = _request_host()

    errors = _update_schema.validate(request.form)
    if errors:
        return _error_entry_response(
            txn, flatten_schema_errors(errors), host, status=422,
        )

    data = _update_schema.load(request.form)

    # Stale-form check (commit C-18 / F-010).
    submitted_version = data.pop("version_id", None)
    if is_out_of_date(submitted_version, entry.version):
        logger.info(
            "Stale-form conflict on update_entry id=%d "
            "(submitted=%d, current=%d)",
            entry_id, submitted_version, entry.version,
        )
        return _stale_entry_response(txn, host)

    refusal = compose_the_amount(data, entry)
    if refusal is not None:
        return _error_entry_response(txn, refusal, host, status=422)

    pair_the_posting_day(data, entry)
    return _execute_entry_update(entry, txn, data, host)


@entries_bp.route(
    "/transactions/<int:txn_id>/entries/<int:entry_id>",
    methods=["DELETE"],
)
def delete_entry(txn_id, entry_id):
    """Delete an entry and return the updated entry list.

    Same parameter confusion guard as update_entry: verifies the
    entry belongs to the specified transaction.

    Optimistic locking: no form-side ``version_id`` is shipped with the
    delete button; the SQLAlchemy ``version_id_col`` lock catches
    concurrent races at flush time and the handler converts
    ``StaleDataError`` into a 409 + conflict entry list.

    **A refused removal is the list's banner** (finding **CC-376**, plan step
    ``credit_card:CC-5-4a-4``): the door's ``ValidationError`` had no arm
    here, so each was a 500 (measured by the step's lane probe on a settled
    envelope holding one purchase).  The arm answers every refusal the door
    raises, as the purchase list's other refusals are answered, where the
    delete button stood: a row's own payment record, reached only by a crafted
    id (``_refusals._reject_settlement_record``), is named by its row (ruling
    **R-CC98**; review 6, M3).

    A purchase matched to a bank line is one of them (ruling#7558): its list draws a
    lock where the X stood, so a page older than the match alone reaches it
    (:func:`_refused_entry_response`).
    """
    target = _accessible_txn_and_entry(txn_id, entry_id)
    if target is None:
        return "Not found", 404
    txn, entry = target
    host = _request_host()
    try:
        entry_service.delete_entry(entry_id, current_user.id)
        db.session.commit()
    except StaleDataError:
        logger.info(
            "Stale-data conflict on delete_entry id=%d", entry_id,
        )
        return _stale_entry_response(txn, host)
    except IntegrityError:
        return _refused_reference_response(txn_id, host)
    except NotFoundError as exc:
        db.session.rollback()
        return str(exc), 404
    except ValidationError as exc:
        return _refused_entry_response(txn, exc, entry.name, host)

    return _entry_mutation_response(txn, host)
