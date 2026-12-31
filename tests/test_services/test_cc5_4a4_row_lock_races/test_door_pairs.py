"""Each pair of doors raced against each other: a purchase, mark paid, mark credit and an actual
correction against a delete, an archive or each other, and no pair deadlocks.
"""

from __future__ import annotations

from sqlalchemy import text

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from tests._events import Kind, Plan, events_of, purchases_of
from tests._request_race import race_two_requests, signed_in_clients
from tests._cards import add_card, add_savings
from tests._test_helpers import generate_transfer_of, make_transfer_template

from ._helpers import (
    _state,
    _groceries,
    _hotel,
    _dinner,
    _paid_hotel,
    _purchase,
    _delete,
    _mark_paid,
    _archive,
    _mark_credit,
    _save_an_actual,
)


#: The purchase door's refusal of a row its recurring item's ARCHIVE hid (ruling R-CC107).
_PURCHASE_REFUSED_ARCHIVED = (
    "Groceries was archived: a purchase cannot be recorded under it.  "
    "Reload the page."
)


#: Mark Paid's refusal of the same (R-CC107).
_PAYMENT_REFUSED_ARCHIVED = (
    "Hotel was archived: a payment cannot be recorded under it.  "
    "Reload the page."
)


def _movements(row_id):
    """Return ``[(amount, is it the row's own payment)]`` under *row_id*, oldest first."""
    return [
        (str(one.amount), one.kind is Kind.PAYMENT)
        for one in events_of(Plan(row_id))
    ]


def _status_name(row_id):
    """Return *row_id*'s status name, read fresh (display only, never logic)."""
    return db.session.execute(
        text("SELECT s.name FROM budget.transactions t "
             "JOIN ref.statuses s ON s.id = t.status_id WHERE t.id = :i"),
        {"i": row_id},
    ).scalar_one()


def _body(answer):
    """Return *answer*'s response body as text."""
    return answer.response.get_data(as_text=True)


class TestPurchaseAgainstDelete:
    """The review's own race: a purchase and the owner's Delete on one occurrence."""

    def test_delete_first_the_purchase_is_refused_in_words(self, app, seed_user):
        """Delete lands first: the purchase waits, then meets the door's sentence; nothing is
        written.
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            delete, purchase = race_two_requests(
                seed_user["user"].id,
                _delete(one, row_id), _purchase(two, row_id),
            )
            assert delete.response.status_code == 200
            assert purchase.waited
            assert purchase.response.status_code == 404
            assert ROW_NO_LONGER_EXISTS_MSG in _body(purchase)
            assert _state(row_id) == (None, 0)

    def test_purchase_first_the_delete_is_refused_naming_it(self, app, seed_user):
        """Purchase lands first: the delete waits, then is refused -- its dialog named no purchase.

        Ruling R-CC131 (developer 2026-10-04, "Refuse and redraw"), the
        clause ruling R-CC96 promised: until it, this delete removed the row
        AND the $12.34 purchase its dialog never named (rule-5 re-expression,
        developer-ruled: this read ``delete.response.status_code == 200`` and
        ``_state(row_id) == (True, 0)``).
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            purchase, delete = race_two_requests(
                seed_user["user"].id,
                _purchase(one, row_id), _delete(two, row_id),
            )
            assert purchase.response.status_code == 200
            assert delete.waited
            assert delete.response.status_code == 400
            assert "Groceries now holds 1 purchase the page did not name" in (
                _body(delete)
            )
            assert _state(row_id) == (False, 1)


class TestMarkPaidAgainstDelete:
    """Mark Paid on a Hotel occurrence against its Delete."""

    def test_delete_first_mark_paid_is_refused_in_words(self, app, seed_user):
        """Delete lands first: Mark Paid waits, then its cell says the row is gone; no payment."""
        with app.app_context():
            _template, row_id = _hotel(seed_user)
            one, two = signed_in_clients(app)
            delete, paid = race_two_requests(
                seed_user["user"].id,
                _delete(one, row_id), _mark_paid(two, row_id),
            )
            assert delete.response.status_code == 200
            assert paid.waited
            assert paid.response.status_code == 404
            assert ROW_NO_LONGER_EXISTS_MSG in _body(paid)
            assert _state(row_id) == (None, 0)

    def test_mark_paid_first_the_delete_is_asked_again(self, app, seed_user):
        """Mark Paid lands first: the delete waits, then is refused for a payment it did not name.

        The delete's question was drawn over an unpaid Hotel.  It reads the row after Mark Paid
        committed, and the $120.00 now recorded is money the question never named, so nothing is
        deleted and the page is asked for again (ruling **R-CC131**, which a Decision on
        step#6239 puts to a payment as to a purchase).  Until then the payment went with the row.
        """
        with app.app_context():
            _template, row_id = _hotel(seed_user)
            one, two = signed_in_clients(app)
            paid, delete = race_two_requests(
                seed_user["user"].id,
                _mark_paid(one, row_id), _delete(two, row_id),
            )
            assert paid.response.status_code == 200
            assert delete.waited
            assert delete.response.status_code == 400
            assert "now holds 1 payment the page did not name" in _body(delete)
            assert _state(row_id) == (False, 1)

class TestPurchaseAgainstArchive:
    """A purchase on one of a definition's rows against the definition's archive."""

    def test_archive_first_the_purchase_is_refused_in_words(self, app, seed_user):
        """Archive lands first: the row is hidden empty, and the purchase meets the sentence.

        The sentence says "was archived" since ruling **R-CC107** (developer
        2026-09-24, "Say archived": *"(and the same for a Save or a
        purchase)"*).
        """
        with app.app_context():
            template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            archive, purchase = race_two_requests(
                seed_user["user"].id,
                _archive(one, template.id), _purchase(two, row_id),
            )
            assert archive.response.status_code == 302
            assert purchase.waited
            assert purchase.response.status_code == 404
            assert _PURCHASE_REFUSED_ARCHIVED in _body(purchase)
            assert _state(row_id) == (True, 0)

    def test_purchase_first_the_archive_keeps_the_row(self, app, seed_user):
        """Purchase lands first: the archive waits, then keeps the row that now holds money."""
        with app.app_context():
            template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            purchase, archive = race_two_requests(
                seed_user["user"].id,
                _purchase(one, row_id), _archive(two, template.id),
            )
            assert purchase.response.status_code == 200
            assert archive.waited
            assert archive.response.status_code == 302
            assert _state(row_id) == (False, 1)


class TestMarkPaidAgainstArchive:
    """Mark Paid on a Hotel occurrence against its definition's archive (ruling R-CC107)."""

    def test_archive_first_mark_paid_says_archived(self, app, seed_user):
        """Archive lands first: Mark Paid waits, then its cell says Hotel was archived; no
        payment.
        """
        with app.app_context():
            template, row_id = _hotel(seed_user)
            one, two = signed_in_clients(app)
            archive, paid = race_two_requests(
                seed_user["user"].id,
                _archive(one, template.id), _mark_paid(two, row_id),
            )
            assert archive.response.status_code == 302
            assert paid.waited
            assert paid.response.status_code == 404
            assert _PAYMENT_REFUSED_ARCHIVED in _body(paid)
            assert _state(row_id) == (True, 0)


class TestNoDoorPairDeadlocks:
    """Two of the same door on one row queue and both end cleanly -- never ``DeadlockDetected``."""

    def test_two_purchases_on_one_row_both_land(self, app, seed_user):
        """Two tabs each add a $12.34 purchase to Groceries at once: both land."""
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            first, second = race_two_requests(
                seed_user["user"].id,
                _purchase(one, row_id), _purchase(two, row_id),
            )
            assert first.response.status_code == 200
            assert second.waited
            assert second.response.status_code == 200
            assert _state(row_id) == (False, 2)

    def test_two_deletes_of_one_row_end_deleted_once(self, app, seed_user):
        """Two tabs press Delete on one Groceries occurrence: one deletes it, the other is told it
        is gone.
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            first, second = race_two_requests(
                seed_user["user"].id,
                _delete(one, row_id), _delete(two, row_id),
            )
            assert first.response.status_code == 200
            assert second.waited
            assert second.response.status_code == 404
            assert _state(row_id) == (None, 0)


class TestPurchaseAgainstMarkPaid:
    """Ruling **R-CC99** (a): a purchase and Mark Paid racing on one empty envelope.

    Measured before the fix, in BOTH orders: Groceries ($300.00, nothing spent)
    ended Paid holding a $300.00 payment record AND the companion's $12.34
    purchase -- $312.34 recorded against one $300.00 envelope, the purchase
    counted twice (finding N-318's state, which it called unreachable).  Mark
    Paid decided its figure from a read taken before the purchase committed;
    the purchase door's settled-row refusal read a ``status`` the locking
    statement handed back as ``None`` after its wait.
    """

    def test_purchase_first_mark_paid_settles_at_the_purchases(self, app, seed_user):
        """Purchase lands first: Mark Paid waits, then settles Groceries at its purchases,
        $12.34.
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            purchase, paid = race_two_requests(
                seed_user["user"].id,
                _purchase(one, row_id), _mark_paid(two, row_id),
            )
            assert purchase.response.status_code == 200
            assert paid.waited
            assert paid.response.status_code == 200
            assert _status_name(row_id) == "Paid"
            assert _movements(row_id) == [("12.34", False)]

    def test_mark_paid_first_the_purchase_takes_its_amounts_place(self, app, seed_user):
        """Mark Paid lands first: the purchase waits, then takes the place of its $300.00.

        Both orders end the same, Paid at $12.34 (**ruling#7829**).  The purchase was refused in
        words until step#6239, which kept the envelope from being counted twice and left the
        other person's $12.34 out of it.
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            paid, purchase = race_two_requests(
                seed_user["user"].id,
                _mark_paid(one, row_id), _purchase(two, row_id),
            )
            assert paid.response.status_code == 200
            assert purchase.waited
            assert purchase.response.status_code == 200
            assert _status_name(row_id) == "Paid"
            assert _movements(row_id) == [("12.34", False)]

    def test_two_purchases_at_once_take_its_place_together(self, app, seed_user):
        """Groceries is Paid at $300.00 and both add $12.34: $24.68, and the $300.00 is gone.

        The one that waited meets an envelope that lists a purchase, and joins it.
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            assert _mark_paid(one, row_id)().status_code == 200
            first, second = race_two_requests(
                seed_user["user"].id, _purchase(one, row_id), _purchase(two, row_id),
            )
            assert second.waited
            assert (first.response.status_code, second.response.status_code) == (200, 200)
            assert _movements(row_id) == [("12.34", False), ("12.34", False)]


class TestMarkCreditAgainstDelete:
    """Ruling **R-CC99** (b): Mark Credit against the row's Delete.

    Measured before the fix: Delete first, then the stale tab's Mark Credit,
    turned the hidden $80.00 Dinner Credit and created a live $80.00 payback in
    the next period with no visible source.  Ruling **R-CC89**: "the stale Mark
    Credit gets 'not found', exactly as for another user's row".
    """

    def test_delete_first_mark_credit_is_not_found(self, app, seed_user, seed_periods):
        """Delete lands first: Mark Credit waits, then answers "not found"; nothing is written."""
        with app.app_context():
            row_id = _dinner(seed_user, seed_periods)
            one, two = signed_in_clients(app)
            delete, credit = race_two_requests(
                seed_user["user"].id,
                _delete(one, row_id), _mark_credit(two, row_id),
            )
            assert delete.response.status_code == 200
            assert credit.waited
            assert credit.response.status_code == 404
            assert _state(row_id) == (None, 0)

    def test_mark_credit_first_the_delete_is_asked_again(
        self, app, seed_user, seed_periods,
    ):
        """Mark Credit lands first: the delete waits, then is refused for the unnamed payment.

        The delete reads Dinner after Mark Credit committed, holding $80.00 on the card its
        question never named, so nothing is deleted (ruling **R-CC131** and a Decision on
        step#6239, as for Mark Paid above).  Until then the $80.00 came off the card with the
        row.
        """
        with app.app_context():
            add_card(seed_user)
            row_id = _dinner(seed_user, seed_periods)
            one, two = signed_in_clients(app)
            credit, delete = race_two_requests(
                seed_user["user"].id,
                _mark_credit(one, row_id), _delete(two, row_id),
            )
            assert credit.response.status_code == 200
            assert delete.waited
            assert delete.response.status_code == 400
            assert "now holds 1 payment the page did not name" in _body(delete)
            assert _state(row_id) == (False, 1)

class TestActualCorrectionAgainstDelete:
    """The popover's Actual correction on a Paid row against its Delete.

    The correction reaches the covering writer through
    ``transaction_service.apply_requested_status``'s correction arm, straight
    into the status seam -- the door review 3 measured writing a $125.00
    payment under a deleted Paid Hotel.
    """

    def test_delete_first_the_correction_is_refused_in_words(self, app, seed_user):
        """Delete lands first: the $125.00 Save waits, then its cell says the row is gone."""
        with app.app_context():
            row_id = _paid_hotel(seed_user)
            one, two = signed_in_clients(app)
            correction = _save_an_actual(two, row_id, "125.00")
            delete, save = race_two_requests(
                seed_user["user"].id, _delete(one, row_id), correction,
            )
            assert delete.response.status_code == 200
            assert save.waited
            assert save.response.status_code == 404
            assert ROW_NO_LONGER_EXISTS_MSG in _body(save)
            assert _state(row_id) == (None, 0)


class TestASaveWhoseRowGoesBeforeItsAnswer:
    """A save lands, then the Delete that waited for it, then the save's answer reads the row.

    The save was recorded and the Delete took it off again, so its answer says the row is not
    there.  A repeating item's month has no row once deleted (step#5217); until then the save
    drew it as if it were live, and a one-time bill's save answered an error page.  The Delete
    can also land after the answer is drawn, which is then the ordinary one.
    """

    def test_a_transfers_save(self, app, seed_user):
        """A note saved on a $75.00 transfer, its Delete waiting: the month is gone, no error
        page.
        """
        with app.app_context():
            savings = add_savings(seed_user)
            template = make_transfer_template(
                db.session, seed_user, savings, amount="75.00",
            )
            transfer = generate_transfer_of(template, seed_user["bootstrap_period"])
            db.session.commit()
            transfer_id, version = transfer.id, transfer.version_id
            one, two = signed_in_clients(app)

            save, delete = race_two_requests(
                seed_user["user"].id,
                lambda: one.patch(
                    f"/transfers/instance/{transfer_id}",
                    data={"notes": "April", "version_id": version},
                ),
                lambda: two.delete(f"/transfers/instance/{transfer_id}"),
            )

            assert save.response.status_code in (200, 404)
            assert delete.waited
            assert delete.response.status_code == 200
            db.session.expire_all()
            assert db.session.get(Transfer, transfer_id) is None
            assert len(template.deleted_occurrences) == 1

    def test_a_purchases_change(self, app, seed_user):
        """A Groceries purchase corrected to $15.00, the row's Delete waiting: gone, no error
        page.
        """
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            one, two = signed_in_clients(app)
            assert _purchase(one, row_id)().status_code == 200
            [purchase] = purchases_of(db.session.get(Transaction, row_id))
            entry_id = purchase.ref
            delete_the_row = _delete(two, row_id)

            change, delete = race_two_requests(
                seed_user["user"].id,
                lambda: one.patch(
                    f"/transactions/{row_id}/entries/{entry_id}",
                    data={"amount": "15.00", "direction": "charge"},
                ),
                delete_the_row,
            )

            assert change.response.status_code in (200, 404)
            assert delete.waited
            assert delete.response.status_code == 200
            assert _state(row_id) == (None, 0)
