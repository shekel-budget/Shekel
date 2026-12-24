"""Which answer for money left over a transaction may be given (step#6530).

The one statement of the rule every door that writes a definition asks: the
recurring form, the grid's add forms and a one-time item's card.  The database
holds the same rule as a key (``ref.leftover_answers_by_type``), the last line
no door is meant to reach.

Plain ids in, a sentence out: no query, no Flask.
"""

from app import ref_cache

#: What an expense stated with no answer reads.  Nothing is filled in for the
#: owner (ruling#6635, "4B": nothing picked, he chooses each time).
CHOOSE_WHAT_HAPPENS = "Choose what happens to money left over."

#: What income given an expense's answer reads.  Its forms never offer one, so
#: this is a crafted request's.
ONLY_AN_EXPENSE_HAS_LEFTOVERS = (
    "Only an expense can send money left over back to checking or carry it "
    "over. Income stays as it is until it arrives."
)


def leftover_answer_refusal(
    transaction_type_id: int, answer_id: int | None,
) -> str | None:
    """Return why *answer_id* may not be this type's answer, or ``None``.

    Args:
        transaction_type_id: The ``ref.transaction_types`` id of the definition.
        answer_id: The ``ref.leftover_answers`` id it would be stored with, or
            ``None`` when nothing was picked.

    Returns:
        The sentence to show, or ``None`` when the pair may be stored.  Income
        with nothing picked is allowed: it has one answer, which the door
        states for it.
    """
    if ref_cache.transaction_type_is_income(transaction_type_id):
        if ref_cache.leftover_answer_is_pooled(answer_id):
            return ONLY_AN_EXPENSE_HAS_LEFTOVERS
        return None
    return CHOOSE_WHAT_HAPPENS if answer_id is None else None


__all__ = [
    "CHOOSE_WHAT_HAPPENS",
    "ONLY_AN_EXPENSE_HAS_LEFTOVERS",
    "leftover_answer_refusal",
]
