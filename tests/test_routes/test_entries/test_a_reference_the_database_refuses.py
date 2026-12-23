"""A purchase the database refuses at flush: each door answers its list and a 400, never a 500.

finding#1529's second half (step#1034's task#6045).  A failed flush leaves the
session refusing every read until it is rolled back, and the row the door
loaded expired, so a door that reads the row's id inside its ``IntegrityError``
arm raises ``PendingRollbackError`` out of the arm that was to answer.

**The refusal is staged inside the door**: the service's act is replaced by one
that flushes a purchase naming no row, which
``fk_transaction_entries_transaction_id`` refuses.  No form can post one: the
door refuses each reference it is handed first, and the arm is the backstop
behind it.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service
from app.utils.error_fragments import INVALID_REFERENCE_MSG

from tests._test_helpers import figure_source_columns

from ._helpers import _PURCHASED_ON, _add_entry

#: No row's id: the sequence starts at 1.
_NO_ROW = -1


@pytest.mark.parametrize(
    ("act", "method", "suffix", "form"),
    [
        (
            "create_entry", "post", "",
            {
                "amount": "20.00", "direction": "charge", "description": "Aldi",
                "purchased_on": _PURCHASED_ON.isoformat(),
            },
        ),
        ("update_entry", "patch", "/{entry_id}", {"description": "Walmart"}),
        ("delete_entry", "delete", "/{entry_id}", None),
    ],
)
def test_the_door_answers_its_list_and_a_400(
    auth_client, seed_user, seed_entry_template, monkeypatch, act, method, suffix, form,
):
    """Add, edit and delete: a 400 saying so, over the list as it is stored: Kroger $50.00."""
    txn = seed_entry_template["transaction"]
    kroger = _add_entry(txn, seed_user, "50.00", "Kroger")
    kroger_id, owner_id, account_id = kroger.id, txn.user_id, txn.account_id
    url = f"/transactions/{txn.id}/entries{suffix.format(entry_id=kroger_id)}"

    def _refused_by_the_database(*_args, **_kwargs):
        """Flush a purchase filed under no row."""
        db.session.add(TransactionEntry(
            **figure_source_columns(), transaction_id=_NO_ROW, account_id=account_id,
            owner_id=owner_id, user_id=owner_id, amount=Decimal("20.00"),
            description="Aldi", purchased_on=_PURCHASED_ON,
        ))
        db.session.flush()

    monkeypatch.setattr(entry_service, act, _refused_by_the_database)

    answer = getattr(auth_client, method)(url, data=form)

    assert answer.status_code == 400
    page = answer.get_data(as_text=True)
    assert INVALID_REFERENCE_MSG in page
    assert "Kroger" in page and "50.00" in page
    assert [
        (entry.id, entry.description, entry.amount)
        for entry in db.session.query(TransactionEntry)
    ] == [(kroger_id, "Kroger", Decimal("50.00"))]
