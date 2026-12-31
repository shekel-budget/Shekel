"""
Shekel Budget App -- what the page "Can I afford it?" is asked with

Read off the page's address: the form sends itself there, and so does the dashboard's box,
which says an amount and nothing else.  So nothing is required, and what is left out is the
page's to fill in: with no amount it asks and does not answer.
"""

from decimal import Decimal

from marshmallow import fields, pre_load, validate

from app.schemas.validation._helpers import (
    _MONETARY_INPUT_CEILING,
    BaseSchema,
    RowId,
    _normalize_empty_inputs,
)
from app.schemas.validation._one_time_answer import OneTimeAnswerField


class PurchaseToTrySchema(BaseSchema):
    """A purchase somebody is thinking of.

    ``one_time_answer_id`` is the side of Unplanned he put it on before, which the form
    carries; ``switch_to`` is the button that puts it on the other, pressed now.
    """

    what = fields.String(
        load_default="",
        validate=validate.Length(max=100, error="Use 100 letters or fewer."),
    )
    amount = fields.Decimal(
        places=2,
        validate=validate.Range(
            min=Decimal("0.01"), max=_MONETARY_INPUT_CEILING,
            error="Type an amount from $0.01 to $10,000,000.00.",
        ),
        error_messages={
            "invalid": "Type an amount in dollars and cents, like 25.00.",
            "special": "Type an amount in dollars and cents, like 25.00.",
        },
    )
    day = fields.Date(error_messages={"invalid": "Pick a day."})
    account_id = RowId(error_messages={"invalid": "Pick what you'd pay with."})
    one_time_answer_id = OneTimeAnswerField()
    switch_to = OneTimeAnswerField()

    @pre_load
    def drop_what_was_left_blank(self, data, **_kwargs):
        """Read a box left empty as one not filled in."""
        return _normalize_empty_inputs(self, data)


__all__ = ["PurchaseToTrySchema"]
