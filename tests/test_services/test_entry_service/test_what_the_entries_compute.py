"""What a row's entries compute: how much is on a card, and the percent complete."""

from decimal import Decimal

import pytest

from app.services import entry_service
from app.services.money_moved import share_of
from app.services.movement_account import owner_accounts
from tests._cards import add_card

from ._helpers import _make_entry


# ── Computation Tests ──────────────────────────────���──────────────


class TestSpentOnACard:
    """``entry_service.spent_on_a_card``: the part of an envelope's spending on a card."""

    @pytest.mark.parametrize("amounts, on_the_card, expected", [
        # Three from checking, none on the card.
        (("50.00", "100.00", "30.00"), (), "0"),
        # $100.00 and $50.00 from checking beside $80.00 on the card.
        (("100.00", "50.00"), ("80.00",), "80.00"),
        ((), ("75.00",), "75.00"),
        # 100 + 150 = $250.00, all of it on the card.
        ((), ("100.00", "150.00"), "250.00"),
        # A refund to the card: 80 - 30 = $50.00.
        (("20.00",), ("80.00", "-30.00"), "50.00"),
        # Nothing bought.
        ((), (), "0"),
    ])
    def test_only_what_is_on_the_card(
        self, app, seed_user, seed_entry_template, amounts, on_the_card, expected,
    ):
        """A purchase from the row's own account adds nothing."""
        del app
        card = add_card(seed_user)
        txn = seed_entry_template["transaction"]
        bought = [
            share_of(_make_entry(txn, amount=amount)) for amount in amounts
        ] + [
            share_of(_make_entry(txn, amount=amount, account=card))
            for amount in on_the_card
        ]

        assert entry_service.spent_on_a_card(
            bought, owner_accounts(txn.user_id),
        ) == Decimal(expected)


# ── pct_complete (Commit 9 / F-23) ────────────────────────────────


class TestPctComplete:
    """Tests for entry_service.pct_complete().

    Locks the MED-04 / E-16 standard: money math is service-layer
    Decimal, not route-layer float.  The companion route used to cast
    the entry-percentage to float before handing it to the template;
    the helper now keeps the result as a Decimal end-to-end, mirroring
    the shape of dashboard_service._safe_pct_complete.
    """

    def test_pct_complete_normal_case(self):
        """C9-1: total $50, target $100 -> Decimal("50.00").

        Hand arithmetic: 50 / 100 * 100 = 50, quantised to 2dp = 50.00.
        """
        assert entry_service.pct_complete(
            Decimal("50"), Decimal("100"),
        ) == Decimal("50.00")

    def test_pct_complete_clamps_at_100(self):
        """C9-2: over-budget total $150 against target $100 -> Decimal("100.00").

        Hand arithmetic: 150 / 100 * 100 = 150, clamped at 100 because
        the progress-bar width has no defined meaning past 100%.
        """
        assert entry_service.pct_complete(
            Decimal("150"), Decimal("100"),
        ) == Decimal("100.00")

    def test_pct_complete_target_zero_guard(self):
        """C9-3: target $0 -> Decimal("0") (no divide-by-zero).

        A zero target is a degenerate budget line; returning 0 (rather
        than raising) lets the companion view render the row without
        special-casing in the template.
        """
        assert entry_service.pct_complete(
            Decimal("50"), Decimal("0"),
        ) == Decimal("0")

    def test_pct_complete_target_negative_guard(self):
        """Negative target -> Decimal("0") (same guard path as zero).

        Defensive: ``estimated_amount`` is CHECK-constrained to >= 0
        at the storage tier, but the helper should not produce a
        misleading negative percentage if a future caller violates
        that invariant in an in-memory object.
        """
        assert entry_service.pct_complete(
            Decimal("50"), Decimal("-10"),
        ) == Decimal("0")

    def test_pct_complete_zero_total(self):
        """Zero spending against a positive target -> Decimal("0.00").

        Hand arithmetic: 0 / 100 * 100 = 0.00.
        """
        assert entry_service.pct_complete(
            Decimal("0"), Decimal("100"),
        ) == Decimal("0.00")

    def test_pct_complete_returns_decimal_not_float(self):
        """MED-04 / E-16: the return type is Decimal, not float.

        Locks the post-F-23 contract that no caller has to do a
        ``float(Decimal_expression)`` cast at the route layer.
        """
        result = entry_service.pct_complete(
            Decimal("55.50"), Decimal("100.00"),
        )
        assert isinstance(result, Decimal)
        # Hand arithmetic: 55.50 / 100 * 100 = 55.50.
        assert result == Decimal("55.50")
