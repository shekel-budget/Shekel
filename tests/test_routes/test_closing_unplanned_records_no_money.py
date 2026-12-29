"""Closing the money set aside for one-time expenses never records its amount (step#6129).

$350.00 is set aside in a paycheck, and what came out of it is on the one-time expenses
themselves.  Paid on an ordinary envelope nobody bought anything under records its whole
amount as spent; on this one that is $350.00 that never moved.  So each door that closes an
item closes this one at the purchases put inside it, usually none, and lets the rest go.

The one rule is ``transaction_service.settles_from_entries``.  Each door that asks it is
driven here beside an ordinary envelope of the same $350.00, which still does what it did.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, balance_at
from app.services.statement_match import RowKind, review_set
from tests._carried_envelopes import envelope_item, press_carry_forward, spend_on_payday
from tests._events import events_of, payment_of, purchases_of
from tests._form_controls import press
from tests._popups import bills_popup
from tests._reconcile_ticks import OBSERVED_ON, panel_typed_for, tick_and_save
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import generate_row_of, outstanding_set_of, resolved_amount
from tests._unplanned import set_aside

#: What checking opened with, and what is left of it with $350.00 held back.
_OPENED = Decimal("1000.00")
_HOLDING = Decimal("650.00")


def _groceries(seed_user, period):
    """An ordinary envelope of $350.00 in *period*, committed: what each door did before."""
    row = generate_row_of(envelope_item(seed_user, amount="350.00"), period)
    db.session.commit()
    return row


def _is(row, status):
    """Whether *row*, read again, is *status*."""
    db.session.expire_all()
    return db.session.get(Transaction, row.id).status_id == ref_cache.status_id(status)


def _checking_after(seed_user, period):
    """What checking comes to the day after *period* begins, everything planned counted."""
    db.session.expire_all()
    return balance_at(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
        period.start_date + timedelta(days=1),
    )


class TestPaid:
    """The grid's Paid button, and the item's own popup."""

    @staticmethod
    def _press_the_grids(client, row):
        """The cell's button, which posts nothing but the press."""
        return client.post(f"/transactions/{row.id}/mark-done")

    @staticmethod
    def _press_the_popups(client, row):
        """The popup's button, with what the popup holds."""
        return press(bills_popup(client, row), "Put $350.00 back").send(client)

    @pytest.mark.parametrize("pressed", ["_press_the_grids", "_press_the_popups"])
    def test_nothing_bought_inside_records_nothing(
        self, auth_client, seed_user, seed_periods_today, pressed,
    ):
        """It is Paid with no money recorded, and its $350.00 is checking's again."""
        running, after = seed_periods_today[4:6]
        _item, (row,) = set_aside(seed_user, running)
        assert _checking_after(seed_user, after) == _HOLDING

        answer = getattr(self, pressed)(auth_client, row)

        assert answer.status_code == 200, answer.data[:400]
        assert _is(row, StatusEnum.DONE)
        assert not events_of(row)
        assert _checking_after(seed_user, after) == _OPENED

    def test_a_purchase_inside_is_all_it_records(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$20.00 bought inside it: $20.00 is spent, and $330.00 goes back."""
        running = seed_periods_today[4]
        _item, (row,) = set_aside(seed_user, running)
        spend_on_payday(row, "20.00")

        answer = self._press_the_grids(auth_client, row)

        assert answer.status_code == 200, answer.data[:400]
        assert _is(row, StatusEnum.DONE)
        assert payment_of(row) is None
        assert [bought.amount for bought in purchases_of(row)] == [Decimal("20.00")]
        # $1,000.00 less the $20.00, in the next paycheck: a purchase whose day at the bank
        # nobody recorded counts from tomorrow on.
        assert _checking_after(seed_user, seed_periods_today[5]) == Decimal("980.00")

    def test_an_ordinary_envelope_still_records_its_amount(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Groceries, paid with nothing bought under it, is $350.00 spent."""
        row = _groceries(seed_user, seed_periods_today[4])

        self._press_the_grids(auth_client, row)

        assert payment_of(row).amount == Decimal("350.00")

    def test_once_paid_its_popup_offers_no_amount_to_correct(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No payment was recorded, so there is no box for its amount; Groceries has one."""
        _item, (row,) = set_aside(seed_user, seed_periods_today[4])
        groceries = _groceries(seed_user, seed_periods_today[4])
        for paid in (row, groceries):
            self._press_the_grids(auth_client, paid)

        assert 'name="settled_amount"' not in bills_popup(auth_client, row)
        assert 'name="settled_amount"' in bills_popup(auth_client, groceries)

    def test_an_amount_sent_anyway_is_refused(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A page drawn before it was set aside posts $350.00: nothing is saved."""
        _item, (row,) = set_aside(seed_user, seed_periods_today[4])

        answer = auth_client.patch(f"/transactions/{row.id}", data={
            "status_id": str(ref_cache.status_id(StatusEnum.DONE)),
            "settled_amount": "350.00",
            "version_id": row.version_id,
        })

        assert answer.status_code == 400
        assert _is(row, StatusEnum.PROJECTED)
        assert not events_of(row)

    def test_reopened_it_holds_its_money_back_again(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The popup says what reopening holds back, and checking is $350.00 lower again."""
        ahead = seed_periods_today[5]
        _item, (row,) = set_aside(seed_user, ahead)
        self._press_the_grids(auth_client, row)
        popup = bills_popup(auth_client, row)
        assert "$350.00" in popup

        answer = press(popup, "Reopen").send(auth_client)

        assert answer.status_code == 200, answer.data[:400]
        assert _is(row, StatusEnum.PROJECTED)
        assert _checking_after(seed_user, ahead) == _HOLDING


class TestReconcile:
    """The list of what to tick against a balance typed for Jan 10."""

    @staticmethod
    def _offered(seed_user):
        """``{row id: (amount, whether it may be corrected)}``, as the list offers it."""
        return {
            group.key: (group.settle.amount, group.settle.is_correctable)
            for group in outstanding_set_of(panel_typed_for(seed_user)).groups
            if group.settle is not None
        }

    def test_untouched_it_is_not_offered(self, seed_user, seed_periods):
        """There is nothing to tick: no money moved.  Groceries is, at its $350.00."""
        _item, (row,) = set_aside(seed_user, seed_periods[0])
        groceries = _groceries(seed_user, seed_periods[0])

        offered = self._offered(seed_user)

        assert row.id not in offered
        assert offered[groceries.id] == (Decimal("350.00"), True)

    def test_with_a_purchase_a_tick_records_that_alone(self, seed_user, seed_periods):
        """$20.00 bought inside it on its payday: offered and closed at $20.00."""
        _item, (row,) = set_aside(seed_user, seed_periods[0])
        spend_on_payday(row, "20.00")
        assert self._offered(seed_user)[row.id] == (Decimal("20.00"), False)

        assert tick_and_save(
            panel_typed_for(seed_user, observed_on=OBSERVED_ON), rows=[row.id],
        ) == 1

        assert _is(row, StatusEnum.DONE)
        assert payment_of(row) is None


def test_no_bank_line_is_matched_to_it(seed_user, seed_periods):
    """A $350.00 withdrawal on its payday finds nothing, and Groceries' payment once there."""
    set_aside(seed_user, seed_periods[0])
    a_bank_line(
        seed_user, an_import(seed_user), amount="-350.00",
        posted_on=seed_periods[0].start_date,
    )
    db.session.commit()
    assert not review_set(a_scope(seed_user)).proposals

    groceries = _groceries(seed_user, seed_periods[0])

    (proposal,) = review_set(a_scope(seed_user)).proposals
    assert [(row.kind, row.row_id) for row in proposal.rows] == [
        (RowKind.TRANSACTION, groceries.id),
    ]


class TestCarryForward:
    """The paycheck's own close, which let the rest go before this too."""

    def test_back_to_checking_closes_it_at_nothing(self, seed_user, seed_periods_today):
        """$350.00 goes back, and the next paycheck's $350.00 is its own."""
        item, (ended, running) = set_aside(
            seed_user, *seed_periods_today[3:5],
            left_over=LeftoverAnswerEnum.BACK_TO_CHECKING,
        )

        press_carry_forward(seed_user, *seed_periods_today[3:5])

        assert _is(ended, StatusEnum.DONE)
        assert not events_of(ended)
        assert resolved_amount(running) == Decimal("350.00")
        assert db.session.query(Transaction).filter_by(template_id=item.id).count() == 2

    def test_carried_over_it_adds_to_the_next(self, seed_user, seed_periods_today):
        """The same $350.00 set to carry over makes the next paycheck's $700.00."""
        _item, (ended, running) = set_aside(seed_user, *seed_periods_today[3:5])

        press_carry_forward(seed_user, *seed_periods_today[3:5])

        assert _is(ended, StatusEnum.DONE)
        assert not events_of(ended)
        assert resolved_amount(running) == Decimal("700.00")
