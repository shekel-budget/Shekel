"""Money left over waiting beside a bill, when the bill's price or account changes (step#6530).

The line is held back by an edit's pass, as a row changed by hand is, but its owner never
typed over it and the bill has no price to give it.  So the page about rows changed by
hand does not ask one of it, and asks which account it goes on where the edit moves the
bill (**ruling#3230**).

Gas is $80.00 a paycheck: an envelope in ``seed_periods_today``'s fifth, the current one,
and a bill from the next on.  $12.10 is spent, so $67.90 is carried in beside that bill.
"""

import re
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from tests._cards import add_savings
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_one_off_row_doors._helpers import _submit
from tests.test_services.test_carry_forward_service._helpers import (
    _assert_rolled_into,
    _plan_of,
)
from tests.test_services.test_carry_forward_service.test_beside_a_bill import (
    _carry,
    _gas,
    _spend,
)

_ASKS = "Some upcoming instances were hand-edited"


@pytest.fixture(name="gas")
def _gas_with_money_waiting(app, seed_user, seed_periods_today):
    """The item, the envelope the money left, the bill beside it, and the bill after."""
    with app.app_context():
        here, there, after = seed_periods_today[4:7]
        template, rows = _gas(seed_user, [here, there, after], there)
        _spend(rows[0], "12.10")
        _carry(seed_user, here, there)
        _assert_rolled_into(rows[0].rolled_into, "67.90", rows[0], own="0.00")
        yield template, *rows


def _save(client, template, *also, **typed):
    """Post the item's form with *typed* over it and *also* beside it; the answer, not followed.

    From the bill's first paycheck on, so the envelope's own budget stays $80.00 and what
    it carries $67.90.
    """
    typed["effective_from"] = template.leftover_changes[0].effective_date.isoformat()
    door = f"/templates/{template.id}"
    page = client.get(f"{door}/edit").data.decode()
    return client.post(door, data={
        **{name: value for name, value in form_fields(page, door) if name not in typed},
        **typed, **dict(also),
    })


def _asked(page):
    """Return the ids the page asks a price of, and those it asks an account of."""
    return tuple(
        {int(row_id) for row_id in re.findall(rf'name="{prefix}(\d+)"', page)}
        for prefix in ("conflict_decision_", "conflict_account_")
    )


def test_a_new_price_is_saved_with_no_page(auth_client, gas):
    """The bills cost $95.00 and $67.90 still waits; nothing was changed by hand."""
    template, envelope, bill, later = gas

    assert _save(auth_client, template, amount="95.00").status_code == 302

    db.session.expire_all()
    assert [_plan_of(row) for row in (bill, later)] == [Decimal("95.00")] * 2
    _assert_rolled_into(envelope.rolled_into, "67.90", envelope, own="0.00")


def test_a_line_he_deleted_is_not_asked_about_either(auth_client, gas):
    """It is gone with its money, and no price would bring it back."""
    template, envelope, _bill, _later = gas
    line = envelope.rolled_into
    line.is_deleted = True
    db.session.commit()

    assert _save(auth_client, template, amount="95.00").status_code == 302

    db.session.expire_all()
    assert line.is_deleted is True


def test_a_bill_typed_over_is_asked_about_and_the_line_is_not(auth_client, gas):
    """The later bill reads $70.00 by hand: the page lists it alone."""
    template, envelope, _bill, later = gas
    assert _submit(auth_client, later, estimated_amount="70.00").status_code == 200

    page = _save(auth_client, template, amount="95.00").data.decode()

    assert _ASKS in page
    assert _asked(page) == ({later.id}, set())
    assert "carried over" not in page
    assert envelope.rolled_into.id not in _asked(page)[0]


def test_a_move_with_a_new_price_asks_its_account_alone(auth_client, seed_user, gas):
    """The bill goes to Savings at $95.00: the line is listed, its $67.90 said, and moved."""
    template, envelope, bill, _later = gas
    line = envelope.rolled_into
    savings = add_savings(seed_user)
    db.session.commit()
    edit = {"amount": "95.00", "account_id": str(savings.id)}

    page = _save(auth_client, template, **edit).data.decode()

    assert _asked(page) == (set(), {line.id})
    assert re.search(r"\$67\.90</span> carried over", page)
    assert "Keep on Checking" in page and "Move to Savings" in page

    assert _save(
        auth_client, template, ("conflict_apply", "1"),
        (f"conflict_account_{line.id}", "use"), **edit,
    ).status_code == 302

    db.session.expire_all()
    moved = db.session.query(Transaction).filter(
        Transaction.id.in_([line.id, bill.id]),
    )
    assert {row.account.name for row in moved} == {"Savings"}
    assert _plan_of(bill) == Decimal("95.00")
    _assert_rolled_into(line, "67.90", envelope, own="0.00")
