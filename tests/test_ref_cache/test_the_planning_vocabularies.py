"""The planning vocabularies resolve and match their rows: goal modes, income units and the
two-axis recurrence vocabulary.
"""

import pytest

from app import ref_cache, ref_loader
from app.enums import (
    BusinessDayShiftEnum,
    GoalModeEnum,
    IncomeUnitEnum,
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
)
from app.models.ref import BusinessDayShift, GoalMode, IncomeUnit, PeriodPlacement, RecurrenceUnit


class TestGoalModeRefCache:
    """Tests for ref_cache goal mode ID resolution."""

    def test_goal_mode_ref_cache(self, app, db):
        """ref_cache.goal_mode_id() returns distinct positive integers
        for both GoalModeEnum members (FIXED and INCOME_RELATIVE).
        """
        with app.app_context():
            fixed_id = ref_cache.goal_mode_id(GoalModeEnum.FIXED)
            income_relative_id = ref_cache.goal_mode_id(GoalModeEnum.INCOME_RELATIVE)

            assert isinstance(fixed_id, int), (
                f"goal_mode_id(FIXED) returned {type(fixed_id)}, expected int"
            )
            assert isinstance(income_relative_id, int), (
                f"goal_mode_id(INCOME_RELATIVE) returned {type(income_relative_id)}, expected int"
            )
            assert fixed_id > 0, f"FIXED id should be positive, got {fixed_id}"
            assert income_relative_id > 0, (
                f"INCOME_RELATIVE id should be positive, got {income_relative_id}"
            )
            assert fixed_id != income_relative_id, (
                f"FIXED and INCOME_RELATIVE should have different IDs, both are {fixed_id}"
            )

    def test_goal_mode_enum_matches_db(self, app, db):
        """Every GoalModeEnum member has a corresponding database row,
        and every database row has a corresponding enum member.
        No extra rows, no missing rows.
        """
        with app.app_context():
            db_rows = db.session.query(GoalMode).all()
            db_names = {row.name for row in db_rows}
            enum_values = {member.value for member in GoalModeEnum}

            assert db_names == enum_values, (
                f"GoalMode DB rows {db_names} do not match "
                f"GoalModeEnum values {enum_values}"
            )
            assert len(db_rows) == len(GoalModeEnum), (
                f"GoalMode has {len(db_rows)} rows but GoalModeEnum has "
                f"{len(GoalModeEnum)} members"
            )


class TestIncomeUnitRefCache:
    """Tests for ref_cache income unit ID resolution."""

    def test_income_unit_ref_cache(self, app, db):
        """ref_cache.income_unit_id() returns distinct positive integers
        for both IncomeUnitEnum members (PAYCHECKS and MONTHS).
        """
        with app.app_context():
            paychecks_id = ref_cache.income_unit_id(IncomeUnitEnum.PAYCHECKS)
            months_id = ref_cache.income_unit_id(IncomeUnitEnum.MONTHS)

            assert isinstance(paychecks_id, int), (
                f"income_unit_id(PAYCHECKS) returned {type(paychecks_id)}, expected int"
            )
            assert isinstance(months_id, int), (
                f"income_unit_id(MONTHS) returned {type(months_id)}, expected int"
            )
            assert paychecks_id > 0, f"PAYCHECKS id should be positive, got {paychecks_id}"
            assert months_id > 0, f"MONTHS id should be positive, got {months_id}"
            assert paychecks_id != months_id, (
                f"PAYCHECKS and MONTHS should have different IDs, both are {paychecks_id}"
            )

    def test_income_unit_enum_matches_db(self, app, db):
        """Every IncomeUnitEnum member has a corresponding database row,
        and every database row has a corresponding enum member.
        No extra rows, no missing rows.
        """
        with app.app_context():
            db_rows = db.session.query(IncomeUnit).all()
            db_names = {row.name for row in db_rows}
            enum_values = {member.value for member in IncomeUnitEnum}

            assert db_names == enum_values, (
                f"IncomeUnit DB rows {db_names} do not match "
                f"IncomeUnitEnum values {enum_values}"
            )
            assert len(db_rows) == len(IncomeUnitEnum), (
                f"IncomeUnit has {len(db_rows)} rows but IncomeUnitEnum has "
                f"{len(IncomeUnitEnum)} members"
            )


class TestTwoAxisRecurrenceRefCache:
    """The two-axis recurrence vocabulary resolves (redesign step R2a).

    ``ref.recurrence_units`` / ``ref.period_placements`` /
    ``ref.business_day_shifts`` are the tables the redesign expresses a rule
    in: ``every <interval_n> <unit>``, placed onto a pay period by
    ``<placement>``, with a weekend/holiday ``<shift>``.  Nothing reads them
    until step R2b adds the FKs, so what these tests protect is the dual-seed
    contract: the migration seeded rows whose ``name`` matches every enum
    ``.value``, and ``ref_cache`` resolves each to a distinct positive ID.

    The parity is asserted per-table and in BOTH directions (no missing row,
    no extra row) because a value present in the enum but absent from the
    table is a fatal ``RuntimeError`` at app start, and a row present in the
    table but absent from the enum is a value no reader can ever resolve.
    """

    def test_recurrence_unit_ids_are_distinct_and_positive(self, app, db):
        """Every RecurrenceUnitEnum member resolves to its own positive ID.

        A collision here would silently collapse two cadences onto one row --
        e.g. ``month`` and ``year`` resolving to the same ID would make an
        annual rule generate monthly, which is 12x the money.
        """
        with app.app_context():
            ids = {
                member: ref_cache.recurrence_unit_id(member)
                for member in RecurrenceUnitEnum
            }
            for member, unit_id in ids.items():
                assert isinstance(unit_id, int) and unit_id > 0, (
                    f"recurrence_unit_id({member.name}) must be a positive "
                    f"int, got {unit_id!r}"
                )
            assert len(set(ids.values())) == len(RecurrenceUnitEnum), (
                f"RecurrenceUnitEnum members must have distinct IDs; got {ids}"
            )

    def test_period_placement_ids_are_distinct_and_positive(self, app, db):
        """Every PeriodPlacementEnum member resolves to its own positive ID.

        The two placements are the ONLY difference between today's Monthly and
        Monthly First patterns, so a collision would merge two user-visible
        behaviours into one.
        """
        with app.app_context():
            ids = {
                member: ref_cache.period_placement_id(member)
                for member in PeriodPlacementEnum
            }
            for member, placement_id in ids.items():
                assert isinstance(placement_id, int) and placement_id > 0, (
                    f"period_placement_id({member.name}) must be a positive "
                    f"int, got {placement_id!r}"
                )
            assert len(set(ids.values())) == len(PeriodPlacementEnum), (
                f"PeriodPlacementEnum members must have distinct IDs; got {ids}"
            )

    def test_business_day_shift_ids_are_distinct_and_positive(self, app, db):
        """Every BusinessDayShiftEnum member resolves to its own positive ID.

        ``none`` colliding with ``prior`` or ``next`` would move a bill's cash
        date off the day the user chose.
        """
        with app.app_context():
            ids = {
                member: ref_cache.business_day_shift_id(member)
                for member in BusinessDayShiftEnum
            }
            for member, shift_id in ids.items():
                assert isinstance(shift_id, int) and shift_id > 0, (
                    f"business_day_shift_id({member.name}) must be a positive "
                    f"int, got {shift_id!r}"
                )
            assert len(set(ids.values())) == len(BusinessDayShiftEnum), (
                f"BusinessDayShiftEnum members must have distinct IDs; "
                f"got {ids}"
            )

    def test_recurrence_unit_enum_matches_db(self, app, db):
        """``ref.recurrence_units`` holds exactly the enum's values."""
        with app.app_context():
            db_names = {row.name for row in db.session.query(RecurrenceUnit).all()}
            enum_values = {member.value for member in RecurrenceUnitEnum}
            assert db_names == enum_values, (
                f"RecurrenceUnit DB rows {sorted(db_names)} do not match "
                f"RecurrenceUnitEnum values {sorted(enum_values)}"
            )

    def test_period_placement_enum_matches_db(self, app, db):
        """``ref.period_placements`` holds exactly the enum's values."""
        with app.app_context():
            db_names = {row.name for row in db.session.query(PeriodPlacement).all()}
            enum_values = {member.value for member in PeriodPlacementEnum}
            assert db_names == enum_values, (
                f"PeriodPlacement DB rows {sorted(db_names)} do not match "
                f"PeriodPlacementEnum values {sorted(enum_values)}"
            )

    def test_business_day_shift_enum_matches_db(self, app, db):
        """``ref.business_day_shifts`` holds exactly the enum's values."""
        with app.app_context():
            db_names = {
                row.name for row in db.session.query(BusinessDayShift).all()
            }
            enum_values = {member.value for member in BusinessDayShiftEnum}
            assert db_names == enum_values, (
                f"BusinessDayShift DB rows {sorted(db_names)} do not match "
                f"BusinessDayShiftEnum values {sorted(enum_values)}"
            )

    def test_ref_cache_fails_on_missing_recurrence_unit(self, app, db):
        """``ref_loader.load()`` raises when a recurrence-unit row is missing.

        Proves the enum<->seed parity gate fires for the new vocabulary
        exactly as it does for the long-standing Status table: deleting the
        ``month`` row leaves ``RecurrenceUnitEnum.MONTH`` unresolvable, which
        must be a fatal startup error rather than a silent skip that would
        later surface as an unresolvable cadence mid-generation.
        """
        with app.app_context():
            month = (
                db.session.query(RecurrenceUnit).filter_by(name="month").one()
            )
            db.session.delete(month)
            db.session.flush()

            with pytest.raises(RuntimeError, match="MONTH"):
                ref_loader.load(db.session)

            # Roll back so other tests aren't affected, then re-init clean.
            db.session.rollback()
            ref_loader.load(db.session)
