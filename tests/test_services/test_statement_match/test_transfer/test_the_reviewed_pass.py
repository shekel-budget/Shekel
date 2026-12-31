"""The TRANSFER arm of a reviewed pass: what it counts, says and refuses.

``_batch.ReviewedBatch`` carries the transfers as a list of their own,
locks their lines with every other arm's, counts them, and refuses them
under a standing rule's consent.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import (
    Consent,
    ReviewedBatch,
    TransferCreation,
    apply_reviewed,
)
from tests._made_transfers import MOVED, a_card, a_savings, a_transfer_line, transfers_of
from tests._review_pass import a_scope


def _creation(line, other):
    """Return the press of TRANSFER on *line*, naming *other*."""
    return TransferCreation(line_id=line.id, other_account_id=other.id)


def _batch(*transfers, consent=Consent.TICKED):
    """Return a pass carrying *transfers* and nothing else."""
    return ReviewedBatch(
        matches=(), creations=(), incomes=(), transfers=transfers, skips=(),
        consent=consent,
    )


class TestThePassReportsIt:
    """The count, and the act with the bank's own figure."""

    def test_a_transfer_is_counted_as_one_and_as_nothing_else(self, seed_user):
        """It is not a purchase, a deposit, a residual or a row marked settled."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)

        outcome = apply_reviewed(_batch(_creation(line, savings)), a_scope(seed_user))

        assert outcome.transferred_count == 1
        assert outcome.applied_count == 1 and outcome.refused_count == 0
        assert (
            outcome.recorded_count, outcome.refunded_count,
            outcome.deposited_count, outcome.residual_count,
            outcome.settled_count, outcome.corrected_count,
        ) == (0, 0, 0, 0, 0, 0)

    def test_its_figure_is_the_banks_own(self, seed_user):
        """-500.00 left Checking."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)

        outcome = apply_reviewed(_batch(_creation(line, savings)), a_scope(seed_user))

        (item,) = outcome.applied
        assert (item.line_ids, item.amount) == ((line.id,), Decimal("-500.00"))

    def test_on_the_cards_line_the_figure_is_money_in(self, seed_user):
        """The other direction: +500.00 arrived on the card, from Checking."""
        card = a_card(seed_user)
        line = a_transfer_line(seed_user, account=card, amount=str(MOVED))

        outcome = apply_reviewed(
            _batch(_creation(line, seed_user["account"])),
            a_scope(seed_user, card),
        )

        (item,) = outcome.applied
        assert item.amount == Decimal("500.00")

    def test_a_refused_transfer_does_not_cost_the_others(self, seed_user):
        """The ruled policy: a refusal leaves nothing behind and the rest land."""
        savings = a_savings(seed_user)
        archived = a_savings(seed_user, name="Old Jar")
        archived.is_active = False
        refused_line = a_transfer_line(seed_user, ordinal=0)
        landed_line = a_transfer_line(seed_user, ordinal=1)

        outcome = apply_reviewed(
            _batch(
                _creation(refused_line, archived),
                _creation(landed_line, savings),
            ),
            a_scope(seed_user),
        )
        db.session.commit()

        assert outcome.transferred_count == 1
        (refused,) = outcome.refused
        assert refused.line_ids == (refused_line.id,)
        assert "Old Jar is archived" in refused.reason
        (transfer,) = transfers_of(seed_user)
        assert transfer.to_account_id == savings.id


class TestTheBatchCarriesIt:
    """Its lines are locked and counted with every other arm's."""

    def test_its_lines_are_among_the_pass_lines_and_its_items_counted(self, seed_user):
        """``line_ids`` is what ``lock_lines`` locks first; ``item_count`` what the log counts."""
        savings = a_savings(seed_user)
        first = a_transfer_line(seed_user, ordinal=0)
        second = a_transfer_line(seed_user, ordinal=1)

        batch = _batch(_creation(first, savings), _creation(second, savings))

        assert batch.line_ids == frozenset({first.id, second.id})
        assert batch.item_count == 2

    def test_a_standing_rule_may_not_carry_one(self, seed_user):
        """No standing answer says a line is a transfer, so a rule pass carrying one is a bug."""
        savings = a_savings(seed_user)
        line = a_transfer_line(seed_user)

        with pytest.raises(ValueError, match="cannot carry a transfer"):
            _batch(_creation(line, savings), consent=Consent.STANDING)
