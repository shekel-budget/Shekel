"""
Shekel Budget App -- what the Taxes tab's refund form is asked with

The day each refund begins on, federal and state (step#7648).  The page's address carries one of
them while its owner is choosing, and the form carries both once they say yes, so neither is
required here: a refund with no day named is offered on its usual one
(:func:`app.services.tax_return_offer.refund_offer`), which also says which days can be picked.
"""

from marshmallow import fields, pre_load

from app.schemas.validation._helpers import BaseSchema, _normalize_empty_inputs


class RefundDaysSchema(BaseSchema):
    """The day picked for each refund, named for its return (``TaxReturnKindEnum``).

    ``None`` where its box was left empty, which is not a box that was not there.
    """

    federal_on = fields.Date(allow_none=True)
    state_on = fields.Date(allow_none=True)

    @pre_load
    def read_an_empty_box(self, data, **_kwargs):
        """Read a box left empty as no day."""
        return _normalize_empty_inputs(self, data)


__all__ = ["RefundDaysSchema"]
