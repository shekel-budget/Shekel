"""
Shekel Budget App -- a card payment with nothing to pay is left off the lists of what is due

Ruling plan#5174 (plan task plan#5095): the dashboard's due list and the calendar
are lists of money that will move, so a card's payment that comes to $0.00 is on
neither.  A card has one payment each payday whether or not it owes anything by
then, and the two screens drew "Transfer to Visa $0.00, overdue" and "Transfer to
Visa $0".  They ask the rule the grid leaves the cell blank by
(``grid_view_service.draws_blank``), so the payment is back once it has a figure.

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30 and
fortnightly on, saved through May 21, with paydays estimated on from May 22.
The card (``Visa``) owes $0.00 when its books open on Jan 2 and its payment
works out its whole balance each payday
(:mod:`tests.test_services.test_card_payment_price`'s fixture).  Checking starts
at $1,000.  Each test holds the day it reads on.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import CardPaymentModeEnum, SettledDayBasisEnum, StatusEnum
from app.extensions import db
from app.services import calendar_service, dashboard_service, transfer_service
from app.services.settle_day import SettleDay
from tests._test_helpers import (
    add_txn,
    bare_expense_template,
    dashboard_section,
    freeze_today,
    make_cadence_rule,
    on_both_sides,
    state_template_price,
    typed,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_services.test_card_payment_price import (
    _card,
    _row,
    _spend,
    _type_over,
    _works_out,
)

_ZERO = Decimal("0.00")
_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)


def _paid_each_payday(seed_user):
    """The Visa and its payment each payday, nothing owed yet; return ``(card, payment)``."""
    card = _card(seed_user)
    return card, _works_out(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)


def _due(seed_user, monkeypatch, day):
    """The dashboard's due list on *day*, as ``(name, amount)``, and its pulse."""
    freeze_today(monkeypatch, day)
    pulse = dashboard_service.compute_pulse_section(
        dashboard_section(seed_user["user"].id, as_of=day),
    )
    return [(bill["name"], bill["amount"]) for bill in pulse["due_soon"]], pulse


def _month(seed_user, monkeypatch, month, day, account=None):
    """The month view as it renders on *day*, of checking's calendar or *account*'s."""
    freeze_today(monkeypatch, day)
    return calendar_service.get_month_detail(
        seed_user["user"].id, 2026, month, today=day, user_settings=None,
        account_id=None if account is None else account.id,
    )


def _drawn(summary):
    """``{day: [(name, amount), ...]}`` for every day the month draws an item on."""
    return {
        day: [(entry.name, entry.amount) for entry in entries]
        for day, entries in summary.day_entries.items() if entries
    }


def _booked_at_75_and_reverted(row):
    """Settle *row* at a typed $75.00 on Jan 2, then set it back to Projected."""
    transfer_service.settle_transfer(
        row.id, row.user_id, submitted=typed(Decimal("75.00")),
        side_days=on_both_sides(
            row.from_account_id, row.to_account_id,
            SettleDay(day=_JAN_2, basis=SettledDayBasisEnum.ENTERED),
        ),
    )
    db.session.commit()
    transfer_service.update_transfer(
        row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.PROJECTED),
    )
    db.session.commit()


class TestTheDashboardsDueList:
    """What the current paycheck still has to pay."""

    def test_nothing_owed_lists_no_payment_and_no_station(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Read Jan 5, the Jan 2 payment $0.00 and past its date: nothing is due, or overdue."""
        _paid_each_payday(seed_user)

        due, pulse = _due(seed_user, monkeypatch, _JAN_5)

        assert due == []
        assert pulse["due_soon_stations"] == []
        assert pulse["still_due"]["current_period"] == _ZERO

    def test_an_amount_typed_over_it_lists_it(self, seed_user, seed_periods, monkeypatch):
        """$50.00 typed over the Jan 2 payment: due at $50.00, and in still due."""
        _card_, payment = _paid_each_payday(seed_user)
        _type_over(_row(payment, _JAN_2), "50.00")

        due, pulse = _due(seed_user, monkeypatch, _JAN_5)

        assert due == [("Transfer to Visa", Decimal("50.00"))]
        assert pulse["still_due"]["current_period"] == Decimal("50.00")

    def test_one_a_tick_would_book_a_figure_for_is_listed(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Paid at a typed $75.00 and set back: marking it Paid books $75.00 again, so it is due.

        The grid's cell draws it for the same reason (``draws_blank``'s
        *will_book*).
        """
        _card_, payment = _paid_each_payday(seed_user)
        _booked_at_75_and_reverted(_row(payment, _JAN_2))

        due, _pulse = _due(seed_user, monkeypatch, _JAN_5)

        assert [name for name, _amount in due] == ["Transfer to Visa"]

    def test_a_bill_of_zero_is_still_listed(self, seed_user, seed_periods, monkeypatch):
        """The control: a $0.00 bill of the owner's own is no card payment (finding N-344)."""
        _paid_each_payday(seed_user)
        add_txn(
            db.session, seed_user, seed_periods[0], "Snacks", _ZERO, due_date=_JAN_5,
        )
        db.session.commit()

        due, _pulse = _due(seed_user, monkeypatch, _JAN_5)

        assert due == [("Snacks", _ZERO)]


class TestTheCalendar:
    """What each day of a month, or of the year, will move or has moved."""

    def test_the_month_draws_the_payment_that_pays_and_neither_that_does_not(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$800 of groceries on the Visa Jan 3, read Jan 5: a payment on Jan 16 alone.

        The payment pays what the card owes the day before it: $0.00 on Jan 1,
        $800.00 on Jan 15 and 800 - 800 = $0.00 on Jan 29.  So Jan 2 and Jan 30
        draw nothing, on checking's calendar and on the card's.
        """
        card, _payment = _paid_each_payday(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))

        on_checking = _month(seed_user, monkeypatch, 1, _JAN_5)
        on_the_card = _month(seed_user, monkeypatch, 1, _JAN_5, card)

        eight_hundred = Decimal("800.00")
        assert _drawn(on_checking) == {
            3: [("Groceries", eight_hundred)], 16: [("Transfer to Visa", eight_hundred)],
        }
        assert _drawn(on_the_card) == {
            3: [("Groceries", eight_hundred)],
            16: [("Transfer from Checking", eight_hundred)],
        }
        assert (on_checking.total_expenses, on_checking.net) == (
            eight_hundred, Decimal("-800.00"),
        )

    def test_the_year_draws_none_of_them(self, seed_user, seed_periods, monkeypatch):
        """Nothing owed all year, saved paychecks and estimated ones: every month draws nothing."""
        _paid_each_payday(seed_user)
        freeze_today(monkeypatch, _JAN_5)

        year = calendar_service.get_year_overview(
            seed_user["user"].id, 2026, user_settings=None,
        )

        assert [_drawn(month) for month in year.months] == [{}] * 12

    def test_one_marked_paid_at_zero_is_drawn(self, seed_user, seed_periods, monkeypatch):
        """The Jan 2 payment marked Paid: a record of paying nothing, drawn $0.00 and paid."""
        _card_, payment = _paid_each_payday(seed_user)
        paid = _row(payment, _JAN_2)
        # No day: a $0.00 close moved no money, so the door takes none.
        transfer_service.settle_transfer(paid.id, paid.user_id)
        db.session.commit()

        january = _month(seed_user, monkeypatch, 1, _JAN_5)

        assert _drawn(january) == {2: [("Transfer to Visa", _ZERO)]}
        assert january.day_entries[2][0].is_paid

    def test_one_a_tick_would_book_a_figure_for_is_drawn(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Paid at a typed $75.00 and set back to Projected: drawn, as the grid draws it."""
        _card_, payment = _paid_each_payday(seed_user)
        _booked_at_75_and_reverted(_row(payment, _JAN_2))

        january = _month(seed_user, monkeypatch, 1, _JAN_5)

        assert [name for name, _amount in _drawn(january)[2]] == ["Transfer to Visa"]

    def test_past_the_last_saved_paycheck_only_a_payment_that_pays_is_estimated(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """A $50.00 phone bill on the Visa each 10th, June estimated: paid Jun 19, not Jun 5.

        Read Mar 20.  No phone row is written in the saved schedule, which ends
        May 21, so June's bill is the first the card owes: $0.00 on Jun 4, the
        day before the Jun 5 payday, and $50.00 on Jun 18, before Jun 19's.
        """
        card, _payment = _paid_each_payday(seed_user)
        phone = bare_expense_template(db.session, seed_user, name="Phone", account=card)
        state_template_price(phone, Decimal("50.00"))
        make_cadence_rule(phone, MONTHLY, fires_on_day=10)
        db.session.commit()

        june = _month(seed_user, monkeypatch, 6, date(2026, 3, 20))

        fifty = Decimal("50.00")
        assert _drawn(june) == {10: [("Phone", fifty)], 19: [("Transfer to Visa", fifty)]}
        assert june.total_expenses == fifty

    def test_a_bill_of_zero_is_still_drawn(self, seed_user, seed_periods, monkeypatch):
        """The control: a $0.00 bill of the owner's own is no card payment."""
        _paid_each_payday(seed_user)
        add_txn(
            db.session, seed_user, seed_periods[0], "Snacks", _ZERO, due_date=_JAN_5,
        )
        db.session.commit()

        assert _drawn(_month(seed_user, monkeypatch, 1, _JAN_5)) == {
            5: [("Snacks", _ZERO)],
        }
