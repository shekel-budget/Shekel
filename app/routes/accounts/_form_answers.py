"""The answers a form gives about transfers, one radio pair to a transfer.

Each posts under a prefix and the transfer's id, and its value names the balance it is about.
The list "Has your bank taken these yet?" (:mod:`.reconcile`) reads both of its kinds here, and
the edit page's opening (:mod:`.opening`) what it asks as that is typed again.
"""

from collections.abc import Callable

from werkzeug.datastructures import MultiDict

from app.utils.digit_strings import parse_row_id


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
