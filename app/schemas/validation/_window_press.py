"""
Shekel Budget App -- What an item's window posts beside its boxes

A bill's window and a transfer's are each one form (step#5160), and both name the button
pressed, the paycheck pressed under Move and the day a payment moved in the same fields
(step#7758).  ``routes._popup_act`` is the one reader of all of them, and takes them out
before a door's field loop, none being a column.
"""

from marshmallow import fields, validates_schema

from app.schemas.validation._helpers import (
    BaseSchema,
    PopupAct,
    RowId,
    reject_figure_without_its_rendered_companion,
)


class WindowPressSchema(BaseSchema):
    """The fields, for the two schemas a window's save is loaded by."""

    # Which button was pressed: Paid and Received save the boxes, then settle the item;
    # "Put on credit card" saves them, then puts a bill on a card; Undo takes a paid
    # item's payment away and saves the item's boxes.  Absent on Save and Move, and from
    # the grid's quick edit.
    act = fields.Enum(PopupAct, by_value=True)

    # The paycheck pressed under Move.  Not ``pay_period_id``, which Edit's list posts
    # beside it: a box's value comes first in the request and would be the one read.
    move_to = RowId()

    # The day the money moved, one box for every button that records a payment, and the
    # day it was drawn with, by which a door tells one nobody touched (ruling **R-JR**).
    # A name of its own: as ``settled_on`` an untouched day would date a late bill put on
    # a card by today and not its due day.  An empty box loads as absent, a press that
    # named none; the companion is ``allow_none`` because the box is DRAWN empty where the
    # buttons date a payment on different days, and a day typed there is a day changed.
    moved_on = fields.Date()
    moved_on_as_rendered = fields.Date(allow_none=True)

    @validates_schema
    def reject_a_day_that_does_not_say_what_was_rendered(self, data, **_kwargs):
        """Refuse a ``moved_on`` with no rendered companion (step#5160, ruling **R-JR**).

        Alone it cannot be told from the day the window drew, which says nothing about a
        payment.
        """
        reject_figure_without_its_rendered_companion(data, "moved_on")
