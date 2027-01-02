"""
Shekel Budget App -- an unpaid item with nothing to pay is on no list of what is due

step#3845, ruling#7018.  An envelope spent whole and carried forward leaves an empty
``$0.00`` row in the next paycheck (ruling#4902).  The dashboard listed it "$0.00, overdue",
the calendar drew it "$0", and Reconcile offered it a tick whose save was refused.  Each list
now asks one question, :func:`app.services.nothing_to_pay.has_nothing_to_pay`, and the grid
keeps the row.

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30 and fortnightly on, saved
through May 21, with paydays estimated on from May 22.  Checking starts at $1,000.00.  Each
test of a list holds the day it reads on.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import (
    calendar_service,
    carry_forward_service,
    cash_ledger,
    dashboard_service,
    entry_service,
    reconcile_service,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.grid_view_service import draws_blank
from app.services.nothing_to_pay import has_nothing_to_pay
from app.services.transfer_legs import cell_key, leg_of
from tests._carried_envelopes import (
    envelope_item,
    purchase_on_jan_5,
    repeats_in_no_seeded_paycheck,
)
from tests._empty import EMPTY_LIST
from tests._events import bought, purchases_of
from tests._reconcile_ticks import panel_typed_for
from tests._test_helpers import (
    add_txn,
    bare_expense_template,
    create_account_of_type,
    create_transfer,
    dashboard_section,
    freeze_today,
    generate_row_of,
    make_cadence_rule,
    outstanding_set_of,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY

_ZERO = Decimal("0.00")
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)


def _envelope(seed_user, period, *purchases, name="Father's Day"):
    """Return a yearly ``$100.00`` Father's Day envelope in *period* holding *purchases*."""
    template = envelope_item(seed_user, name=name)
    row = generate_row_of(template, period)
    repeats_in_no_seeded_paycheck(template)
    for amount in purchases:
        purchase_on_jan_5(row, amount)
    db.session.commit()
    return row


def _carried(seed_user, seed_periods, *purchases, **item):
    """Return ``(spent, target)``: the envelope of the first paycheck carried into the second."""
    spent = _envelope(seed_user, seed_periods[0], *purchases, **item)
    carry_forward_service.carry_forward_unpaid(
        seed_periods[0].id, seed_periods[1].id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()
    return spent, spent.rolled_into


def _savings(seed_user):
    """A savings account to move money into."""
    return create_account_of_type(seed_user, db.session, "Savings", "Rainy Day")


def _rent(seed_user, period):
    """A ``$50.00`` bill due Jan 16, so no list here is empty for want of anything to hold."""
    row = add_txn(
        db.session, seed_user, period, "Rent", Decimal("50.00"), due_date=_JAN_16,
    )
    db.session.commit()
    return row


def _due(seed_user, day):
    """The dashboard's due list on *day*, as ``[(name, amount)]``."""
    pulse = dashboard_service.compute_pulse_section(
        dashboard_section(seed_user["user"].id, as_of=day),
    )
    return [(bill["name"], bill["amount"]) for bill in pulse["due_soon"]]


def _drawn(seed_user, month, day):
    """What the calendar's *month* of 2026 draws, read on *day*: ``{day: [(name, amount)]}``."""
    summary = calendar_service.get_month_detail(
        seed_user["user"].id, 2026, month, today=day, user_settings=None, account_id=None,
    )
    return {
        on: [(entry.name, entry.amount) for entry in entries]
        for on, entries in summary.day_entries.items() if entries
    }


def _offered(seed_user, day):
    """The statement typed for *day*, and what Reconcile offers to settle against it."""
    statement = panel_typed_for(seed_user, observed_on=day)
    return statement, {
        group.name: group.settle for group in outstanding_set_of(statement).groups
        if group.settle is not None
    }


class TestTheRowASpentEnvelopeLeaves:
    """``$60.00`` and ``$40.00`` spent of ``$100.00``, carried from Jan 2 to Jan 16."""

    def test_it_is_on_none_of_the_three_lists(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Read Jan 20: the ``$50.00`` rent is on each and the empty row, due Jan 16, on none."""
        freeze_today(monkeypatch, _JAN_20)
        _, empty = _carried(seed_user, seed_periods, "60.00", "40.00")
        rent = _rent(seed_user, seed_periods[1])
        assert (empty.name, empty.due_date) == ("Father's Day", _JAN_16)

        fifty = Decimal("50.00")
        assert _due(seed_user, _JAN_20) == [("Rent", fifty)]
        assert _drawn(seed_user, 1, _JAN_20)[16] == [("Rent", fifty)]
        _, offers = _offered(seed_user, _JAN_20)
        assert {name: (offer.key, offer.amount) for name, offer in offers.items()} == {
            "Rent": (rent.id, fifty),
        }

    def test_it_is_back_on_all_three_with_the_money_of_a_purchase_removed(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """The ``$40.00`` removed: ``100 - 60 = $40.00`` rolls in, due at ``$40.00`` on each."""
        freeze_today(monkeypatch, _JAN_20)
        spent, _empty = _carried(seed_user, seed_periods, "60.00", "40.00")
        errant = next(
            one for one in purchases_of(spent) if one.amount == Decimal("40.00")
        )
        entry_service.delete_entry(errant.ref, seed_user["user"].id)
        db.session.commit()

        forty = Decimal("40.00")
        assert _due(seed_user, _JAN_20) == [("Father's Day", forty)]
        assert _drawn(seed_user, 1, _JAN_20)[16] == [("Father's Day", forty)]
        _, offers = _offered(seed_user, _JAN_20)
        assert {name: offer.amount for name, offer in offers.items()} == {
            "Father's Day": forty,
        }

    def test_a_save_of_everything_offered_is_taken(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Every tick Reconcile offers, saved with its box as drawn: the rent is Paid.

        The empty row's box posted ``$0.00``, which refused the rent with it.
        """
        freeze_today(monkeypatch, _JAN_20)
        _, empty = _carried(seed_user, seed_periods, "60.00", "40.00")
        rent = _rent(seed_user, seed_periods[1])
        statement, offers = _offered(seed_user, _JAN_20)

        assert reconcile_service.record_reconciliation(
            statement,
            reconcile_service.Ticks(
                entry_ids=set(),
                transaction_ids={offer.key for offer in offers.values()},
                corrections={offer.key: offer.amount for offer in offers.values()},
                transfer_ids=set(),
                transfer_corrections={},
                shown={offer.key: offer.amount for offer in offers.values()},
            ),
        ) == 1
        db.session.commit()

        assert rent.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert empty.status_id == ref_cache.status_id(StatusEnum.PROJECTED)

    def test_the_grid_still_prints_its_zero(self, seed_user, seed_periods):
        """The lists leave the row out; its cell draws ``$0``, a card's payment's alone blank."""
        _, empty = _carried(seed_user, seed_periods, "60.00", "40.00")

        assert has_nothing_to_pay(empty, _ZERO)
        assert not draws_blank(empty, _ZERO)


class TestAnEnvelopeWithPurchasesIsNotEmpty:
    """Planned at ``$0.00``, or ``$0.00`` to record, with something bought: still to be closed."""

    def test_the_empty_row_is_due_once_something_is_bought_under_it(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """``$20.00`` bought Jan 17 under the row planned at ``$0.00``: due, and ``$20.00`` over.

        The dashboard shows an envelope at what it was planned at (rule E-21), so the row's
        amount is ``$0.00`` there, and the calendar draws ``0 left + 20 spent = $20.00``.
        """
        freeze_today(monkeypatch, _JAN_20)
        _, row = _carried(seed_user, seed_periods, "60.00", "40.00")
        assert _due(seed_user, _JAN_20) == EMPTY_LIST

        bought(row, Decimal("20.00"), date(2026, 1, 17))
        db.session.commit()

        assert _due(seed_user, _JAN_20) == [("Father's Day", _ZERO)]
        assert _drawn(seed_user, 1, _JAN_20)[16] == [("Father's Day", Decimal("20.00"))]

    def test_a_purchase_and_its_refund_are_still_offered(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """``40 - 40 = $0.00`` to record: Reconcile offers the close, with no box to type in.

        Closing it lets the ``$100.00`` planned go, which is why it is on the list.
        """
        freeze_today(monkeypatch, _JAN_20)
        _envelope(seed_user, seed_periods[0], "40.00", "-40.00")

        _, offers = _offered(seed_user, _JAN_20)

        assert [(name, offer.amount, offer.is_correctable) for name, offer in offers.items()] == [
            ("Father's Day", _ZERO, False),
        ]


class TestTheQuestion:
    """``has_nothing_to_pay`` itself: unpaid, ``$0.00``, and nothing recorded."""

    def test_each_part_of_it_alone_is_not_enough(self, seed_user, seed_periods):
        """One case apart from an empty row on each part, and both sides of a transfer."""
        first = seed_periods[0]
        moved = create_transfer(
            seed_user, seed_user["account"], _savings(seed_user), first, Decimal("25.00"),
        )
        empty = add_txn(db.session, seed_user, first, "Empty", _ZERO, is_envelope=True)
        deposit = add_txn(db.session, seed_user, first, "Refund", _ZERO, is_income=True)
        cancelled = add_txn(
            db.session, seed_user, first, "Off", _ZERO, status_enum=StatusEnum.CANCELLED,
        )
        paid = add_txn(
            db.session, seed_user, first, "Paid at nothing", _ZERO,
            status_enum=StatusEnum.DONE, settled_amount=_ZERO,
        )
        refunded = _envelope(seed_user, first, "40.00", "-40.00")
        checking = seed_user["account"].id

        assert {
            "an empty envelope": has_nothing_to_pay(empty, _ZERO),
            "a deposit of nothing": has_nothing_to_pay(deposit, _ZERO),
            "a transfer's paying side": has_nothing_to_pay(leg_of(moved, checking), _ZERO),
            "a transfer's other side": has_nothing_to_pay(
                leg_of(moved, moved.to_account_id), _ZERO,
            ),
            "a cent": has_nothing_to_pay(empty, Decimal("0.01")),
            "Cancelled": has_nothing_to_pay(cancelled, _ZERO),
            "Paid": has_nothing_to_pay(paid, _ZERO),
            "a purchase and its refund": has_nothing_to_pay(refunded, _ZERO),
        } == {
            "an empty envelope": True,
            "a deposit of nothing": True,
            "a transfer's paying side": True,
            "a transfer's other side": True,
            "a cent": False,
            "Cancelled": False,
            "Paid": False,
            "a purchase and its refund": False,
        }

    def test_with_nothing_bought_every_list_holds_the_same_figure(
        self, seed_user, seed_periods,
    ):
        """What is left of it, what it comes to and what a tick records are one number.

        So the answer does not turn on which of the three a list passes: a ``$50.00``
        bill, a ``$25.00`` transfer, and rows of the second paycheck that ``$30.00`` spent
        (``100 - 30 = $70.00`` rolled in) and ``$100.00`` spent (``$0.00``) leave.
        """
        _, topped_up = _carried(seed_user, seed_periods, "30.00")
        _, empty = _carried(seed_user, seed_periods, "100.00", name="Mother's Day")
        second = seed_periods[1]
        moved = leg_of(
            create_transfer(
                seed_user, seed_user["account"], _savings(seed_user), second, Decimal("25.00"),
            ),
            seed_user["account"].id,
        )
        rent = _rent(seed_user, second)
        items = [rent, moved, topped_up, empty]
        amounts = BalanceContext.build(seed_user["user"].id).amounts()

        expected = dict(zip(
            map(cell_key, items),
            (Decimal("50.00"), Decimal("25.00"), Decimal("70.00"), _ZERO),
        ))
        assert cash_ledger.remaining_by_key(items, amounts) == expected
        assert cash_ledger.whole_amounts_by_key(items, amounts) == expected
        assert transaction_service.settle_amounts_by_key(items, amounts) == expected


class TestPastTheLastSavedPaycheck:
    """An occurrence with no row yet: its price alone says whether it is drawn."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_definition_priced_at_nothing_is_not_estimated(self, seed_user, monkeypatch):
        """June, read Mar 20: the ``$50.00`` phone bill on the 10th, and no ``$0.00`` one."""
        freeze_today(monkeypatch, date(2026, 3, 20))
        for name, price in (("Phone", "50.00"), ("Nothing yet", "0.00")):
            template = bare_expense_template(db.session, seed_user, name=name)
            state_template_price(template, Decimal(price))
            make_cadence_rule(template, MONTHLY, fires_on_day=10)
        db.session.commit()

        assert _drawn(seed_user, 6, date(2026, 3, 20)) == {
            10: [("Phone", Decimal("50.00"))],
        }
