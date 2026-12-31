"""A tick books what the page showed it would, or the save is refused (step#6239).

The balance check's page says no version of a row, so it says what each row's tick was shown
to book.  Each case draws the list, changes what it was drawn from, and saves the page as it
was drawn: a bill of $180.00, a $500.00 envelope, and a balance typed for Jan 10.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import PageOutOfDate
from app.extensions import db
from app.models.transaction import Transaction
from app.services import reconcile_service
from app.services.row_valuation import settled_figure
from tests._events import bought, paid_in_part, payments_of
from tests._reconcile_ticks import OBSERVED_ON, panel_typed_for
from tests._shown_amounts import shown_on

from ._helpers import _transaction_arm_bill

_JAN_5 = date(2026, 1, 5)
_SEVENTY = Decimal("70.00")


@pytest.fixture(name="bill")
def _bill(seed_user, seed_periods):
    """A $180.00 bill of the first paycheck, unpaid."""
    row = _transaction_arm_bill(seed_user, seed_periods[0], amount="180.00", name="Electric")
    db.session.commit()
    return row


def _save(statement, rows, shown, typed=None):
    """Save *statement*'s page with *rows* ticked, saying what it *shown* for each."""
    landed = reconcile_service.record_reconciliation(
        statement,
        reconcile_service.Ticks(
            entry_ids=set(), transaction_ids={row.id for row in rows},
            corrections=dict(typed or {}), transfer_ids=set(), transfer_corrections={},
            shown=shown,
        ),
    )
    db.session.commit()
    return landed


def _still_open(row):
    """Whether *row* is unpaid, read again after the refused save was rolled back."""
    db.session.rollback()
    return db.session.get(Transaction, row.id).status_id == ref_cache.status_id(
        StatusEnum.PROJECTED,
    )


def test_a_payment_recorded_since_is_not_paid_twice(seed_user, bill):
    """Drawn at $180.00, and $70.00 paid in another tab: refused, and $70.00 is all it holds.

    Saved as drawn it would have recorded $180.00 more on a $180.00 bill, $250.00 in all.
    Drawn again it shows the $110.00 left, and that is what its tick records.
    """
    statement = panel_typed_for(seed_user)
    drawn = shown_on(statement)
    assert drawn == {bill.id: Decimal("180.00")}
    paid_in_part(bill, _SEVENTY, on=_JAN_5)
    db.session.commit()

    with pytest.raises(PageOutOfDate) as refused:
        _save(statement, [bill], drawn, typed={bill.id: Decimal("180.00")})
    assert refused.value.facts == (
        "Electric comes to $110.00 now, which is not what the page showed."
    )
    assert _still_open(bill)
    assert [one.amount for one in payments_of(bill)] == [_SEVENTY]

    redrawn = shown_on(statement)
    assert redrawn == {bill.id: Decimal("110.00")}
    assert _save(statement, [bill], redrawn) == 1
    assert settled_figure(bill) == Decimal("180.00")


def test_a_purchase_added_since_does_not_swallow_what_was_typed(
    seed_user, seed_entry_template,
):
    """Drawn empty at $500.00 with $480.00 typed, and $40.00 bought meanwhile: refused.

    Closing it now would record its $40.00 of purchases and drop the $480.00.
    """
    envelope = db.session.get(Transaction, seed_entry_template["transaction"].id)
    statement = panel_typed_for(seed_user)
    drawn = shown_on(statement)
    assert drawn == {envelope.id: Decimal("500.00")}
    bought(envelope, Decimal("40.00"), _JAN_5)
    db.session.commit()

    with pytest.raises(PageOutOfDate, match=r"comes to \$40\.00 now"):
        _save(statement, [envelope], drawn, typed={envelope.id: Decimal("480.00")})
    assert _still_open(envelope)


def test_one_refused_refuses_the_save(seed_user, seed_periods, bill):
    """Beside a second bill that has not changed: neither is recorded."""
    water = _transaction_arm_bill(seed_user, seed_periods[0], amount="30.00", name="Water")
    db.session.commit()
    statement = panel_typed_for(seed_user)
    drawn = shown_on(statement)
    paid_in_part(bill, _SEVENTY, on=_JAN_5)
    db.session.commit()

    with pytest.raises(PageOutOfDate):
        _save(statement, [water, bill], drawn)

    assert _still_open(water)
    assert _still_open(bill)


def test_a_page_that_said_nothing_of_it_is_refused(seed_user, bill):
    """A page left open across the release posts no figure for what it ticks."""
    statement = panel_typed_for(seed_user)

    with pytest.raises(PageOutOfDate) as refused:
        _save(statement, [bill], {})

    assert refused.value.facts == "The page did not say what Electric came to."
    assert _still_open(bill)


def test_an_envelope_its_refunds_put_below_zero_closes(seed_user, seed_entry_template):
    """$40.00 bought and $55.00 given back closes at -$15.00, which the page shows and says."""
    envelope = db.session.get(Transaction, seed_entry_template["transaction"].id)
    bought(envelope, Decimal("40.00"), _JAN_5)
    bought(envelope, Decimal("-55.00"), _JAN_5)
    db.session.commit()
    statement = panel_typed_for(seed_user)
    drawn = shown_on(statement)
    assert drawn == {envelope.id: Decimal("-15.00")}

    assert _save(statement, [envelope], drawn) == 1

    assert settled_figure(envelope) == Decimal("-15.00")
    assert envelope.closed_on == OBSERVED_ON
