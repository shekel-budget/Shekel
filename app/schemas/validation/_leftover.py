"""What a form says happens to money left over in an expense (step#6530).

The field every form posts it in, and the rule the three forms that MAKE an
expense share: the recurring form, the grid's Add Transaction window and the
forms an empty grid cell opens.
"""

from marshmallow import ValidationError, post_load, validates_schema

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.schemas.validation._helpers import RowId
from app.utils.leftover import leftover_answer_refusal

#: The key the forms post it under, which is the column it lands in.
LEFTOVER_ANSWER_KEY = "leftover_answer_id"

#: The key the recurring form's "Starting with" posts: the ``budget.pay_periods``
#: id of the paycheck the answer starts from.
LEFTOVER_START_KEY = "leftover_start_period_id"

#: The key an envelope's card posts ONE paycheck's own answer under.  Beside it goes
#: the answer the card was drawn with (:func:`~app.utils.rendered_figure.as_rendered_field`).
PAYCHECK_ANSWER_KEY = "paycheck_leftover_answer_id"


class LeftoverAnswerField(RowId):
    """A submitted ``ref.leftover_answers`` id, refused when no answer has it.

    It hands back the id, where the recurrence form's axes hand back the enum
    member (:class:`~app.schemas.validation._helpers._RefEnumField`): what is
    submitted is written as it stands to the definition's column of the same
    name, and nothing between the form and that column reads the member.
    """

    def _deserialize(self, value, attr, data, **kwargs):
        """Return the id *value* names.

        Args:
            value: The submitted value.
            attr: The field name being loaded (marshmallow's contract).
            data: The whole payload being loaded (marshmallow's contract).
            **kwargs: Forwarded to :class:`RowId`.

        Returns:
            The id as an ``int``.

        Raises:
            ValidationError: *value* is no id, or no answer has it.
        """
        row_id = super()._deserialize(value, attr, data, **kwargs)
        if ref_cache.leftover_answer_member(row_id) is None:
            raise self.make_error("invalid", input=value)
        return row_id


class PaycheckAnswerField(LeftoverAnswerField):
    """An answer one paycheck may give for itself: back to checking, or carries over.

    A bill that will not be paid is Cancelled, never a choice about money left over
    (step#6530's Decision), so "Unpaid until paid" is refused.  The card offers the
    other two alone, so what is refused is a crafted request.  They are also all that the
    money set aside for one-time expenses may say (step#6129), and its form's field is this.
    """

    def _deserialize(self, value, attr, data, **kwargs):
        """Return the id *value* names, a pooled answer's.

        Args:
            value: The submitted value.
            attr: The field name being loaded (marshmallow's contract).
            data: The whole payload being loaded (marshmallow's contract).
            **kwargs: Forwarded to :class:`LeftoverAnswerField`.

        Returns:
            The id as an ``int``.

        Raises:
            ValidationError: *value* names no answer, or not one of the two.
        """
        row_id = super()._deserialize(value, attr, data, **kwargs)
        if not ref_cache.leftover_answer_is_pooled(row_id):
            raise self.make_error("invalid", input=value)
        return row_id


class LeftoverAnswerFieldsMixin:
    """The field, and its rule, for a schema that also loads the type.

    An expense must say what happens to its leftover money, and nothing is
    filled in for one that does not (ruling#6635).  Income has the one answer
    it may have, so its forms show no control and this states it for them.
    """

    #: Whether an expense with nothing picked is refused HERE.  An update may
    #: leave the field out, meaning "as it is": only its route holds the stored
    #: answer that says whether there is one
    #: (``routes/templates/_validation.validate_template_form``).
    leftover_answer_is_required = True

    leftover_answer_id = LeftoverAnswerField()

    @validates_schema
    def validate_leftover_answer(self, data, **_kwargs):
        """Refuse an answer the type may not have, or an expense with none.

        Raises:
            ValidationError: On the ``leftover_answer_id`` field, with
                :func:`~app.utils.leftover.leftover_answer_refusal`'s sentence.
        """
        type_id = data.get("transaction_type_id")
        answer_id = data.get(LEFTOVER_ANSWER_KEY)
        if type_id is None:
            return
        if answer_id is None and not self.leftover_answer_is_required:
            return
        refusal = leftover_answer_refusal(type_id, answer_id)
        if refusal is not None:
            raise ValidationError(refusal, LEFTOVER_ANSWER_KEY)

    @post_load
    def state_the_answer_of_income(self, data, **_kwargs):
        """Give income its one answer, "Unpaid until paid"."""
        type_id = data.get("transaction_type_id")
        if type_id is not None and ref_cache.transaction_type_is_income(type_id):
            data[LEFTOVER_ANSWER_KEY] = ref_cache.leftover_answer_id(
                LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
            )
        return data


__all__ = [
    "LEFTOVER_ANSWER_KEY",
    "LEFTOVER_START_KEY",
    "PAYCHECK_ANSWER_KEY",
    "LeftoverAnswerField",
    "LeftoverAnswerFieldsMixin",
    "PaycheckAnswerField",
]
