"""What a form says of a one-time expense and the money set aside for them (step#6129).

The fields its popup and the grid's two add forms post, and the schema of the read that
draws an add form's answer again when its paycheck, account or type is changed.
"""

from marshmallow import validates_schema

from app import ref_cache
from app.schemas.validation._helpers import (
    BaseSchema,
    RowId,
    _RefEnumField,
    reject_figure_without_its_rendered_companion,
)

#: The key the forms post the answer under, which is the column it lands in.  Beside it
#: goes the answer the form was drawn with
#: (:func:`~app.utils.rendered_figure.as_rendered_field`).
ONE_TIME_ANSWER_KEY = "one_time_answer_id"


class OneTimeAnswerField(_RefEnumField):
    """A submitted ``ref.one_time_answers`` id, as its enum member."""

    _invalid_message = "Invalid answer."

    def _member_for(self, row_id):
        """Return the :class:`~app.enums.OneTimeAnswerEnum` member *row_id* names."""
        return ref_cache.one_time_answer_member(row_id)


class OneTimeAnswerSchema(BaseSchema):
    """The answer, and the one the form was drawn with, for a schema that takes it.

    A form that draws no answer posts neither, which says nothing of it.
    """

    one_time_answer_id = OneTimeAnswerField()
    one_time_answer_id_as_rendered = OneTimeAnswerField()

    @validates_schema
    def reject_an_answer_that_does_not_say_what_was_drawn(self, data, **_kwargs):
        """Refuse an answer with no rendered companion, as a figure is (ruling **R-JR**).

        One of the three is always picked, so alone it cannot be told from the one the
        form drew.
        """
        reject_figure_without_its_rendered_companion(data, ONE_TIME_ANSWER_KEY)


class OneTimeAnswerToAddSchema(OneTimeAnswerSchema):
    """Validates the read that draws an add form's answer for what the form says now."""

    account_id = RowId(required=True)
    pay_period_id = RowId(required=True)
    transaction_type_id = RowId(required=True)


__all__ = [
    "ONE_TIME_ANSWER_KEY",
    "OneTimeAnswerField",
    "OneTimeAnswerSchema",
    "OneTimeAnswerToAddSchema",
]
