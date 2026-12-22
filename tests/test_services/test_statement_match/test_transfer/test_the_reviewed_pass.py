"""The TRANSFER arm of a reviewed pass: what it counts, says and refuses.

``_batch.ReviewedBatch`` carries the transfers as a list of their own,
locks their lines with every other arm's, counts them, and refuses them
under a standing rule's consent.
"""

from decimal import Decimal

import pytest

from app.services.statement_match import (
    Consent,
    ReviewedBatch,
    TransferCreation,
    apply_reviewed,
)
from app.utils.dates import display_today

from .._builders import a_scope
from ._helpers import MOVED, a_card, a_line, a_savings, transfers_of


def _creation(line, other):
    """Return the press of TRANSFER on *line*, naming *other*."""
    return TransferCreation(
        line_id=line.id, other_account_id=other.id, made_on=display_today(),
    )


def _batch(*transfers, consent=Consent.TICKED):
    """Return a pass carrying *transfers* and nothing else."""
    return ReviewedBatch(
        matches=(), creations=(), incomes=(), transfers=transfers, skips=(),
        consent=consent,
    )


class TestThePassReportsIt:
    """The count, the receipt item and the predicate the panel asks."""

    def test_a_transfer_is_counted_as_one_and_as_nothing_else(
        self, app, db, seed_user,
    ):
        """It is not a purchase, a deposit, a residual or a row marked settled."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        outcome = apply_reviewed(_batch(_creation(line, savings)), a_scope(seed_user))

        assert outcome.transferred_count == 1
        assert outcome.applied_count == 1 and outcome.refused_count == 0
        assert (
            outcome.recorded_count, outcome.refunded_count,
            outcome.deposited_count, outcome.residual_count,
            outcome.settled_count, outcome.corrected_count,
        ) == (0, 0, 0, 0, 0, 0)
        assert outcome.moved_nothing is False

    def test_the_receipt_names_the_figure_the_day_and_the_transfer(
        self, app, db, seed_user,
    ):
        """In the BANK's direction: -500.00 left Checking."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        outcome = apply_reviewed(_batch(_creation(line, savings)), a_scope(seed_user))

        (item,) = outcome.applied
        assert item.line_ids == (line.id,)
        assert item.amount == Decimal("-500.00")
        assert item.summary == (
            f"Recorded the $500.00 your bank took on {line.posted_on} as a "
            f"new transfer, {seed_user['account'].name} to Rainy Day, "
            "settled that day."
        )

    def test_on_the_cards_line_the_receipt_says_the_bank_paid_in(
        self, app, db, seed_user,
    ):
        """The other direction: +500.00 arrived on the card, from Checking."""
        card = a_card(seed_user)
        line = a_line(seed_user, account=card, amount=str(MOVED))

        outcome = apply_reviewed(
            _batch(_creation(line, seed_user["account"])),
            a_scope(seed_user, card),
        )

        (item,) = outcome.applied
        assert item.amount == Decimal("500.00")
        assert item.summary == (
            f"Recorded the $500.00 your bank paid in on {line.posted_on} as "
            f"a new transfer, {seed_user['account'].name} to {card.name}, "
            "settled that day."
        )

    def test_the_pass_receipt_says_a_transfer_was_recorded(
        self, app, db, seed_user,
    ):
        """The page's receipt renders the count's own line, and no "Nothing moved"."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)
        outcome = apply_reviewed(_batch(_creation(line, savings)), a_scope(seed_user))

        with app.test_request_context():
            html = app.jinja_env.get_template(
                "accounts/_statement_pass_receipt.html",
            ).render(outcome=outcome)

        assert (
            "1 bank line(s) recorded as a transfer between two of your "
            "accounts that your records did not hold, settled on the bank's "
            "day."
        ) in html
        assert "Nothing moved" not in html

    def test_a_REFUSED_transfer_does_not_cost_the_others(
        self, app, db, seed_user,
    ):
        """The ruled policy: a refusal leaves nothing behind and the rest land."""
        savings = a_savings(seed_user)
        archived = a_savings(seed_user, name="Old Jar")
        archived.is_active = False
        refused_line = a_line(seed_user, ordinal=0)
        landed_line = a_line(seed_user, ordinal=1)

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

    def test_its_lines_are_among_the_pass_lines_and_its_items_counted(
        self, app, db, seed_user,
    ):
        """``line_ids`` is what ``lock_lines`` locks first; ``item_count`` what the log counts."""
        savings = a_savings(seed_user)
        first = a_line(seed_user, ordinal=0)
        second = a_line(seed_user, ordinal=1)

        batch = _batch(_creation(first, savings), _creation(second, savings))

        assert batch.line_ids == frozenset({first.id, second.id})
        assert batch.item_count == 2

    def test_a_STANDING_RULE_may_not_carry_one(self, app, db, seed_user):
        """No standing answer says a line is a transfer, so a rule pass carrying one is a bug."""
        savings = a_savings(seed_user)
        line = a_line(seed_user)

        with pytest.raises(ValueError, match="cannot carry a transfer"):
            _batch(_creation(line, savings), consent=Consent.STANDING_RULE)
