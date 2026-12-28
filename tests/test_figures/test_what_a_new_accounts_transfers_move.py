"""What step#7251's module says of a transfer near the day one of its accounts was opened.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up transfers of 100.00.
Savings is opened with 700.00 on the third payday, and a HYSA with 40.00.
"""

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import transfer_service
from tests._test_helpers import (
    an_entered_day,
    create_account_via_service,
    create_transfer,
)
from tests.test_figures._expecting import MODULES, expect

_SAYS_IT = MODULES / "a_transfer_says_how_an_opening_counts_it.py"

#: What the page of each says before the step: the payment, its box and the plan's amount, or
#: the plan and its box.
_PAID, _UNPAID = "100.00, 100.00, 100.00", "100.00, 100.00"


class _Transfers:
    """Checking, three accounts opened on the third payday, and transfers of 100.00 among them."""

    def __init__(self, seed_user, periods):
        """Open the three."""
        self.seed_user, self.periods = seed_user, periods
        self.accounts = {"checking": seed_user["account"], **{
            kind: create_account_via_service(
                seed_user, db.session, kind, kind, Decimal(holds), self.day())
            for kind, holds in (
                ("Savings", "700.00"), ("HYSA", "40.00"), ("Credit Card", "-50.00"))
        }}
        db.session.commit()

    def day(self, after=0, *, payday=2):
        """That many days after a payday, the third's and the day they opened if no other."""
        return self.periods[payday].start_date + timedelta(days=after)

    def page_of(self, ends, planned_for, filed, *, is_paid=True, **stated):
        """The page of one between *ends*, planned for *planned_for* in the paycheck *filed*."""
        xfer = create_transfer(
            self.seed_user, *(self.accounts[end] for end in ends), self.periods[filed],
            Decimal("100.00"), due_date=planned_for,
        )
        db.session.commit()
        if is_paid:
            transfer_service.settle_transfer(xfer.id, xfer.user_id, **stated)
            db.session.commit()
        return f"page/transfers/transfer-{xfer.id}/full-edit"


@pytest.fixture(name="transfers")
def _transfers(seed_user, seed_periods_today):
    """The accounts, and no transfer yet."""
    return _Transfers(seed_user, seed_periods_today)


def _becomes(tmp_path, before, after):
    """Check that the module makes *after* of a reading whose pages each say *before*."""
    done, written = expect(
        tmp_path, _SAYS_IT.read_text(encoding="utf-8"), dict.fromkeys(after, before))

    assert done.returncode == 0, done.stderr
    assert json.loads(written.read_text(encoding="utf-8")) == after


_INTO, _OUT_OF, _BOTH = ("checking", "Savings"), ("Savings", "checking"), ("Savings", "HYSA")


def test_a_paid_one_says_it_twice_above_its_plan(transfers, tmp_path):
    """To the end of the paycheck after the one it opened in, the day before the fifth payday."""
    last_day = transfers.day(-1, payday=4)

    _becomes(tmp_path, _PAID, {
        transfers.page_of(_INTO, transfers.day(1), 2): "100.00, 100.00, 700.00, 700.00, 100.00",
        transfers.page_of(_OUT_OF, last_day, 3): "100.00, 100.00, 700.00, 700.00, 100.00",
        transfers.page_of(_BOTH, last_day, 3):
            "100.00, 100.00, 700.00, 700.00, 40.00, 40.00, 100.00",
    })


def test_an_unpaid_one_is_asked_once_at_the_end(transfers, tmp_path):
    """Planned by the day the account opened."""
    _becomes(tmp_path, _UNPAID, {
        transfers.page_of(_INTO, transfers.day(), 1, is_paid=False): "100.00, 100.00, 700.00",
        transfers.page_of(_BOTH, transfers.day(), 2, is_paid=False):
            "100.00, 100.00, 700.00, 40.00",
    })


def test_the_rest_say_what_they_said(transfers, tmp_path):
    """Paid: planned for the fifth payday, or its own day in savings typed.

    Unpaid: planned the day after savings opened, or into a card.
    """
    typed_day = transfer_service.SideDay(
        transfers.accounts["Savings"].id, an_entered_day(transfers.day(1)))

    _becomes(tmp_path, _PAID, dict.fromkeys((
        transfers.page_of(_INTO, transfers.day(payday=4), 4),
        transfers.page_of(_INTO, transfers.day(1), 3, side_days=(typed_day,)),
    ), _PAID))
    _becomes(tmp_path, _UNPAID, dict.fromkeys((
        transfers.page_of(_INTO, transfers.day(1), 5, is_paid=False),
        transfers.page_of(("checking", "Credit Card"), transfers.day(1), 2, is_paid=False),
    ), _UNPAID))
