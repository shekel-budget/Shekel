"""How a transaction door answers a press the service refused.

**Split out of :mod:`.mutations` at plan step ``credit_card:CC-5-4a-5``**,
whose popover wiring pushed that module past ``max-module-lines`` -- the
shape :mod:`._gates` took at X-au-j.  Two answers, by what the press can be
refused for: a press that can take a payment off the books
(:func:`_refused_press`, the popover's Save, Delete and Undo CC) may be out of
date and redraw its popover, by the ONE decision both route packages share
(:func:`app.routes._refused_press.answer_refused_press`); a press that settles
(:func:`_refused_settle`, Paid, Received and Credit) frees no bank line
(step#6229), so its refusal is always the designed error fragment of the cell
or card it targeted.
"""

from functools import partial

from app.exceptions import NotFoundError
from app.routes._refused_press import answer_refused_press
from app.routes._shown_lines import Posted
from app.routes.transactions._helpers import _error_transaction_response
from app.routes.transactions.forms import redraw_full_edit


def _refused_settle(txn_id, exc, target=None):
    """Answer a refused press as the designed error fragment of its surface.

    The 404 for an account that is not the row owner's -- a "Paid from" pick
    (plan step ``credit_card:CC-5-3``) or a card -- else a 400.

    Args:
        txn_id: The row the press named.
        exc: What the service raised.
        target: The
            :class:`~app.routes._mobile_card.RenderTarget`, or
            ``None`` for the desktop cell.

    Returns:
        A Flask response tuple.
    """
    return _error_transaction_response(
        txn_id, str(exc), target,
        status=404 if isinstance(exc, NotFoundError) else 400,
    )


def _refused_press(txn_id, exc, posted: Posted):
    """Answer a press a service refused, on the surface the press came from.

    The transaction doors' call of the one decision
    (:func:`app.routes._refused_press.answer_refused_press`): a popover out
    of date is redrawn (ruling **R-CC128**), and every other refusal is
    :func:`_refused_settle`'s fragment of the desktop cell, the one surface
    these doors are pressed from.

    Args:
        txn_id: The row the press named.
        exc: What the service raised.
        posted: What the request said about its page.

    Returns:
        A Flask response tuple.
    """
    return answer_refused_press(
        exc, posted,
        redraw=partial(redraw_full_edit, txn_id),
        refuse=lambda: _refused_settle(txn_id, exc),
    )
