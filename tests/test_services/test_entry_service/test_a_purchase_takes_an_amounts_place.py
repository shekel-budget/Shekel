"""A purchase added to an envelope closed at one amount takes that amount's place (ruling#7829).

step#6239.  Gas is closed at the ``$80.00`` planned with nothing listed, and what was really
bought is added since: Gas is what was bought, and stays closed on the day it was.  Each case
reads what the envelope holds, and the forecast where money would come out differently.

**The calendar** is ``seed_periods``': Gas is in the paycheck of Jan 16 to Jan 29, closed on Jan
17 and read on Jan 20.  Checking starts at $1,000.00.
"""

import logging
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import MatchedToABankLine, ValidationError
from app.extensions import db
from app.services import entry_service, transaction_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.row_valuation import settled_figure
from app.models.account import AccountAnchorHistory
from tests._cards import add_card, add_savings
from tests._electric_in_parts import JAN_16, JAN_17, JAN_20, JAN_29
from tests._empty import EMPTY_TUPLE
from tests._events import (
    bought,
    in_balance,
    match_on,
    paid,
    paid_in_part,
    payments_of,
    purchases_of,
    reopened,
    shown,
)
from tests._reconcile_ticks import balance_typed_for
from tests._test_helpers import (
    freeze_today,
    generate_row_of,
    leftover_answer_for,
    make_expense_template,
)

_PLANNED = Decimal("80.00")
_AT_THE_PUMP = Decimal("41.25")
_JAN_19 = date(2026, 1, 19)


@pytest.fixture(name="gas")
def _gas(seed_user, seed_periods, monkeypatch):
    """Gas, an $80.00 envelope of Jan 16's paycheck with nothing bought, read on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            is_envelope=True,
        ),
        seed_periods[1],
    )
    db.session.commit()
    return row


@pytest.fixture(name="closed_gas")
def _closed_gas(gas):
    """Gas closed on Jan 17 at its $80.00."""
    paid(gas, on=JAN_17)
    db.session.commit()
    return gas


def _made_an_envelope(row):
    """Say a bill's leftover money goes back to checking: it is an envelope from here on."""
    row.template.leftover_answer_id = leftover_answer_for(is_envelope=True)
    db.session.commit()


def _add(row, amount, on=_JAN_19, **says):
    """Add a purchase of *amount* to *row*, committed."""
    made = bought(row, Decimal(amount), on, **says)
    db.session.commit()
    return made


def _holds(row):
    """What *row* holds: the amounts it was paid at, and those of its purchases."""
    return (
        [abs(one.amount) for one in payments_of(row)],
        [one.amount for one in purchases_of(row)],
    )


def _is_paid(row):
    """Whether *row* stands at Paid."""
    return row.status_id == ref_cache.status_id(StatusEnum.DONE)


def _paychecks_end(row):
    """What checking is forecast to hold on Jan 29, the paycheck's last day."""
    return cash_balance_at(row.account, BalanceContext.build(row.user_id), JAN_29)


class TestTheAmountGivesWay:
    """The purchase is all the envelope cost, and the envelope is as closed as it was."""

    def test_gas_is_what_was_bought(self, closed_gas):
        """1000.00 - 80.00 = $920.00 before, and 1000.00 - 41.25 = $958.75 after."""
        assert _paychecks_end(closed_gas) == Decimal("920.00")

        _add(closed_gas, "41.25", description="Fuel stop")

        assert _holds(closed_gas) == ([], [_AT_THE_PUMP])
        assert settled_figure(closed_gas) == _AT_THE_PUMP
        assert _paychecks_end(closed_gas) == Decimal("958.75")
        assert _is_paid(closed_gas)
        assert closed_gas.closed_on == JAN_17, "the day it was closed, not the day of the purchase"

    def test_a_second_purchase_joins_the_first(self, closed_gas):
        """41.25 + 30.00 = $71.25: there is no amount left to take the place of."""
        _add(closed_gas, "41.25")
        _add(closed_gas, "30.00")

        assert _holds(closed_gas) == ([], [_AT_THE_PUMP, Decimal("30.00")])
        assert settled_figure(closed_gas) == Decimal("71.25")
        assert closed_gas.closed_on == JAN_17

    def test_more_than_the_amount_was_counts_in_full(self, closed_gas):
        """$91.20 bought in an envelope closed at $80.00: it cost $91.20, $908.80 is left."""
        _add(closed_gas, "91.20")

        assert settled_figure(closed_gas) == Decimal("91.20")
        assert _paychecks_end(closed_gas) == Decimal("908.80")

    def test_it_is_what_undo_the_purchase_and_paid_come_to(self, gas):
        """The three presses the one act stands for leave the same money in the same places."""
        paid(gas, on=JAN_17)
        reopened(gas)
        _add(gas, "41.25")
        paid(gas, on=JAN_17)
        db.session.commit()

        assert _holds(gas) == ([], [_AT_THE_PUMP])
        assert _is_paid(gas) and gas.closed_on == JAN_17
        assert _paychecks_end(gas) == Decimal("958.75")

    def test_the_purchase_taken_away_again_leaves_nothing_spent(self, closed_gas):
        """The $80.00 is gone for good: Gas is closed with nothing in it, at $0.00."""
        purchase = _add(closed_gas, "41.25")

        entry_service.delete_entry(purchase.ref, closed_gas.user_id)
        db.session.commit()

        assert _holds(closed_gas) == ([], [])
        assert (settled_figure(closed_gas), _is_paid(closed_gas)) == (Decimal("0.00"), True)
        assert _paychecks_end(closed_gas) == Decimal("1000.00")

    def test_opened_again_it_holds_the_purchase_alone(self, closed_gas):
        """Reopen takes no payment away, there being none: $38.75 of the $80.00 is left."""
        _add(closed_gas, "41.25")

        reopened(closed_gas)
        db.session.commit()

        assert _holds(closed_gas) == ([], [_AT_THE_PUMP])
        assert closed_gas.closed_on is None
        # 1000.00 - 41.25 bought - 38.75 still held for it
        assert _paychecks_end(closed_gas) == Decimal("920.00")


class TestWhatGoesWithTheAmount:
    """The account it was paid from and a tick, as an undone payment's go."""

    def test_savings_has_its_money_back(self, seed_user, gas):
        """Paid from Savings, and the purchase from checking, which it says itself."""
        savings = add_savings(seed_user)
        paid(gas, on=JAN_17, account=savings)
        db.session.commit()
        kept = cash_balance_at(savings, BalanceContext.build(gas.user_id), JAN_29)

        _add(gas, "41.25")

        read_pass = BalanceContext.build(gas.user_id)
        assert cash_balance_at(savings, read_pass, JAN_29) == kept + _PLANNED
        assert _paychecks_end(gas) == Decimal("958.75")

    def test_a_tick_in_a_typed_balance(self, gas):
        """The balance typed for Jan 20 had the $80.00 in it, and nobody says it has the $41.25.

        Checking follows the records and not the tick (**ruling#5020**): $920.00, then $958.75.
        """
        typed = db.session.get(
            AccountAnchorHistory, balance_typed_for(gas.account_id, JAN_20).anchor_id,
        )
        assert in_balance(typed, gas).side.in_balance_id == typed.id
        db.session.commit()
        assert _paychecks_end(gas) == Decimal("920.00")

        _add(gas, "41.25")

        (purchase,) = purchases_of(gas)
        assert (_holds(gas), purchase.side.in_balance_id) == (([], [_AT_THE_PUMP]), None)
        assert _paychecks_end(gas) == Decimal("958.75")

    def test_a_card_it_was_put_on_is_logged(self, seed_user, seed_periods, monkeypatch, caplog):
        """A bill put on the Visa and made an envelope since: the $80.00 comes off the card."""
        freeze_today(monkeypatch, JAN_20)
        visa = add_card(seed_user)
        gas = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            ),
            seed_periods[1],
        )
        transaction_service.mark_as_credit(gas)
        _made_an_envelope(gas)

        with caplog.at_level(logging.INFO):
            _add(gas, "41.25")

        assert _holds(gas) == ([], [_AT_THE_PUMP])
        assert [
            record.card_account_id for record in caplog.records
            if getattr(record, "event", None) == "credit_unmarked"
        ] == [visa.id]


class TestWhichAmountsGiveWay:
    """What an envelope lists decides, and not what became of it."""

    def test_every_amount_of_a_bill_made_an_envelope(self, seed_user, seed_periods, monkeypatch):
        """$30.00 on Jan 16 and the $50.00 left on Jan 17, a bill then: $41.25 is all it cost.

        It says it was closed on Jan 17, the day it was paid in full.
        """
        freeze_today(monkeypatch, JAN_20)
        gas = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            ),
            seed_periods[1],
        )
        paid_in_part(gas, Decimal("30.00"), on=JAN_16)
        paid(gas, on=JAN_17)
        _made_an_envelope(gas)
        assert _holds(gas) == ([Decimal("30.00"), Decimal("50.00")], [])

        _add(gas, "41.25")

        assert _holds(gas) == ([], [_AT_THE_PUMP])
        assert (gas.closed_on, _paychecks_end(gas)) == (JAN_17, Decimal("958.75"))

    def test_an_envelope_that_lists_a_purchase_takes_another_beside_it(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$30.00 paid in part as a bill, then $41.25 bought and closed: $5.00 more is $76.25.

        The $30.00 was known to be apart from its purchases before it was closed.
        """
        freeze_today(monkeypatch, JAN_20)
        gas = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            ),
            seed_periods[1],
        )
        paid_in_part(gas, Decimal("30.00"), on=JAN_16)
        _made_an_envelope(gas)
        _add(gas, "41.25")
        paid(gas, on=_JAN_19)
        db.session.commit()

        _add(gas, "5.00")

        assert _holds(gas) == ([Decimal("30.00")], [_AT_THE_PUMP, Decimal("5.00")])
        # 30.00 + 41.25 + 5.00
        assert settled_figure(gas) == Decimal("76.25")

    def test_an_open_one_keeps_what_it_was_paid(self, seed_user, seed_periods, monkeypatch):
        """$30.00 paid in part and the bill made an envelope: still open, so nothing gives way."""
        freeze_today(monkeypatch, JAN_20)
        gas = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            ),
            seed_periods[1],
        )
        paid_in_part(gas, Decimal("30.00"), on=JAN_16)
        _made_an_envelope(gas)

        _add(gas, "41.25")

        assert _holds(gas) == ([Decimal("30.00")], [_AT_THE_PUMP])
        assert gas.closed_on is None


class TestTheAmountStays:
    """Where the purchase is refused, the envelope is as it was."""

    def test_a_refused_purchase_takes_nothing_off(self, closed_gas):
        """A purchase of a day to come: refused, and the save writes none of itself."""
        with pytest.raises(ValidationError):
            _add(closed_gas, "41.25", on=date(2026, 1, 21))
        db.session.commit()

        assert _holds(closed_gas) == ([_PLANNED], [])
        assert closed_gas.closed_on is None
        assert _paychecks_end(closed_gas) == Decimal("920.00")

    def test_one_a_bank_line_is_matched_to(self, closed_gas):
        """The bank showed the $80.00: the writer refuses, and match and amount stand."""
        match = shown(payments_of(closed_gas)[0], Decimal("-80.00"), _JAN_19)
        db.session.commit()
        (line_id,) = match.line_ids

        with pytest.raises(MatchedToABankLine):
            _add(closed_gas, "41.25")
        db.session.rollback()

        assert _holds(closed_gas) == ([_PLANNED], [])
        assert purchases_of(closed_gas) == EMPTY_TUPLE
        assert match_on(line_id).event_refs == {payments_of(closed_gas)[0].ref}
        assert closed_gas.closed_on is None
