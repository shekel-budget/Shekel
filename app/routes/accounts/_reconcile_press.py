"""One press on the Reconcile page: the lines it answers, and what each is told.

step#7759.  A press is one line's answer, or the one Yes that covers several.  It is read whole
before anything is saved (:func:`read_press`), and what came of it is told line by line
(:class:`Answer`): each line is drawn as the books then hold it, and one that was refused says
why, with what its owner had picked still picked.

Route-layer module (leading underscore = route-internal), beside :mod:`._statement_doors`,
which builds the acts and runs them.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from flask import request

from app.routes.accounts._reconcile_query import ReconcileView
from app.routes.accounts._statement_doors import (
    refusal_sentence,
    submitted_batch,
    submitted_item_count,
)
from app.schemas.validation.statement_reconcile import (
    pressed_lines,
    reconcile_payload,
)
from app.schemas.validation.statements import StatementBatchSchema
from app.services.statement_match import (
    AlwaysOffer,
    BatchOutcome,
    FormEcho,
    MatchReach,
    MatchSubmission,
    OpenedAsk,
    ReviewedBatch,
    refusal_reasons,
    refused_adds,
    refused_matches,
    refused_transfers,
)
from app.utils.digit_strings import parse_row_id

#: One schema instance, constructed at import like every sibling's.
_batch_schema = StatementBatchSchema()

#: What a line says when its list was left on nothing: *Another envelope* or *Transfer* pressed
#: with none picked.
_NOTHING_PICKED = "Pick one from the list first."


@dataclass(frozen=True)
class Press:
    """What one press asked for.

    Attributes:
        line_ids: The bank lines it answers, in ascending order.
        batch: The acts, as the service takes them; ``None`` where :attr:`refusal` is set.
        item_count: How many acts there are.
        unpicked: Those of the lines whose act names nowhere to go.
        refusal: Why the form could not be read at all, or ``None``.  No page of this app
            writes such a form.
    """

    line_ids: "tuple[int, ...]"
    batch: "ReviewedBatch | None"
    item_count: int
    unpicked: "tuple[int, ...]"
    refusal: "str | None"


@dataclass(frozen=True)
class Answer:
    """What the lines of one press are told.

    Attributes:
        line_ids: The lines.
        echo: What the form held for those that were not saved, and why.
        offers: The rule each saved line could become, by the line's id.
        said: A sentence for a line that has its answer already, by the line's id.
        was_refused: Whether nothing at all was done, so the response is an error.
    """

    line_ids: "tuple[int, ...]"
    echo: FormEcho = FormEcho()
    offers: Mapping[int, AlwaysOffer] = field(default_factory=dict)
    said: Mapping[int, str] = field(default_factory=dict)
    was_refused: bool = False


def _ids(keys) -> "tuple[int, ...]":
    """Return the row ids among *keys*, which are strings the form sent."""
    return tuple(
        line_id for line_id in (parse_row_id(key) for key in keys) if line_id is not None
    )


def read_press(form) -> Press:
    """Return what one press asked for, graded.

    Args:
        form: The request's ``MultiDict``.

    Returns:
        The :class:`Press`.
    """
    payload, unpicked = reconcile_payload(form)
    lines = _ids(pressed_lines(form))
    errors = _batch_schema.validate(payload)
    if errors:
        return Press(
            line_ids=lines, batch=None, item_count=0, unpicked=_ids(unpicked),
            refusal=refusal_sentence(errors),
        )
    submitted = _batch_schema.load(payload)
    return Press(
        line_ids=lines, batch=submitted_batch(submitted),
        item_count=submitted_item_count(submitted), unpicked=_ids(unpicked), refusal=None,
    )


def saved(
    press: Press, view: ReconcileView,
    outcome: BatchOutcome, offers: "Mapping[int, AlwaysOffer]",
) -> Answer:
    """Return what the lines are told once the acts have run.

    Args:
        press: The press.
        view: What the page was showing.
        outcome: What each act came to.
        offers: The rule each saved line could become.

    Returns:
        The :class:`Answer`.  A line refused alone does not stop the others.
    """
    return Answer(
        line_ids=press.line_ids,
        echo=FormEcho(
            refused_adds=refused_adds(press.batch, outcome),
            refused_transfers=refused_transfers(press.batch, outcome),
            **_matches(refused_matches(press.batch, outcome), view),
            reasons={
                **dict.fromkeys(press.unpicked, _NOTHING_PICKED),
                **refusal_reasons(outcome),
            },
        ),
        offers=offers,
    )


def nothing_saved(press: Press, view: ReconcileView, sentence: str) -> Answer:
    """Return what the lines are told when none of the press was saved.

    Args:
        press: The press.
        view: What the page was showing.
        sentence: Why.

    Returns:
        The :class:`Answer`: every line says so, and keeps what was picked where the form
        could be read.
    """
    batch = press.batch
    return Answer(
        line_ids=press.line_ids,
        echo=FormEcho(
            refused_adds=() if batch is None else batch.creations + batch.incomes,
            refused_transfers=() if batch is None else batch.transfers,
            **_matches(() if batch is None else batch.matches, view),
            reasons=dict.fromkeys(press.line_ids, sentence),
        ),
        was_refused=True,
    )


def as_asked(view: ReconcileView) -> FormEcho:
    """Return what a page that answers no press is drawn from: the line it was asked to open."""
    return FormEcho(**_matches((), view))


def _matches(
    refused: "tuple[MatchSubmission, ...]", view: ReconcileView,
) -> dict:
    """Return what is known of the lists of his items a page draws, as the echo holds it.

    Args:
        refused: Every match the press asked for that was not saved.
        view: What the page was showing, whose open line keeps its ticks where that was the
            line pressed.

    Returns:
        ``opened``, ``refused_matches`` and ``reach``.
    """
    return {
        "opened": None if view.opened is None else OpenedAsk(
            line_id=view.opened,
            submitted=next(
                (match for match in refused if view.opened in match.line_ids), None,
            ),
        ),
        "refused_matches": refused,
        # htmx runs only where script does, and a list with no script to search it holds every
        # item (ruling R-BI1).
        "reach": (
            MatchReach.THE_PERIOD if request.headers.get("HX-Request")
            else MatchReach.EVERY_ROW
        ),
    }
