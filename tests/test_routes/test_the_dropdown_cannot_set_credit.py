"""
Shekel Budget App -- no Status pick puts a row in Credit (task#3057)

finding#2133 (review E of task#2890): the popover's Status dropdown
offered Credit on a Projected row, and a Save picking it set the bare Credit
status -- no CC Payback, no movement on the card -- so the row's $800 left
checking's projection and nothing owed it anywhere.  Since task#2929 the
Credit button puts a row on the card as Paid with its movement there
(ruling#2887, ruling#2888), and since step#1034 Credit is no status
(ruling#5810), so what a page drawn before then posts for it is an id no
status holds: refused, and nothing is written.

**The example**: a $800.00 Groceries row on checking in the paycheck holding
today, dated today, with a Visa in the app.

Review L4 of task#3054 is here too: a status a row on the card cannot take is
refused naming Credit, the status it is drawn as, not the stored Paid.
"""

from decimal import Decimal

from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import status_seam, transaction_service
from app.utils.balance_predicates import is_balance_contributing
from app.utils.dates import display_today
from tests._cards import add_card
from tests._test_helpers import add_txn, unheld_status_id
from tests.test_routes._statement_forms import ReconcileFormReader

_EIGHT_HUNDRED = Decimal("800.00")
# The paycheck ``seed_periods_today`` puts today in.
_TODAY_PERIOD = 4


def _status(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def _groceries(seed_user, periods):
    """The $800.00 Groceries row on checking, dated today, with a Visa, committed."""
    add_card(seed_user)
    db.session.commit()
    row = add_txn(
        db.session, seed_user, periods[_TODAY_PERIOD], "Groceries", _EIGHT_HUNDRED,
        due_date=display_today(),
    )
    db.session.commit()
    return row


def _fresh(row_id):
    """The row read again from the database."""
    db.session.expire_all()
    return db.session.get(Transaction, row_id)


def _popover(auth_client, row_id):
    """The full-edit popover's HTML."""
    response = auth_client.get(f"/transactions/{row_id}/full-edit")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _the_save(html, **overrides):
    """What a browser's Save posts for the popover's form, with *overrides* set.

    Every control the form renders, in order, as werkzeug reads a browser's
    post (a repeated name keeps its first value); an override replaces a
    control's value, which is how a page drawn while Credit was a status
    posts it.
    """
    start = html.index("<form hx-patch")
    reader = ReconcileFormReader()
    reader.feed(html[start:html.index("</form>", start)])
    fields = MultiDict(reader.fields)
    for name, value in overrides.items():
        fields.setlist(name, [value])
    return fields


class TestASaveCannotSetCredit:
    """A Save posting the id Credit had is refused, and nothing is written."""

    def test_a_stale_save_posting_credit_writes_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """finding#2133's Save: 400, the row Projected and still counted.

        Before task#3057: 200, status Credit, no payback, no movement, and the
        $800 out of checking's projection (review E).
        """
        row = _groceries(seed_user, seed_periods_today)
        version = row.version_id
        deleted = unheld_status_id(db.session)
        projected = _status(StatusEnum.PROJECTED)

        response = auth_client.patch(
            f"/transactions/{row.id}",
            data=_the_save(
                _popover(auth_client, row.id),
                status_id=str(deleted),
                notes="went on the Visa",
            ),
        )

        assert response.status_code == 400
        assert (
            "Invalid transaction status transition from "
            f"Projected ({projected}) to {deleted}."
        ) in response.get_data(as_text=True)
        after = _fresh(row.id)
        assert after.status_id == projected
        assert (after.notes, after.version_id) == (None, version), "nothing written"
        assert not after.entries, "no movement on the card"
        assert is_balance_contributing(after), "the $800 stays in checking's projection"


class TestARowOnTheCardIsRefusedInItsDrawnWords:
    """Review L4: a move a row on the card cannot make names Credit, never the stored Paid."""

    def test_cancelled_is_refused_naming_credit(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Cancelled posted for a row on the card: 400, it stays on the card."""
        row = _groceries(seed_user, seed_periods_today)
        transaction_service.mark_as_credit(row)
        db.session.commit()

        response = auth_client.patch(
            f"/transactions/{row.id}",
            data=_the_save(
                _popover(auth_client, row.id),
                status_id=str(_status(StatusEnum.CANCELLED)),
            ),
        )

        assert response.status_code == 400
        body = response.get_data(as_text=True)
        assert (
            "Groceries is on the card, so its Status can only stay Credit or go "
            "back to Projected, which takes it off the card."
        ) in body
        assert "from Paid" not in body
        assert status_seam.settled_on_a_card(_fresh(row.id))
