"""What the Add Transaction window asks as it is filled in, and an amount added to a row."""

from marshmallow import fields, pre_load, validate

from app.schemas.validation._helpers import (
    RowId,
    _NON_NEGATIVE_MONETARY,
    _normalize_empty_inputs,
)
from app.schemas.validation._one_time_answer import OneTimeAnswerSchema

#: The longest an item's name, or a store's, can be (the columns' own length).
NAME_MAX_LENGTH = 200


class AddWindowSchema(OneTimeAnswerSchema):
    """Validates what the window's reads are sent: as much of its form as is filled in.

    Nothing is required.  The name is typed a letter at a time, and a form with no row settled
    has none of what follows one.  The amount is never sent: no read needs it.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Read a box left blank as one that says nothing."""
        return _normalize_empty_inputs(self, data)

    #: The account the page shows, whose bills and cards the window adds to.
    grid_account_id = RowId()
    pay_period_id = RowId()
    name = fields.String(validate=validate.Length(max=NAME_MAX_LENGTH))
    #: The row picked from the list, or of the empty cell pressed.
    item_id = RowId()
    #: Whether "New row" was pressed, whatever rows have the name.
    is_new = fields.Boolean(load_default=False)

    # What a new row's own boxes say.
    transaction_type_id = RowId()
    category_id = RowId()
    leftover_answer_id = RowId()
    companion_visible = fields.Boolean(load_default=False)

    # What a purchase's say.  The day comes with the one it was drawn with, blank where it was
    # drawn with none: another paycheck has its own, but for a day somebody typed.
    purchased_on = fields.Date()
    purchased_on_as_rendered = fields.Date()
    description = fields.String(validate=validate.Length(max=NAME_MAX_LENGTH))

    # The account of either, with the one it was drawn with: the row settled next has its own,
    # which only an account somebody picked takes the place of.
    account_id = RowId()
    account_id_as_rendered = RowId()


class AddToRowSchema(OneTimeAnswerSchema):
    """Validates an amount added to a row its owner has, by the window or an empty cell's box.

    What the amount is, a purchase or a plan of its own, is the row's to say and the paycheck's
    (:func:`app.services.adding_to_a_row.what_adding_does`), so the form says only which amount
    set aside it was drawn to take a purchase from, and none where it was drawn to take none.
    """

    @pre_load
    def strip_empty_strings(self, data, **_kwargs):
        """Map a blank ``takes_from_id`` to ``None``, and drop the other boxes left blank."""
        return _normalize_empty_inputs(self, data)

    item_id = RowId(required=True)
    pay_period_id = RowId(required=True)
    estimated_amount = fields.Decimal(
        required=True, places=2, as_string=True, validate=_NON_NEGATIVE_MONETARY,
    )
    #: Required, and blank where the form said of no amount that it takes this one: a form that
    #: leaves it out has not said what adding would do.
    takes_from_id = RowId(required=True, allow_none=True)

    # A purchase's own: the day, the account or card that paid, and the store.
    purchased_on = fields.Date()
    account_id = RowId()
    description = fields.String(validate=validate.Length(max=NAME_MAX_LENGTH))


__all__ = ["AddToRowSchema", "AddWindowSchema", "NAME_MAX_LENGTH"]
