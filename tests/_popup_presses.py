"""What a popup's Delete sends, and how the answer to a press is read.

A popup's Delete sends the purchases and payments its question named (ruling **R-CC131**), read
here off the button as the page draws it, never written by hand.
"""

from __future__ import annotations

import html as html_lib
import json
import re

from app.extensions import db


def committed():
    """Commit, then forget every loaded row: what a later request would read.

    A refused press's rollback is graded by what a COMMIT after it writes, not
    by ``session.dirty`` (an error path's re-fetch autoflushes the staged
    change and empties ``dirty`` either way).
    """
    db.session.commit()
    db.session.expire_all()


def refused(response, sentence):
    """Assert *response* refused the press with *sentence*, then forget every loaded row.

    The whole answer is read, tags too: a grid cell says why in its title.

    Args:
        response: What the door answered.
        sentence: What it must say.
    """
    answer = " ".join(html_lib.unescape(response.get_data(as_text=True)).split())
    assert response.status_code == 400, answer[:400]
    assert sentence in answer
    committed()


def delete_values(html, txn_id):
    """What the popup's Delete button sends: the purchases and payments its question named.

    Args:
        html: The popup's page.
        txn_id: Its row.

    Returns:
        The query the button sends.
    """
    tag = re.search(rf'<button[^>]*hx-delete="/transactions/{txn_id}"[^>]*>', html, re.S)
    assert tag is not None, "the popup draws no Delete"
    return json.loads(re.search(r"hx-vals='([^']*)'", tag.group(0)).group(1))


def dialog_delete_values(client, txn_id):
    """What the popup's Delete sends if it is opened and pressed now.

    For a test that deletes a row the way the popup does, rather than with a
    query it wrote itself.

    Args:
        client: A signed-in test client.
        txn_id: The row.

    Returns:
        The query the Delete button sends.
    """
    response = client.get(f"/transactions/{txn_id}/full-edit")
    assert response.status_code == 200
    return delete_values(response.get_data(as_text=True), txn_id)
