"""What a transfer's forms post of which goals the money is for (step#7072)."""

from collections.abc import Mapping
from datetime import date

from marshmallow import ValidationError, fields, post_load, validate

from app.schemas.validation._helpers import (
    _EFFECTIVE_DATE_RANGE,
    _MONETARY_INPUT_CEILING,
    BaseSchema,
    RowId,
)
from app.services.goal_splits import PartWanted
from app.utils.digit_strings import parse_row_id

#: What a box posts where its owner splits the money, in place of a goal's id.
SPLIT = "split"


class GoalBoxSchema(BaseSchema):
    """Validates one account's box, as :func:`goal_box_said` reads it off a form.

    Loads what each goal gets, a tuple of :class:`~app.services.goal_splits.PartWanted`.  An
    amount typed for a goal counts only where the box says :data:`SPLIT`; one goal picked has
    all of it, and ``""`` is no goal.
    """

    picked = fields.String(required=True)
    left_to = RowId(allow_none=True, load_default=None)
    amounts = fields.Dict(
        keys=RowId(),
        values=fields.Decimal(
            places=2, validate=validate.Range(max=_MONETARY_INPUT_CEILING),
        ),
        load_default=dict,
    )

    @post_load
    def as_parts(self, data, **_kwargs) -> tuple[PartWanted, ...]:
        """Return the parts the box says."""
        if data["picked"] != SPLIT:
            if data["picked"] == "":
                return ()
            goal_id = parse_row_id(data["picked"])
            if goal_id is None:
                raise ValidationError("Choose a goal from the list.", "picked")
            return (PartWanted(goal_id, None),)
        left_to = data["left_to"]
        return (
            *(PartWanted(goal_id, amount) for goal_id, amount in data["amounts"].items()),
            *(() if left_to is None else (PartWanted(left_to, None),)),
        )


_SCHEMA = GoalBoxSchema()

#: The day a box's goals start, where they have one of their own.
_STARTS = fields.Date(validate=_EFFECTIVE_DATE_RANGE)


def goal_box_said(
    form: Mapping[str, str], side: str, account_id: int,
) -> tuple[PartWanted, ...] | None:
    """Return what *form* says of the goals of *account_id*, on the *side* the box is for.

    A form offering a choice of accounts holds a box for each that has more than one goal, so
    each field's name says its account and only the chosen account's is read.

    Args:
        form: The submitted form.
        side: ``"from"`` for the account the money leaves, ``"to"`` for the one it goes to.
        account_id: The account the save leaves the side on.

    Returns:
        What each goal gets, or ``None`` where the form has no box for the account.

    Raises:
        marshmallow.ValidationError: The box says nothing a goal can have.
    """
    picked = form.get(f"{side}_goal-{account_id}")
    if picked is None:
        return None
    prefix = f"{side}_goal_amount-{account_id}-"
    return _SCHEMA.load({
        "picked": picked,
        "left_to": form.get(f"{side}_goal_left-{account_id}") or None,
        # An empty box is a goal that gets none of it.
        "amounts": {
            name.removeprefix(prefix): typed for name in form
            if name.startswith(prefix) and (typed := form[name].strip()) != ""
        },
    })


def goals_start_said(form: Mapping[str, str], side: str, account_id: int) -> date | None:
    """Return the day *form* starts the goals of *account_id* on, where it says one of their own.

    Args:
        form: See :func:`goal_box_said`, as the two below are.
        side: See there.
        account_id: See there.

    Returns:
        The day, or ``None`` where the box for it is empty or the form draws none, as it does
        where no change of them is planned.

    Raises:
        marshmallow.ValidationError: It is no day an amount could start on.
    """
    typed = form.get(f"{side}_goal_starts-{account_id}", "").strip()
    return None if typed == "" else _STARTS.deserialize(typed)
