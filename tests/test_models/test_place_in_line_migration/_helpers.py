"""The migration under test, loaded once, and a stored rule as its backfill reads it."""

from types import SimpleNamespace

from app.extensions import db
from tests._test_helpers import (
    give_the_rules_their_sets_again,
    load_migration_module,
    put_the_terms_back_on_the_rule,
    run_migration_callable,
)

#: The revision's file, loaded by path: ``migrations/versions`` is no package.
MIGRATION_FILE = "6b51949c2c1b_an_occurrence_is_known_by_its_place.py"

#: The loaded module, whose frozen walk and backfill the tests drive.
PLACES = load_migration_module(MIGRATION_FILE)

#: The two newest of all, oldest first: the one that dropped the date key :data:`PLACES`
#: narrowed (task#8006), and the one that holds a plan with no first day to an amount of its own
#: (task#8007).
_WHO_WROTE_IT = tuple(load_migration_module(name) for name in (
    "d27c9e41b6f0_a_plan_says_who_wrote_it.py",
    "8c3f5a7e19d4_a_plan_no_schedule_wrote_keeps_its_own_amount.py",
))

#: The later revisions whose statements name a rule's place, oldest first: where its repeat
#: began, and what its end is held to.  ``b3e7d14a9c52``, above both, moved the place and
#: the rest of a rule's terms to a table of their own.
_ABOVE_THE_PLACES = tuple(load_migration_module(name) for name in (
    "a4c81f0e6d25_a_rule_says_where_its_repeat_began.py",
    "d35977b39d66_an_end_may_come_before_dates_that_moved.py",
))


def below_the_places():
    """Step the schema down to before :data:`PLACES`, newest first.  Commits."""
    for revision in reversed(_WHO_WROTE_IT):
        run_migration_callable(revision.downgrade, db.session)
    put_the_terms_back_on_the_rule(db.session)
    for revision in (*reversed(_ABOVE_THE_PLACES), PLACES):
        run_migration_callable(revision.downgrade, db.session)


def back_to_head():
    """Step it up again, oldest first.  Commits."""
    for revision in (PLACES, *_ABOVE_THE_PLACES):
        run_migration_callable(revision.upgrade, db.session)
    give_the_rules_their_sets_again(db.session)
    for revision in _WHO_WROTE_IT:
        run_migration_callable(revision.upgrade, db.session)


#: The id every hand-built rule carries, which a refusal names.
RULE_ID = 41


def rule_of(  # pylint: disable=too-many-arguments
    unit, starts_on, *, interval_n=1, months_per_unit=None, nominal_day=None,
    weekday_reading=None, max_per_month=None, history_opens_on=None, card_id=None,
):
    """Return one rule as the backfill's SELECT reads it, built by hand.

    The migration's walks take a row of that SELECT; a namespace with the same names is
    that row, so the frozen walk is graded on exactly the values a stored rule hands it.

    Pylint: ``too-many-arguments`` (10/5) -- one keyword per column the SELECT reads, each
    defaulting to what a plain monthly bill stores.

    Args:
        unit: ``ref.recurrence_units.name``: ``month``, ``year``, ``week``, ``period`` or
            ``due_date``.
        starts_on: The rule's ``starts_on``.
        interval_n: Units between occurrences.
        months_per_unit: The unit's ``months_per_unit`` (1 a month, 12 a year, else
            ``None``).
        nominal_day: The day a clamped first month means.
        weekday_reading: ``from_start``, ``from_end`` or ``None``.
        max_per_month: The per-month ceiling.
        history_opens_on: The day its owner's paychecks are said to have begun.
        card_id: The card a due-date repeat pays.

    Returns:
        The row.
    """
    return SimpleNamespace(
        id=RULE_ID, transaction_template_id=7, transfer_template_id=None,
        user_id=3, unit_name=unit, months_per_unit=months_per_unit,
        interval_n=interval_n, starts_on=starts_on, nominal_day=nominal_day,
        weekday_reading=weekday_reading, max_per_month=max_per_month,
        history_opens_on=history_opens_on, to_account_id=card_id,
    )
