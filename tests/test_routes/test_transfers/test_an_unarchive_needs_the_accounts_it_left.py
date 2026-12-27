"""
The transfer unarchive door refuses while money would still move in an archived account it left.

Step#5218, its task#7044.  A transfer moved to Joint from Mar 1 still pays Savings until then.
Once the transfer is archived nothing holds Savings open, so it can be archived too; and
bringing the transfer back then met the transfer service's own refusal, which no page showed.

Paydays are every second Friday from Nov 28, 2025.  The transfer is $300.00 from Checking to
Savings on the 5th from Dec 5, and today is Dec 10.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import create_account_of_type, rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes.test_a_change_of_rhythm import _made
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later

_NOV_28 = date(2025, 11, 28)
_REFUSED = (
    "Nothing was unarchived: &#39;Rent&#39; still has transfers into or out of "
    "&#39;Savings&#39;, which is archived. Unarchive &#39;Savings&#39; first."
)


@pytest.fixture(name="joint")
def _joint(seed_user):
    """The account the transfer moves to."""
    rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)
    return create_account_of_type(
        seed_user, db.session, "Savings", "Joint",
        anchor_balance=Decimal("0.00"), observed_on=_NOV_28,
    )


@pytest.fixture(name="transfer")
def _transfer(auth_client, seed_user, joint):
    """The transfer, before any change.  Today is Dec 10."""
    assert joint.is_active
    transfer = _made(seed_user, "transfer", MONTHLY, date(2025, 12, 5), "300.00")
    with _later(auth_client, date(2025, 12, 10)):
        yield transfer


def _press(client, path):
    """Press a button that posts to *path*; the page it lands on."""
    response = client.post(path, follow_redirects=True)
    assert response.status_code == 200
    db.session.expire_all()
    return response.data.decode()


def _live(transfer_id):
    """The day and account of each of the transfer's rows that is not deleted."""
    return [
        (row.due_date, row.to_account.name)
        for row in db.session.query(Transfer).filter_by(
            transfer_template_id=transfer_id, is_deleted=False,
        ).order_by(Transfer.due_date)
    ]


def _archive_both(client, transfer):
    """Archive the transfer, then Savings; their ids."""
    savings_id = next(
        row.to_account_id for row in db.session.query(Transfer).filter_by(
            transfer_template_id=transfer.id,
        ) if row.to_account.name == "Savings"
    )
    _press(client, f"/transfers/{transfer.id}/archive")
    assert "archived" in _press(client, f"/accounts/{savings_id}/archive")
    return transfer.id, savings_id


def test_one_that_leaves_it_from_a_later_day(auth_client, joint, transfer):
    """Refused by name; with Savings back it returns, paying Savings until March."""
    _saved(
        auth_client, transfer, to_account_id=str(joint.id), effective_from="2026-03-01",
    )
    transfer_id, savings_id = _archive_both(auth_client, transfer)

    assert _REFUSED in _press(auth_client, f"/transfers/{transfer_id}/unarchive")
    assert db.session.get(TransferTemplate, transfer_id).is_active is False
    assert not _live(transfer_id)

    _press(auth_client, f"/accounts/{savings_id}/unarchive")
    assert _REFUSED not in _press(auth_client, f"/transfers/{transfer_id}/unarchive")
    assert _live(transfer_id)[:5] == [
        (date(2025, 12, 5), "Savings"), (date(2026, 1, 5), "Savings"),
        (date(2026, 2, 5), "Savings"), (date(2026, 3, 5), "Joint"),
        (date(2026, 4, 5), "Joint"),
    ]


def test_one_with_no_row_there_yet(auth_client, joint, transfer):
    """Its rows are gone, and what it would plan in Savings until March still holds it up."""
    _saved(
        auth_client, transfer, to_account_id=str(joint.id), effective_from="2026-03-01",
    )
    transfer_id, _savings_id = _archive_both(auth_client, transfer)
    db.session.query(Transfer).filter_by(transfer_template_id=transfer_id).delete()
    db.session.commit()

    assert _REFUSED in _press(auth_client, f"/transfers/{transfer_id}/unarchive")
    assert not _live(transfer_id)


def test_one_whose_account_changed_while_it_was_archived(auth_client, joint, transfer):
    """Its hidden rows come back on Joint, so Savings holds nothing up."""
    transfer_id, _savings_id = _archive_both(auth_client, transfer)
    _saved(
        auth_client, db.session.get(TransferTemplate, transfer_id),
        to_account_id=str(joint.id),
    )

    assert _REFUSED not in _press(auth_client, f"/transfers/{transfer_id}/unarchive")
    assert _live(transfer_id)[:3] == [
        (date(2025, 12, 5), "Joint"), (date(2026, 1, 5), "Joint"),
        (date(2026, 2, 5), "Joint"),
    ]


def test_one_changed_by_hand_that_stays_there(auth_client, joint, transfer):
    """January's amount was typed, so it stays in Savings: named rather than an error shown."""
    january = db.session.query(Transfer).filter_by(
        transfer_template_id=transfer.id, due_date=date(2026, 1, 5),
    ).one()
    _type_over(auth_client, january, "250.00")
    transfer_id, _savings_id = _archive_both(auth_client, transfer)
    _saved(
        auth_client, db.session.get(TransferTemplate, transfer_id),
        to_account_id=str(joint.id),
    )

    assert _REFUSED in _press(auth_client, f"/transfers/{transfer_id}/unarchive")
    assert not _live(transfer_id)


def test_one_that_has_left_it_for_good(auth_client, joint, transfer):
    """Savings' payments are all over and paid or gone, so it holds nothing up.

    Archived Dec 10 and back Jan 20, so Jan 5's is not owed (ruling#5206) and Feb 5's is next.
    """
    _saved(
        auth_client, transfer, to_account_id=str(joint.id), effective_from="2026-01-01",
    )
    transfer_id, _savings_id = _archive_both(auth_client, transfer)
    db.session.query(Transfer).filter_by(
        transfer_template_id=transfer_id, due_date=date(2025, 12, 5),
    ).delete()
    db.session.commit()

    with _later(auth_client, date(2026, 1, 20)):
        assert _REFUSED not in _press(auth_client, f"/transfers/{transfer_id}/unarchive")

    assert db.session.get(TransferTemplate, transfer_id).is_active is True
    assert _live(transfer_id)[0] == (date(2026, 2, 5), "Joint")
