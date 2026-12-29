"""One door for every press that undoes matches: it asks first, then does what it said.

Undo on the Reconcile page and on the statements page, Remove on a bank line and Delete on an
import (step#7253, ruling#7558).  Each button posts what it is about and is answered with a
question listing what will change; the question's own button posts the same again with the
question's code, and that press does it.

**The question IS the act, done and taken back**, so it cannot list anything the press will not
do.  The act runs, what each item became is read as every page reads it, the words are made, and
the transaction is rolled back.  What the act would have logged is dropped with it
(:func:`~app.utils.log_events.business_events_held`).

**A press does what its question said or nothing.**  It runs the act, makes its own question and
compares the two codes: anything that changed in between, in another tab or on the other
account, leaves different words, and the press is refused and rolled back.

**Asking is a POST like doing**, because it writes before it takes back: a GET's transaction is
read-only and holds no lock (:mod:`app.db_transaction`).  So one address and one form serve
both, and a press that has seen no question is asked one.  With scripting off the question is a
page of its own instead of a dialog.

Route-layer module (leading underscore = route-internal), beside :mod:`._statement_doors`, whose
story of a refusal and a receipt the press tells.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from flask import Response, render_template, request
from flask_login import current_user

from app.exceptions import ValidationError
from app.extensions import db
from app.routes.accounts._statement_doors import (
    StatementDoorContext,
    log_refusal,
    refusal_sentence,
    run_statement_door,
)
from app.routes.accounts._undo_words import Question
from app.schemas.validation import form_payload
from app.schemas.validation.statements import UndoSchema
from app.services.balance_at import BalanceContext
from app.services.statement_match import Became, UndoPlan, what_became
from app.utils.log_events import business_events_held


@dataclass(frozen=True)
class UndoPress:
    """One press that undoes matches.

    Attributes:
        word: What its button says: ``Undo``, ``Remove``, ``Delete``.
        schema: Its form's schema, one instance built at the caller's import.
        field: The form's id field, which names what the press is about.
        act: ``id -> result``.  The service call, which must not commit.
        question: ``result -> Question``.  Asked once the whole act is done and before it is
            saved, since it reads what each item became (:func:`became`).
        report: ``(result, Question) -> (message, category)``.  The receipt, after the save.
        door: What the press needs in order to fail well.
    """

    word: str
    schema: UndoSchema
    field: str
    act: Callable[[int], Any]
    question: Callable[[Any], Question]
    report: Callable[[Any, Question], tuple[str, str]]
    door: StatementDoorContext


def became(undone: UndoPlan) -> tuple[Became, ...]:
    """Return what each item *undone* names is now, for the signed-in owner.

    Args:
        undone: What the undo did.
    """
    return what_became(undone, BalanceContext.build(current_user.id))


def run_undo_door(press: UndoPress) -> Response | str:
    """Ask what *press* would do, or do what its question said.

    Args:
        press: The press.

    Returns:
        The question, as a dialog for htmx and a page without it, for a press that has asked
        none; for one that has, a redirect to where the door sends each outcome, with one
        flash: the receipt, or why nothing was done.
    """
    payload = form_payload(request.form, press.schema)
    errors = press.schema.validate(payload)
    if errors:
        return _drawn(press, refusal=refusal_sentence(errors))
    form = press.schema.load(payload)
    about, asked = form[press.field], form["asked"]
    if asked is None:
        return _ask(press, about)

    def do_as_asked() -> tuple[Any, Question, Callable[[], None]]:
        """Do it, unless it is no longer what was asked.

        Returns:
            What the act did, its question, and what writes the events it held.

        Raises:
            ValidationError: When the question it would ask now has other words.
        """
        with business_events_held() as write_events:
            result = press.act(about)
            question = press.question(result)
        if question.code != asked:
            raise ValidationError(
                f"This has changed since you were asked, so nothing was done.  Press "
                f"{press.word} again to see what it would do now."
            )
        return result, question, write_events

    def report(done: tuple[Any, Question, Callable[[], None]]) -> tuple[str, str]:
        """Write what the act said it did, now that it is saved, and return the receipt."""
        result, question, write_events = done
        write_events()
        return press.report(result, question)

    return run_statement_door(press.door, do_as_asked, report)


def _ask(press: UndoPress, about: int) -> str:
    """Return what *press* would do, by doing it and taking it back.

    Args:
        press: The press.
        about: The id it names.
    """
    question = refusal = None
    try:
        with business_events_held():
            question = press.question(press.act(about))
    except press.door.refusal as exc:
        refusal = str(exc)
        log_refusal(press.door.logger, exc)
    finally:
        db.session.rollback()
    return _drawn(press, about=about, question=question, refusal=refusal)


def _drawn(
    press: UndoPress, *, about: int | None = None,
    question: Question | None = None, refusal: str | None = None,
) -> str:
    """Return the question, or why there is none, as this browser takes it.

    Args:
        press: The press.
        about: The id it names.
        question: The question.
        refusal: Why the act is refused, in its place.
    """
    return render_template(
        "accounts/_undo_question_modal.html" if request.headers.get("HX-Request")
        else "accounts/undo_question.html",
        press=press, about=about, question=question, refusal=refusal,
        # This address again, with the view the page was showing in its query string.
        action=request.full_path.rstrip("?"),
    )
