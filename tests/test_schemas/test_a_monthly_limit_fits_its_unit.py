"""
Shekel Budget App -- which repeats a monthly limit goes with, at the schema door

``max_per_month`` beside each cadence unit, on every schema that takes a cadence.  Moved out
of ``test_recurrence_axis_fields.py`` at step#5216, whose task#6623 made it paychecks alone.
"""
import pytest
from marshmallow import ValidationError

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.schemas.validation import RECURRENCE_SUBMISSION_KEY, TemplateCreateSchema
from app.services.recurrence import UNSET
from tests.test_schemas.test_recurrence_axis_fields import (
    _A_FIRST_OCCURRENCE,
    _CADENCE_SCHEMAS,
)


class TestThePerMonthCeilingFitsTheUnit:
    """``max_per_month`` on the shared mixin (plan step salary:R15-a, ruling R-SAL29).

    The field's own ``Range(1, 32767)`` mirrors the column's floor and type.
    Which UNITS admit a ceiling is a two-field rule -- paychecks alone, whose
    first N of a month the owner's calendar names (ruling#6631) -- and
    :class:`~app.services.recurrence.RecurrenceSpec` refuses the pair as a
    broken invariant.  The submission's half of that rule is what turns a
    crafted POST into a field error naming the control rather than a flash.
    """

    @staticmethod
    def _cadence(unit: RecurrenceUnitEnum) -> dict[str, str]:
        """Return a complete cadence submission on *unit*, as a browser posts it."""
        return {
            "recurrence_unit": str(ref_cache.recurrence_unit_id(unit)),
            "recurrence_placement": str(
                ref_cache.period_placement_id(
                    PeriodPlacementEnum.CONTAINING_DATE,
                ),
            ),
            "interval_n": "1",
            "starts_on": _A_FIRST_OCCURRENCE.isoformat(),
        }

    @pytest.mark.parametrize("schema_label,schema_cls", _CADENCE_SCHEMAS)
    def test_a_ceiling_on_a_paycheck_cadence_loads_as_an_integer(
        self, app, schema_label, schema_cls,
    ):
        """Every paycheck at most 2 a month reaches the route as ``2``."""
        with app.app_context():
            loaded = schema_cls().load(
                {**self._cadence(RecurrenceUnitEnum.PERIOD), "max_per_month": "2"},
                partial=True,
            )

        assert loaded[RECURRENCE_SUBMISSION_KEY].cadence.max_per_month == 2, schema_label

    @pytest.mark.parametrize("schema_label,schema_cls", _CADENCE_SCHEMAS)
    @pytest.mark.parametrize(
        "unit", [RecurrenceUnitEnum.MONTH, RecurrenceUnitEnum.YEAR, RecurrenceUnitEnum.WEEK],
        ids=lambda unit: unit.value,
    )
    def test_a_ceiling_on_any_other_cadence_is_a_field_error(
        self, app, schema_label, schema_cls, unit,
    ):
        """Swept over all four schemas because the rule is inherited."""
        with app.app_context():
            with pytest.raises(ValidationError) as exc:
                schema_cls().load(
                    {**self._cadence(unit), "max_per_month": "2"},
                    partial=True,
                )

        assert exc.value.messages["max_per_month"] == [
            "A limit of so many a month goes with an item that repeats by paycheck. "
            "Clear the limit, or repeat it by paycheck."
        ], schema_label

    @pytest.mark.parametrize("value", ["0", "-1", "32768"])
    def test_the_columns_domain_is_mirrored(self, app, value):
        """Below one and above ``smallint`` are field errors, not flush errors."""
        with app.app_context():
            with pytest.raises(ValidationError) as exc:
                TemplateCreateSchema().load(
                    {
                        **self._cadence(RecurrenceUnitEnum.PERIOD),
                        "max_per_month": value,
                    },
                    partial=True,
                )

        assert exc.value.messages.keys() == {"max_per_month"}

    def test_an_empty_box_is_a_stated_none(self, app):
        """An enabled, empty control posts ``""`` and that reaches the route as ``None``.

        A present ``None`` is how the update door clears a stored ceiling;
        an absent key is a disabled control and leaves it alone.  The two must
        stay distinguishable, so the empty string maps to the first and never
        to the second.
        """
        with app.app_context():
            loaded = TemplateCreateSchema().load(
                {**self._cadence(RecurrenceUnitEnum.PERIOD), "max_per_month": ""},
                partial=True,
            )

        assert loaded[RECURRENCE_SUBMISSION_KEY].cadence.max_per_month is not UNSET
        assert loaded[RECURRENCE_SUBMISSION_KEY].cadence.max_per_month is None

    def test_no_ceiling_key_states_nothing(self, app):
        """A submission without the key loads without it: absence is preserved."""
        with app.app_context():
            loaded = TemplateCreateSchema().load(
                self._cadence(RecurrenceUnitEnum.MONTH), partial=True,
            )

        assert loaded[RECURRENCE_SUBMISSION_KEY].cadence.max_per_month is UNSET
