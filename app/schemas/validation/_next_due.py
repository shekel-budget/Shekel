"""The "Next due" box an edit form asks its dates by (**ruling#5860**).

A create form's date is when a definition first happens.  An edit form's is the next
date something is due, so the place its box opened on travels with it, and what the
pair means is worked out against the definition's own rows
(:func:`~app.services.next_due.settle_next_due`), which no schema can see.
"""

from marshmallow import fields, validate

from app.schemas.validation._recurrence import RecurrenceFormFieldsMixin
from app.utils.digit_strings import MAX_INTEGER_COLUMN


class NextDueFieldsMixin(RecurrenceFormFieldsMixin):
    """What an UPDATE schema of a recurring definition adds to the recurrence controls.

    Shared by the two forms that render the box, a bill's and a transfer's.  A payroll
    line's edit keeps "Starts on" and does not take it.

    It extends the controls it adds to, so its :attr:`date_box_is_next_due` is always read
    before theirs: Python refuses a schema that lists the two the other way round.
    """

    #: The place in the schedule's line the box opened on, posted by a hidden input so
    #: that a date left alone is known for one even after that bill is paid in another
    #: tab.  Absent where the form keeps "Starts on", or where nothing more is due.
    next_due_place = fields.Integer(
        validate=validate.Range(min=1, max=MAX_INTEGER_COLUMN),
    )

    #: The place picked to take the date typed, from the ones the page offered.
    #: Which places those are is the save's to say, so an unlisted one is refused
    #: there (:func:`~app.services.next_due.settle_next_due`).
    next_due_taken_by = fields.Integer(
        validate=validate.Range(min=1, max=MAX_INTEGER_COLUMN),
    )

    #: See :attr:`~app.schemas.validation._recurrence.RecurrenceFormFieldsMixin
    #: .date_box_is_next_due`.
    date_box_is_next_due: bool = True


__all__ = ["NextDueFieldsMixin"]
