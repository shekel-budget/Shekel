"""What an item says happens to money left over, paycheck by paycheck (step#6530).

:class:`LeftoverSetting` is the item's answer as a dated setting, and
:meth:`LeftoverSetting.answer_on` the one function that says the answer in force
on a paycheck, asked with that paycheck's FIRST day.  Every reader of the setting
asks it for the row's own paycheck, so a changed setting moves no earlier one.

:func:`leftover_answer_refusal` is which answer a type may have: the one
statement of the rule every door that writes a definition asks.  The database
holds the same rule as a key (``ref.leftover_answers_by_type``), the last line no
door is meant to reach.

Answers are ``ref.leftover_answers`` ids throughout, never enum members: a form
posts one, the columns hold one, and ``None`` states no answer.  No query, no
Flask.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from app import ref_cache
from app.utils.effective_dated import in_effect_on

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


@dataclass(frozen=True)
class LeftoverChange:
    """The answer changed, from one paycheck on.

    Attributes:
        effective_date: The first day of the paycheck it starts from.  Named as
            every dated series names it, so the one walk over them reads it
            (:func:`app.utils.effective_dated.in_effect_on`).
        answer_id: The ``ref.leftover_answers`` id from then on.
    """

    effective_date: date
    answer_id: int


@dataclass(frozen=True)
class EnvelopeTurn:
    """An item's rows begin, or stop, taking purchases, from one paycheck on.

    Attributes:
        effective_date: The first day of the paycheck it starts from.
        is_envelope: Whether rows take purchases from then on.
    """

    effective_date: date
    is_envelope: bool


@dataclass(frozen=True)
class EnvelopePaychecks:
    """In which paychecks an item's rows take purchases: yes or no, never which answer.

    All a schedule asks of a :class:`LeftoverSetting`
    (:meth:`LeftoverSetting.envelope_paychecks`).  Kept apart from it so that two
    items on one schedule share one resolution of it whenever their rows are the
    same kind in every paycheck
    (:meth:`~app.services.balance_at.BalanceContext.resolved_for`): one that goes
    back to checking and one that carries over do.

    Attributes:
        first: Whether rows take purchases before any turn.
        turns: Each change of that, oldest first.
    """

    first: bool = False
    turns: tuple[EnvelopeTurn, ...] = ()

    def on(self, payday: date) -> bool:
        """Return whether a row in the paycheck whose first day is *payday* takes purchases."""
        turn = in_effect_on(self.turns, payday)
        return self.first if turn is None else turn.is_envelope


@dataclass(frozen=True)
class LeftoverSetting:
    """An item's answer for money left over: what it began with, and each change.

    **A paycheck reads the latest change dated on or before its first day**, and
    the first answer before any.  So a setting changed from Dec 17's paycheck
    leaves Dec 3's as it was, though Dec 3's runs up to Dec 16.

    Attributes:
        first: The answer before any change, or ``None`` when none is stated: a
            transfer, or a form with nothing picked.  Such a setting takes no
            purchases on any day.
        changes: Each change, oldest first.  **One stays until its owner takes it
            back**, though an answer given since for an earlier paycheck makes it
            repeat the one before it (a Decision on step#6530): it is still what he
            said of that paycheck, and dropped in silence it would be gone when he
            put the earlier answer right.  A change of the paydays can drop one
            (:meth:`redated`).
    """

    first: int | None = None
    changes: tuple[LeftoverChange, ...] = ()

    def answer_on(self, payday: date) -> int | None:
        """Return the answer in force on the paycheck whose first day is *payday*."""
        change = in_effect_on(self.changes, payday)
        return self.first if change is None else change.answer_id

    def is_envelope_on(self, payday: date) -> bool:
        """Return whether a row in that paycheck takes purchases.

        Its answer is a pooled one, back to checking or carries over
        (:func:`~app.ref_cache.leftover_answer_is_pooled`).
        """
        answer = self.answer_on(payday)
        return answer is not None and ref_cache.leftover_answer_is_pooled(answer)

    def is_envelope_from(self, day: date) -> bool:
        """Return whether a row takes purchases in the paycheck holding *day* or any later one."""
        return self.is_envelope_on(day) or any(
            ref_cache.leftover_answer_is_pooled(change.answer_id)
            for change in self.changes if change.effective_date > day
        )

    def envelope_paychecks(self) -> EnvelopePaychecks:
        """Return in which paychecks a row takes purchases, without saying which answer."""
        first = self.first is not None and ref_cache.leftover_answer_is_pooled(self.first)
        turns: list[EnvelopeTurn] = []
        standing = first
        for change in self.changes:
            is_envelope = ref_cache.leftover_answer_is_pooled(change.answer_id)
            if is_envelope != standing:
                turns.append(EnvelopeTurn(change.effective_date, is_envelope))
            standing = is_envelope
        return EnvelopePaychecks(first=first, turns=tuple(turns))

    def stating(self, answer_id: int, payday: date) -> "LeftoverSetting":
        """Return this setting with *answer_id* from the paycheck starting *payday* on.

        It holds until the next change already set, which stays.  The answer that
        paycheck reads already changes nothing, and a change dated that very day goes
        when *answer_id* is the answer before it: that is how one is taken back.
        """
        if answer_id == self.answer_on(payday):
            return self
        without = replace(self, changes=tuple(
            change for change in self.changes if change.effective_date != payday
        ))
        if answer_id == without.answer_on(payday):
            return without
        return replace(self, changes=tuple(sorted(
            (*without.changes, LeftoverChange(payday, answer_id)),
            key=lambda change: change.effective_date,
        )))

    def correcting(self, answer_id: int, payday: date) -> "LeftoverSetting":
        """Return this setting with the entry that paycheck reads saying *answer_id*.

        The entry keeps its day, so the answer moves for every paycheck that
        reads it, earlier ones too.  Every other entry stays.
        """
        read = in_effect_on(self.changes, payday)
        if read is None:
            return replace(self, first=answer_id)
        return self.stating(answer_id, read.effective_date)

    def redated(self, day_taking: Callable[[date], date]) -> "LeftoverSetting":
        """Return this setting with each change on the day its paycheck has now (step#6852).

        **The latest first, and one that would land on or after the next goes** (a Decision
        on step#6852).  The next is what its owner last said of every paycheck from there on,
        and left on the day it has, this one would be read by a paycheck that took an earlier
        one's place.  That takes a change of how often they are paid, which can leave a
        change's day between two paydays.  While that never changes, none goes.

        Args:
            day_taking: The day a change is dated once the paydays have moved
                (:meth:`~app.services.payday_move.PaydayMove.day_taking`).

        Returns:
            The setting, its first answer as it was.
        """
        latest_first: list[LeftoverChange] = []
        for change in reversed(self.changes):
            day = day_taking(change.effective_date)
            if not latest_first or day < latest_first[-1].effective_date:
                latest_first.append(replace(change, effective_date=day))
        return replace(self, changes=tuple(reversed(latest_first)))


#: The setting of what has none: a transfer, a form with nothing picked.
NO_SETTING = LeftoverSetting()


def leftover_setting_of(definition: object) -> LeftoverSetting:
    """Return *definition*'s setting, or :data:`NO_SETTING` for a kind that has none.

    Args:
        definition: A transaction or transfer definition, stored or being typed.

    Returns:
        Its ``leftover_setting``.  A transfer has no such thing: its money
        arrives whole on the other account, so none is ever left over.
    """
    return getattr(definition, "leftover_setting", NO_SETTING)


__all__ = [
    "CHOOSE_WHAT_HAPPENS",
    "NO_SETTING",
    "ONLY_AN_EXPENSE_HAS_LEFTOVERS",
    "EnvelopePaychecks",
    "EnvelopeTurn",
    "LeftoverChange",
    "LeftoverSetting",
    "leftover_answer_refusal",
    "leftover_setting_of",
]
