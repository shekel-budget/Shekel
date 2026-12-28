"""The answers a form gives about transfers, one radio pair to a question.

Each posts under a prefix and the transfer's id, and its value names the balance it is about.
A transfer can be asked about the opening of both its accounts, so those names end in the
balance's id (:func:`answers_of_openings`).
The list "Has your bank taken these yet?" (:mod:`.reconcile`) reads both of its kinds here, and
the edit page's opening (:mod:`.opening`) what it asks as that is typed again.
"""

from collections.abc import Callable, Iterable

from werkzeug.datastructures import MultiDict

from app.services.transfer_service import BalanceAnswer
from app.utils.digit_strings import parse_row_id


def by_transfer(
    pairs: "Iterable[tuple[int, BalanceAnswer]]",
) -> dict[int, tuple[BalanceAnswer, ...]]:
    """Return ``{transfer id: its answers}`` of *pairs*, each a transfer and one answer.

    Args:
        pairs: The pairs, in the form's order.
    """
    answers = {}
    for transfer_id, answer in pairs:
        answers[transfer_id] = (*answers.get(transfer_id, ()), answer)
    return answers


def answers_of_openings(form: MultiDict, prefix: str) -> dict[int, tuple[BalanceAnswer, ...]]:
    """Return ``{transfer id: answers}`` about what its accounts were opened with (step#7251).

    Args:
        form: The submitted ``request.form``.
        prefix: What the fields' names begin with, before the transfer's id and the balance's.
    """
    pairs = []
    for field, raw in form.items(multi=True):
        if not field.startswith(prefix):
            continue
        transfer_id = parse_row_id(field[len(prefix):].partition("-")[0])
        answer = BalanceAnswer.read(raw)
        if transfer_id is not None and answer is not None:
            pairs.append((transfer_id, answer))
    return by_transfer(pairs)


def answers_under[Answer](
    form: MultiDict, prefix: str, read: Callable[[str], Answer | None],
) -> dict[int, Answer]:
    """Return ``{transfer id: answer}`` for the fields *prefix* begins, the last of each winning.

    Args:
        form: The submitted ``request.form``.
        prefix: What the fields' names begin with, before the id.
        read: What reads a posted value, ``None`` where it spells no answer.  Such a one is
            dropped, and the save is then refused as unanswered where its question stands.
    """
    answers = {}
    for field, raw in form.items(multi=True):
        if not field.startswith(prefix):
            continue
        transfer_id = parse_row_id(field[len(prefix):])
        answer = read(raw)
        if transfer_id is not None and answer is not None:
            answers[transfer_id] = answer
    return answers
