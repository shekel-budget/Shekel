"""A repeating item changed the way a browser changes it: its edit form posted with what the page
renders, one of its months deleted from the popover, and what a page flashes back.
"""

from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from tests._popup_presses import dialog_delete_values
from tests._statement_forms import form_fields


def edit_door(template):
    """The door *template*'s edit form posts to."""
    kind = "transfers" if isinstance(template, TransferTemplate) else "templates"
    return f"/{kind}/{template.id}"


def post_edit(client, template, **typed):
    """POST *template*'s edit form as a browser would, *typed* over what it renders."""
    url = edit_door(template)
    page = client.get(f"{url}/edit").data.decode()
    payload = [pair for pair in form_fields(page, url) if pair[0] not in typed]
    payload.extend(typed.items())
    return client.post(url, data=MultiDict(payload), follow_redirects=True)


def save_edit(client, template, **typed):
    """Save the edit, and answer the Recurring page it lands on."""
    response = post_edit(client, template, **typed)
    assert response.status_code == 200
    page = response.data.decode()
    assert "cannot be saved" not in page, page[page.find("cannot be saved") - 60:][:400]
    assert "conflict_apply" not in page, "the save stopped on the chooser"
    assert "Nothing has been saved yet." not in page, "the save asked about its name"
    db.session.expire_all()
    return page


def delete_by_its_popover(client, row):
    """Delete *row*, a month of a repeating item, by its popover's button: its item knows it."""
    door = "transfers/instance" if isinstance(row, Transfer) else "transactions"
    template, place, day = row.template, row.place_in_line, row.occurs_on
    named = {} if isinstance(row, Transfer) else dialog_delete_values(client, row.id)
    response = client.delete(f"/{door}/{row.id}", query_string=named)
    assert response.status_code == 200, response.data[:400]
    assert (place, None if place is not None else day) in {
        (month.place_in_line, month.occurs_on) for month in template.deleted_occurrences
    }


def as_flashed(text):
    """*text* as the page renders a flash: autoescaped, an apostrophe as ``&#39;``."""
    return text.replace("'", "&#39;").encode()
