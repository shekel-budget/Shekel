"""What ``RowId`` reads as an id and what it refuses: each spelling ``fields.Integer`` accepted,
the bounds of an id column, and the field as a real schema declares it.
"""

import pytest
from marshmallow import ValidationError, fields

from app.schemas.validation._helpers import RowId
from app.schemas.validation.transactions import TransactionCreateSchema
from tests._empty import EMPTY_DICT
from tests._test_helpers import leftover_answer_for


class TestTheFieldRefusesWhatIntegerAccepted:
    """The measured gap between ``fields.Integer`` and a row id."""

    #: Each spelling ``fields.Integer`` reads as an id, with what it reads it
    #: as.  Kept as data so the "Integer really did accept this" premise and
    #: the "RowId refuses it" assertion cannot drift apart.
    LAX_SPELLINGS = (
        ("١٢", 12),      # Arabic-Indic: a whole second alphabet of ids
        ("１２", 12),     # Fullwidth
        (" 12 ", 12),    # int() strips surrounding whitespace
        ("+12", 12),     # int() accepts an explicit sign
        ("1_0", 10),     # PEP 515 underscore separators
        ("007", 7),      # unboundedly many spellings per row
        ("-5", -5),      # names no row
        ("0", 0),        # names no row
    )

    @pytest.mark.parametrize("spelling,integer_reads_it_as", LAX_SPELLINGS)
    def test_integer_accepted_it_and_row_id_does_not(
        self, spelling, integer_reads_it_as,
    ):
        """Both halves asserted together: the defect, then its closure.

        Asserting only the refusal would leave the test passing against a
        world where ``fields.Integer`` had never been lax -- and the whole
        justification for 73 declaration changes is that it was.
        """
        assert fields.Integer().deserialize(spelling) == integer_reads_it_as

        with pytest.raises(ValidationError):
            RowId().deserialize(spelling)

    def test_a_digit_run_past_the_conversion_limit_is_a_field_error(self):
        """Long ASCII digits are a validation error, not a 500.

        ``fields.Integer`` already caught this one, so the field is not
        closing a crash here -- it is giving the same answer through the
        same path as every other malformed id.
        """
        import sys  # pylint: disable=import-outside-toplevel

        oversized = "1" * (sys.get_int_max_str_digits() + 1)
        with pytest.raises(ValidationError):
            RowId().deserialize(oversized)

    def test_the_canonical_spelling_still_loads(self):
        """The id every template emits is unaffected."""
        assert RowId().deserialize("12") == 12
        assert RowId().deserialize("1") == 1

    def test_an_already_typed_integer_is_not_a_spelling(self):
        """A programmatic payload carries a number, not a rendering of one.

        Nothing to normalise, so it goes through ``Integer`` -- but the
        row-id FLOOR still applies, because a value below it names no row
        however it arrived.
        """
        assert RowId().deserialize(12) == 12
        for below_floor in (0, -5):
            with pytest.raises(ValidationError):
                RowId().deserialize(below_floor)

    def test_the_id_column_ceiling_applies_on_both_paths(self):
        """A value no ``id`` column holds names no row, however it arrives.

        Plan step balance:X-dj: psycopg 3 binds an id with a server-side
        ``::INTEGER`` cast, so a number above
        :data:`~app.utils.digit_strings.MAX_INTEGER_COLUMN` that reached a
        query would be refused by the cast as a 500 rather than matching no
        row.  The ceiling itself still loads.
        """
        from app.utils.digit_strings import (  # pylint: disable=import-outside-toplevel
            MAX_INTEGER_COLUMN,
        )

        assert RowId().deserialize(MAX_INTEGER_COLUMN) == MAX_INTEGER_COLUMN
        assert RowId().deserialize(str(MAX_INTEGER_COLUMN)) == MAX_INTEGER_COLUMN
        for beyond in (MAX_INTEGER_COLUMN + 1, str(MAX_INTEGER_COLUMN + 1)):
            with pytest.raises(ValidationError):
                RowId().deserialize(beyond)

    def test_a_non_integral_number_is_refused_rather_than_truncated(self):
        """``1.9`` does not name row 1.

        The second adversarial review's finding: ``Integer`` TRUNCATES, so a
        JSON body of ``{"account_id": 1.9}`` named row 1 -- the same defect
        as ``"007"`` naming row 7, on the non-string path, in the field
        whose deliverable is one spelling per id.  ``1.0`` is accepted
        because it names row 1 exactly.
        """
        from decimal import Decimal  # pylint: disable=import-outside-toplevel

        for truncating in (1.9, 0.5, Decimal("3.7")):
            with pytest.raises(ValidationError):
                RowId().deserialize(truncating)
        assert RowId().deserialize(1.0) == 1

    def test_dumping_never_raises_a_raw_value_error(self):
        """The strictness is on LOAD only, and this is why it must be.

        marshmallow calls ``_format_num`` from ``_serialize`` OUTSIDE the
        ``_validated`` try/except, so a rule expressed there escapes as a
        raw ``ValueError`` when a schema dumps -- not a ``ValidationError``
        any caller is prepared for.  A first build of this field put the
        rule in ``_format_num`` and an adversarial review demonstrated it on
        ``dump(0)``.  Dumping renders the application's OWN rows; there is
        no submitted spelling to police.
        """
        from marshmallow import Schema  # pylint: disable=import-outside-toplevel

        class _Dumper(Schema):
            """A schema carrying one row-id field, for the dump path."""

            account_id = RowId()

        for value in (12, 0, -5, "007", None):
            # Must not raise; the assertion is the absence of an exception.
            _Dumper().dump({"account_id": value})

    def test_a_boolean_is_refused(self):
        """``True`` is an ``int`` subclass and would otherwise read as row 1.

        Marshmallow's own ``_validated`` short-circuits booleans ahead of
        the field, which is why this holds; asserted so a future override of
        that method cannot quietly reopen it.
        """
        for value in (True, False):
            with pytest.raises(ValidationError):
                RowId().deserialize(value)


class TestTheFieldIsWiredIntoRealSchemas:
    """The field only matters where it is actually declared."""

    def test_a_real_schema_refuses_a_respelled_account_id(self):
        """End to end through a schema a route really loads.

        The unit assertions above grade the field in isolation; this grades
        the wiring, which is the part a 73-declaration sweep can get wrong.
        """
        errors = TransactionCreateSchema().validate({
            "account_id": "١",
            "pay_period_id": "1",
            "scenario_id": "1",
            "category_id": "1",
            "transaction_type_id": "1",
            "leftover_answer_id": leftover_answer_for(),
            "name": "Test",
            "estimated_amount": "10.00",
        })
        assert "account_id" in errors

    def test_the_same_payload_loads_with_the_canonical_spelling(self):
        """The control for the test above: only the spelling differs.

        Without it, that test would pass against a schema that rejected the
        payload for some unrelated reason.
        """
        errors = TransactionCreateSchema().validate({
            "account_id": "1",
            "pay_period_id": "1",
            "scenario_id": "1",
            "category_id": "1",
            "transaction_type_id": "1",
            "leftover_answer_id": leftover_answer_for(),
            "name": "Test",
            "estimated_amount": "10.00",
        })
        assert errors == EMPTY_DICT
