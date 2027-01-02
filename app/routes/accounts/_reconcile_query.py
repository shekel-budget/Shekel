"""What a request to the Reconcile page asks to see, and what its form holds for one line.

step#7759.  **Everything here is read BEFORE a door runs.**  A door commits and then draws its
answer, so a reader that ran afterwards would answer a malformed request with an error over
money already saved (adversarial review, 2026-09-05).

* :func:`asked_view` is what the page was showing: which answered lines it listed, and the one
  line whose items it had open.  Every form on the page carries it in its address, so an answer
  comes back to the same view.
* :func:`read_match`, :func:`read_creation` and :func:`read_picks` read one line's own fields,
  for the list of his items its *On my grid already* shows.  Each is the validation package's
  reader and schema, and the construction :mod:`._statement_doors` builds a press's acts with,
  so what a list shows and what the door compares are one reading of one form.
"""

from dataclasses import dataclass

from flask import abort, request

from app.routes.accounts._statement_doors import (
    purchase_creation,
    refusal_sentence,
    submitted_match,
)
from app.schemas.validation.statement_reconcile import (
    other_account_field,
    reconcile_creation_payload,
    reconcile_match_payload,
)
from app.schemas.validation.statements import (
    StatementMatchSchema,
    StatementPurchaseSchema,
)
from app.services.statement_match import (
    CardPicks,
    Listed,
    MatchSubmission,
    PurchaseCreation,
)
from app.utils.digit_strings import parse_row_id

#: The schemas a press's own acts are graded by, constructed at import like every sibling's.
_match_schema = StatementMatchSchema()
_purchase_schema = StatementPurchaseSchema()

#: The arguments that ask for answered lines other than those since the last import, each with
#: what it lists.  An argument is there or it is not, so there is no value to refuse.
_LISTED_BY = {"all": Listed.EVERYTHING, "skipped": Listed.SKIPPED}

#: The argument naming the one line whose items are drawn in the page: how *On my grid already*
#: is reached with no script to fetch them.
_OPEN = "open"


@dataclass(frozen=True)
class ReconcileView:
    """What the page is showing.

    Attributes:
        listed: Which of the account's answered lines Done lists.
        opened: The bank line whose items are drawn in the page, or ``None``.
    """

    listed: Listed
    opened: "int | None"

    @property
    def args(self) -> "dict[str, int]":
        """Return the query arguments that ask for this view again."""
        args = {name: 1 for name, listed in _LISTED_BY.items() if listed is self.listed}
        if self.opened is not None:
            args[_OPEN] = self.opened
        return args


def asked_view() -> ReconcileView:
    """Return the view the request's address asks for.

    Over ``request.args`` for a press as for a page, since each form carries the view in its
    own address.

    Returns:
        The :class:`ReconcileView`.  A line the page does not hold is no error: it is what a
        stale link names, and the page opens nothing.

    Raises:
        werkzeug.exceptions.NotFound: When ``open`` could name no row at all.  No page writes
            such an address.
    """
    asked = request.args.get(_OPEN)
    opened = None if asked is None else parse_row_id(asked)
    if asked is not None and opened is None:
        abort(404)
    return ReconcileView(
        listed=next(
            (listed for name, listed in _LISTED_BY.items() if name in request.args),
            Listed.SINCE_THE_IMPORT,
        ),
        opened=opened,
    )


def read_match(
    form, line_id: int,
) -> "tuple[MatchSubmission | None, str | None]":
    """Return what *form* holds for one line's *On my grid already*, graded.

    Args:
        form: The request's ``MultiDict``.
        line_id: The bank line.

    Returns:
        ``(submission, refusal)``: the :class:`~app.services.statement_match.MatchSubmission`
        and ``None``, or ``None`` and the schema's own sentence where the form is not one the
        page could have drawn.
    """
    payload = reconcile_match_payload(form, str(line_id))
    errors = _match_schema.validate(payload)
    if errors:
        return None, refusal_sentence(errors)
    return submitted_match(_match_schema.load(payload)), None


def read_creation(
    form, line_id: int,
) -> "tuple[PurchaseCreation | None, str | None]":
    """Return where *form* puts one line, graded.

    Args:
        form: The request's ``MultiDict``.
        line_id: The bank line.

    Returns:
        ``(creation, refusal)``: the :class:`~app.services.statement_match.PurchaseCreation`
        and ``None``; ``None`` twice where nowhere is picked, or a paid bill the line is more
        of, which names none of his items; or ``None`` and the schema's own sentence where the
        form is not one the page could have drawn.
    """
    payload = reconcile_creation_payload(form, str(line_id))
    if payload is None:
        return None, None
    errors = _purchase_schema.validate(payload)
    if errors:
        return None, refusal_sentence(errors)
    return purchase_creation(_purchase_schema.load(payload)), None


def read_picks(form, line_id: int) -> CardPicks:
    """Return the envelope and the account *form* holds picked for one line.

    What *On my grid already* opens with beside the line's own paycheck turns on both
    (ruling#7804): each names the items the line could already be.  A pick that cannot be read
    is no pick here, and nothing is refused: the press that sends it says what is wrong.

    Args:
        form: The request's ``MultiDict``.
        line_id: The bank line.

    Returns:
        The :class:`~app.services.statement_match.CardPicks`.
    """
    creation, _refusal = read_creation(form, line_id)
    return CardPicks(
        creation=creation,
        other_account_id=parse_row_id(
            form.get(other_account_field(str(line_id)), ""),
        ),
    )
