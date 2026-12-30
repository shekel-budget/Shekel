"""A settled parent's rule for a removal, as its arithmetic (finding N-229, ruling R-GG)."""

from datetime import timedelta
from decimal import Decimal


from app.extensions import db
from app.services import entry_service, transaction_service
from app.services.money_moved import on_its_way

from tests._empty import EMPTY_LIST
from tests._events import event
from tests._ledger_rows import a_purchase, a_transaction
from tests._paid_on import paid_on

from ._helpers import _posted_total


class TestTheSettledParentRuleIsTheArithmetic:
    """Finding **N-229**'s removal half, corrected at the root by **R-GG**."""

    @staticmethod
    def _closed_holding(seed_user, *, posted=True):
        """Return an envelope closed from two purchases, the second doomed.

        Args:
            seed_user: The seeded user bundle.
            posted: Whether the doomed purchase carries the day the bank took
                it.  That flag is the whole rule: a posted purchase sits in
                the settled figure AND in ``posted_purchase_sum``, so removing
                it moves both and the row's own close books what it always
                booked; an unposted one sits only in the figure, so removing
                it re-prices the close.

        Returns:
            ``(envelope, doomed_entry)``.
        """
        start = seed_user["bootstrap_period"].start_date
        envelope = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
            template=False,
        )
        a_purchase(
            seed_user, envelope, amount="120.00", description="Kroger",
            purchased_on=start + timedelta(days=1),
            settled_on=start + timedelta(days=1),
        )
        doomed = a_purchase(
            seed_user, envelope, amount="57.96", description="Walmart",
            purchased_on=start + timedelta(days=3),
            settled_on=start + timedelta(days=3) if posted else None,
        )
        db.session.flush()
        transaction_service.settle_from_entries(envelope)
        db.session.flush()
        return envelope, doomed

    def test_a_posted_purchase_may_be_removed_and_the_close_is_untouched(self, seed_user):
        """The measurement the rule is written from.

        The envelope is worth nothing of its own before and after -- a
        ``purchases`` close has no covering movement, its purchases carrying
        the money (ruling **R-BAL81**) -- and the account's posted total
        moves ``822.04 -> 880.00``, which is the removed purchase's own
        `$57.96` line gone from its own day and nothing else.  Before this
        step the removal was refused outright, and 103 purchases a statement
        pass created in error had no door at all.
        """
        envelope, doomed = self._closed_holding(seed_user)
        assert paid_on(envelope, envelope.account_id) == Decimal("0.00")
        assert _posted_total(seed_user) == Decimal("822.04")

        entry_service.delete_entry(doomed.ref, seed_user["user"].id)
        db.session.flush()
        db.session.expire(envelope)

        assert paid_on(envelope, envelope.account_id) == Decimal("0.00")
        assert _posted_total(seed_user) == Decimal("880.00")

    def test_an_unposted_purchase_is_admitted_since_the_row_books_nothing(self, seed_user):
        """The case the refusal was written about, and ruling R-BAL77 lifts it.

        Through plan step ``X-bi-3e`` removing it moved the envelope's own leg
        ``-57.96 -> 0.00`` -- the close shrinking on a past day with no
        external evidence, already-spent money handed back to the projection.
        Since plan step ``balance:X-bi-4a`` a plan row books nothing of its
        own (ruling **R-BAL80**): the un-dated purchase is a movement in
        flight, and removing it removes that and nothing else.  The row is
        worth nothing to the matcher before and after (ruling **R-BAL81**:
        a ``purchases`` close has no covering movement); through X-bi-4a's
        first cut the matcher's row-leg producer read the removal as
        ``-57.96 -> 0.00``, a figure no other reader booked, and R-BAL81
        deleted it.
        """
        envelope, doomed = self._closed_holding(seed_user, posted=False)
        account_id, scenario_id = envelope.account_id, envelope.scenario_id
        assert paid_on(envelope, envelope.account_id) == Decimal("0.00")
        assert [
            (flight.side.id, flight.amount)
            for flight in on_its_way(account_id, scenario_id)
        ] == [(doomed.ref, Decimal("-57.96"))]

        entry_service.delete_entry(doomed.ref, seed_user["user"].id)
        db.session.flush()

        assert event(doomed.ref) is None
        db.session.expire(envelope)
        assert paid_on(envelope, envelope.account_id) == Decimal("0.00")
        assert on_its_way(account_id, scenario_id) == EMPTY_LIST

    def test_a_projected_parent_is_unaffected(self, seed_user):
        """The rule speaks only about a settled row; an open one is untouched."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        )
        doomed = a_purchase(seed_user, envelope, amount="57.96")
        db.session.flush()

        entry_service.delete_entry(doomed.ref, seed_user["user"].id)
        db.session.flush()

        assert event(doomed.ref) is None
