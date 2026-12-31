"""
Shekel Budget App -- a bill paid in part counts for what is left of it, wherever it is shown

step#6239.  What remains of a plan is one rule for a bill, a deposit and an envelope
(:func:`app.services.cash_ledger.remaining_by_key`): what it was planned at less what was
recorded for it, never below ``$0.00``, and nothing once it is closed.  Each case asks one place
that says what a bill still comes to.  Every one of them said the whole ``$120.00`` until then,
beside the ``$70.00`` already paid.

**The example**: Electric, ``$120.00``, due Jan 16, with ``$70.00`` of it paid on Jan 17 and
``$50.00`` left; read on Jan 20.  **The calendar** is ``seed_periods``': paydays Jan 2, Jan 16,
Jan 30 and fortnightly on.  Checking starts at $1,000.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import (
    calendar_service,
    carry_forward_service,
    dashboard_service,
    transaction_service,
)
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import remaining_by_key
from app.services.hand_paid_bills import to_pay_now
from app.services.statement_match import RowKind, candidates_for
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    electric_planned,
    seventy_paid,
)
from tests._empty import EMPTY_LIST
from tests._events import paid, paid_in_part
from tests._hand_paid_bills import monthly_bill
from tests._reconcile_ticks import panel_typed_for
from tests._test_helpers import dashboard_section, freeze_today, outstanding_set_of

_JAN_29 = date(2026, 1, 29)

_NOTHING = Decimal("0.00")


@pytest.fixture(name="electric")
def _electric(seed_user, seed_periods, monkeypatch):
    """The $120.00 bill due Jan 16 with nothing paid yet, read on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    return electric_planned(seed_user, seed_periods)


@pytest.fixture(name="part_paid")
def _part_paid(electric):
    """Electric with $70.00 of its $120.00 paid on Jan 17."""
    return seventy_paid(electric)


def _pass(seed_user):
    """A fresh read pass."""
    return BalanceContext.build(seed_user["user"].id)


def _dashboard(seed_user):
    """The dashboard's due list on Jan 20, as ``[(name, amount)]``, and this paycheck's total."""
    pulse = dashboard_service.compute_pulse_section(
        dashboard_section(seed_user["user"].id, as_of=JAN_20),
    )
    return (
        [(bill["name"], bill["amount"]) for bill in pulse["due_soon"]],
        pulse["still_due"]["current_period"],
    )


def _offered_by_the_balance_check(seed_user):
    """What the balance check of Jan 20 offers to settle, as ``{name: amount}``."""
    statement = panel_typed_for(seed_user, observed_on=JAN_20)
    return {
        group.name: group.settle.amount for group in outstanding_set_of(statement).groups
        if group.settle is not None
    }


def _offered_to_a_bank_line(seed_user):
    """What a bank line may be matched to, as ``[(kind, amount)]``, money out below zero."""
    offered = candidates_for(seed_user["account"].id, _pass(seed_user))
    return sorted(((one.kind, one.cash_amount) for one in offered.rows), key=lambda it: it[1])


def _drawn_on_the_calendar(seed_user):
    """What the calendar draws on Jan 16, as ``[(name, amount)]``."""
    january = calendar_service.get_month_detail(
        seed_user["user"].id, 2026, 1, today=JAN_20, user_settings=None, account_id=None,
    )
    return [(entry.name, entry.amount) for entry in january.day_entries.get(16, [])]


class TestEachPlaceSaysWhatIsLeft:
    """The forecast, Paid, the dashboard, the balance check, a line's matches, Carry Forward."""

    def test_the_paychecks_end_is_the_same_before_between_and_after(self, seed_user, electric):
        """$1,000.00 less $120.00 is $880.00: planned, with $70.00 paid, and paid in full.

        Part paid, $70.00 has left and $50.00 is held back: 1000 - 70 - 50.  It read $810.00
        until step#6239, 1000 - 70 - 120: the $70.00 was taken twice.
        """
        ends = []
        for act in (
            lambda: None,
            lambda: paid_in_part(electric, SEVENTY, on=JAN_17),
            lambda: paid(electric, on=JAN_20),
        ):
            act()
            db.session.commit()
            ends.append(cash_balance_at(seed_user["account"], _pass(seed_user), _JAN_29))

        assert ends == [Decimal("880.00")] * 3

    def test_paid_would_record_what_is_left(self, seed_user, part_paid):
        """$50.00, the figure Paid takes when nothing is typed."""
        assert transaction_service.settle_amounts_by_key(
            [part_paid], _pass(seed_user).amounts(),
        ) == {part_paid.id: FIFTY}

    @pytest.mark.usefixtures("part_paid")
    def test_the_dashboard_lists_and_totals_what_is_left(self, seed_user):
        """$50.00 beside its name, and $50.00 still due this paycheck."""
        assert _dashboard(seed_user) == ([("Electric", FIFTY)], FIFTY)

    @pytest.mark.usefixtures("part_paid")
    def test_the_balance_check_offers_what_is_left(self, seed_user):
        """A tick would record $50.00."""
        assert _offered_by_the_balance_check(seed_user) == {"Electric": FIFTY}

    @pytest.mark.usefixtures("part_paid")
    def test_a_bank_line_is_offered_what_is_left(self, seed_user):
        """The $70.00 payment for its own line, and the bill for one of $50.00, not $120.00."""
        assert _offered_to_a_bank_line(seed_user) == [
            (RowKind.SETTLEMENT, -SEVENTY), (RowKind.TRANSACTION, -FIFTY),
        ]

    @pytest.mark.usefixtures("part_paid")
    def test_carry_forward_names_what_is_left(self, seed_user, seed_periods):
        """The window says $50.00 moves into the paycheck of Jan 30."""
        window = carry_forward_service.preview_carry_forward(
            seed_periods[1].id, seed_periods[2].id, seed_user["scenario"].id,
            balance_ctx=_pass(seed_user),
        )

        assert [(plan.item.name, plan.budget) for plan in window.plans] == [
            ("Electric", FIFTY),
        ]

    @pytest.mark.usefixtures("part_paid")
    def test_the_calendar_draws_the_whole_bill(self, seed_user):
        """$70.00 paid and $50.00 to come is $120.00: what the bill comes to in all."""
        assert _drawn_on_the_calendar(seed_user) == [("Electric", Decimal("120.00"))]


class TestCoveredAndStillOpen:
    """$120.00 paid of $120.00 and not closed: nothing is left to pay of it."""

    def test_it_is_on_no_list_of_what_is_due(self, seed_user, electric):
        """Off the dashboard, the balance check and the paycheck's total; the calendar draws it."""
        paid_in_part(electric, Decimal("120.00"), on=JAN_17)
        db.session.commit()

        assert _dashboard(seed_user) == (EMPTY_LIST, _NOTHING)
        assert not _offered_by_the_balance_check(seed_user)
        assert _drawn_on_the_calendar(seed_user) == [("Electric", Decimal("120.00"))]

    def test_more_than_was_planned_leaves_nothing_to_come(self, seed_user, electric):
        """$130.00 paid of $120.00: nothing is left, and it comes to the $130.00 that moved."""
        paid_in_part(electric, Decimal("130.00"), on=JAN_17)
        db.session.commit()

        assert remaining_by_key(
            [electric], _pass(seed_user).amounts(),
        ) == {electric.id: _NOTHING}
        assert _drawn_on_the_calendar(seed_user) == [("Electric", Decimal("130.00"))]


@pytest.mark.parametrize(("already", "counted"), [
    ("20.00", ["Phone"]),
    ("50.00", EMPTY_LIST),
], ids=["part", "all"])
def test_a_bill_paid_by_hand_is_to_pay_while_something_is_left(
    seed_user, seed_periods, monkeypatch, already, counted,
):
    """The $50.00 phone due Jan 20: counted with $20.00 paid, and not with $50.00."""
    freeze_today(monkeypatch, JAN_20)
    phone = monthly_bill(seed_user, seed_periods[1], 20)
    paid_in_part(phone, Decimal(already), on=JAN_17)
    db.session.commit()

    now = to_pay_now(_pass(seed_user), JAN_20)

    assert [bill.name for bill in now.bills] == counted
