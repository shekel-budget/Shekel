"""
Shekel Budget App -- What deleting a paycheck would really lose

The question both ends of the schedule ask of a row before its paycheck goes, split out
of :mod:`app.services.pay_period_gates` at task#5692, which left that module over 1,000
lines: would the schedule write this row back as it stands (:func:`regenerable`), and how
many of a paycheck's rows would it not (:func:`count_lost_items`).

**It counts only what is really lost** (**ruling#6242**): a rebuild keeps every bill with
a place in its schedule's line (:mod:`app.services.pay_period_lines`), so those are not in
its count, and an item entered by hand still is.  The gates decide; this reads.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import date

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services._recurrence_common import holds_a_note
from app.services.balance_at import definition_due_dates
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import authored_line, occurrences, resolve_line
from app.utils.balance_predicates import is_projected
from app.utils.leftover import leftover_setting_of

#: What :func:`regenerable` reads off a row of each table, loaded with it.
_REGENERABLE_READS = {
    Transaction: (
        Transaction.template, Transaction.carried_from, Transaction.leftover_choice,
    ),
    Transfer: (Transfer.template,),
}


def live_rows_of(
    model: type[Transaction] | type[Transfer], period_ids: Collection[int],
) -> list[Transaction | Transfer]:
    """Load *model*'s live rows in *period_ids*, each with what :func:`regenerable` reads.

    The ONE query shape :func:`count_lost_items` and
    :func:`app.services.pay_period_gates.gate_removable_head` load through, so the two
    cannot come to scope a period differently.  ``selectinload`` fetches every row's
    definition, and the envelopes carried into it, in one query each rather than one per
    row, since this runs over every period a truncate would drop.

    Args:
        model: ``Transaction`` or ``Transfer``.
        period_ids: The pay-period ids being deleted.

    Returns:
        The rows, :data:`_REGENERABLE_READS` loaded.
    """
    return (
        db.session.query(model)
        .options(*map(selectinload, _REGENERABLE_READS[model]))
        .filter(
            model.pay_period_id.in_(period_ids),
            model.is_deleted.is_(False),
        )
        .all()
    )


def count_lost_items(
    calendar: PayCalendar, period_ids: Collection[int],
    kept_ids: Mapping[type, Collection[int]] | None = None,
) -> int:
    """Count the live rows of *period_ids* the owner would lose with them.

    A row needs the owner's confirmation before its paycheck goes when no rule would
    write it back as it stands: a hand-entered row or one of a definition with no cadence
    (``recurs`` is ``False``), a manual override, one the owner wrote a note on, one an
    envelope of another paycheck was carried into (plan step ``balance:X-ax``), one with a
    deliberate non-Projected status
    (Cancelled: settled rows, and any holding a payment or purchase, are already
    hard-locked upstream), or one on a date its schedule does not give it
    (:class:`_GivenDates`).

    **Both tables LOAD their rows and ask each one** rather than restating "no rule would
    write it back" as a ``WHERE`` (finding **BAL-492**: the SQL said ``template_id IS
    NULL`` and counted a rule-less definition's row regenerable).  A transfer counts once.

    **A bill the owner deleted is not counted** (a Decision on step#5216): the count is of
    items they would lose, and that one comes back instead, wherever paychecks added later
    reach it.  Step#5217 stores the deletion with the schedule (finding#6270).

    Args:
        calendar: The owner's calendar as it stands, before anything goes.
        period_ids: The pay-period ids being deleted.
        kept_ids: ``{model: ids}`` of the rows a rebuild keeps, not asked about.

    Returns:
        The number of rows (transactions plus transfers) that would be lost.
    """
    kept = kept_ids or {}
    rows = [
        row for model in (Transaction, Transfer)
        for row in live_rows_of(model, period_ids)
        if row.id not in kept.get(model, ())
    ]
    given = _GivenDates(
        calendar,
        max((row.occurs_on for row in rows if row.occurs_on is not None), default=None),
    )
    return sum(1 for row in rows if not (regenerable(row) and given.to(row)))


def regenerable(row: Transaction | Transfer) -> bool:
    """Return whether regeneration would write *row* back as it stands.

    A Projected row of a repeating definition its owner never changed and that no envelope
    was carried into: the rule both destructive gates ask, stated once.  **A carry is not
    regenerable** (plan step ``balance:X-ax``, **ruling#3979**): a rule writes the row back
    at its own price, so the money rolled over from another paycheck would leave the plan
    unsaid.  A transfer is never carried into.

    **It does not see a payment or purchase, and no gate relies on it to**: truncate and
    regenerate refuse a period holding one upstream of their count (the lock classifier's
    ``HOLDS_MOVEMENT``, plan step ``credit_card:CC-5-4a-4``), and the head gate asks
    :func:`app.services.pay_period_locks.movements_held_in` beside it (ruling
    **R-PC115**).

    Args:
        row: A live ``Transaction`` or ``Transfer``.

    Returns:
        ``True`` when a rule would write the row back.
    """
    carried_into = isinstance(row, Transaction) and bool(row.carried_from)
    return as_its_rule_wrote_it(row) and not carried_into


def as_its_rule_wrote_it(row: Transaction | Transfer) -> bool:
    """Return whether *row* is a repeating definition's own, untouched since.

    The half of :func:`regenerable` that is about the OWNER: such a row was neither
    entered nor changed by them, so where it still cannot be written back, what holds it
    is the money carried into it.

    **An envelope the owner set differently for its paycheck is one they changed**
    (step#6530): the rule writes the row back and not the choice, which goes with the
    paycheck unless a rebuild keeps the bill
    (:func:`~app.services.paycheck_leftover_service.choose_again`).  A choice whose row is
    gone from the paycheck is not asked about: nothing is left there for it to speak of,
    and no screen shows it to be taken back (a Decision on step#6530).

    **So is a row they wrote a note on** (a Decision on step#5216): the note is on the row
    alone, so the one written back comes without it.

    Args:
        row: A live ``Transaction`` or ``Transfer``.

    Returns:
        ``True`` for a Projected row of a repeating definition that is no override, holds
        no note and has no choice of its own for money left over.
    """
    chosen = isinstance(row, Transaction) and row.leftover_choice_in_force is not None
    changed = row.is_override or chosen or holds_a_note(row)
    return row.recurs and is_projected(row) and not changed


@dataclass(frozen=True)
class _GivenDates:
    """The date each definition's schedule gives each place in its line.

    What "its schedule will write it back" rests on: every place its terms name, the ones
    from before its dates were changed included (step#5218).  A bill at a place no terms
    name any more, or on another day than its own terms', is known by its row alone, and
    once that is deleted nothing writes it so.

    Attributes:
        calendar: The owner's calendar, before the change.
        through: The latest date any asked row holds, or ``None`` when none holds one.
    """

    calendar: PayCalendar
    through: date | None
    _by_rule: dict[int, dict[int, date]] = field(default_factory=dict)

    def to(self, row: Transaction | Transfer) -> bool:
        """Return whether *row*'s schedule gives its place the very date it holds.

        Args:
            row: A live row of a definition that repeats.

        Returns:
            ``True`` too for a row with no date at all, written before a row kept the one
            it answers: its paycheck's own is written in its place.
        """
        if row.occurs_on is None:
            return True
        rule = row.template.recurrence_rule
        if rule.id not in self._by_rule:
            line = authored_line(rule)
            resolved = replace(
                resolve_line(line, self.calendar).as_envelopes_in(
                    leftover_setting_of(row.template).envelope_paychecks(),
                    self.calendar,
                ),
                due_dates=definition_due_dates(line, row.template, {}),
            )
            self._by_rule[rule.id] = {
                occurrence.place_in_line: occurrence.day for occurrence in occurrences(
                    resolved, self.calendar, through=self.through,
                )
            }
        return self._by_rule[rule.id].get(row.place_in_line) == row.occurs_on


__all__ = ["as_its_rule_wrote_it", "count_lost_items", "live_rows_of", "regenerable"]
