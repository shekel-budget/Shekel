"""What a new or an edited category's form is held to."""


from marshmallow import (
    fields,
    pre_load,
    validate,
)

from app.schemas.validation._helpers import BaseSchema


class CategorySchema(BaseSchema):
    """Validates POST data for adding a category and for editing one (rename / re-parent).

    The form asks for the group in two controls: a list of the owner's groups, whose last
    line, "+ Add new group", is blank, and a box for a new one's name.  They are one answer
    from here on, ``group_name``, so no route reads the box.
    """

    group_name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    item_name = fields.String(required=True, validate=validate.Length(min=1, max=100))

    @pre_load
    def take_the_new_group(self, data, **_kwargs):
        """Answer the group typed where the list is on "+ Add new group".

        A group picked in the list wins over a name left in the box, which the page hides
        then.  With neither, the list's blank is refused as any blank name is.
        """
        given = dict(data.items())
        new_group = given.pop("new_group_name", "")
        if given.get("group_name") == "" and new_group != "":
            given["group_name"] = new_group
        return given
