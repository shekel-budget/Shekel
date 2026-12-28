"""An envelope ticked closed on a typed balance's list hands that tick to no payment made later.

step#6236's Decision on it.  The list draws the envelope as "Close this envelope", beside a box
of its own for each purchase, so closing it does not say the balance had its money.  An envelope
emptied after that and given an amount holds a payment nobody has ticked.

**The example.**  The account opened with $1,000.00.  Groceries holds one purchase, $40.00, and is
ticked closed on a balance typed for a day five days ago, the purchase's own box left empty.  The
purchase is deleted, $40.00 is typed as what Groceries cost, and the bank's line dates it two days
after the balance.

*The failing control is the version before the step*, whose bill row kept the tick and gave it to
that payment: with $1,000.00 typed, which had not had the $40.00, a high-yield account read
$1,000.00 from the line's day on, and Checking's page called $40.00 unexplained.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    cash_outstanding_difference,
)
from app.utils.dates import display_today
from tests._events import bought, entered_at, in_balance, payment_of, purchases_of, shown
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    make_its_typed_balance_set_it,
    paycheck_holding,
    settle_instant_on,
)
from tests.test_routes.test_a_row_on_the_card_is_drawn_as_credit import (
    _fresh,
    _popover,
    _the_save,
)

_FORTY = Decimal("40.00")


def _closed_then_retyped(auth_client, seed_user, periods, typed):
    """The example, with *typed* as the balance: the envelope's payment, its line posted."""
    day = display_today() - timedelta(days=5)
    envelope = add_txn(
        db.session, seed_user, paycheck_holding(periods, day), "Groceries", "100.00",
        due_date=day, is_envelope=True,
    )
    db.session.commit()
    purchase = bought(envelope, _FORTY, day - timedelta(days=1))
    balance = append_balance_assertion(
        db.session, seed_user["account"], Decimal(typed), settle_instant_on(day),
    )
    db.session.commit()
    in_balance(balance, envelope)
    db.session.commit()
    row = _fresh(envelope.id)
    assert row.status.is_settled, "fixture: the tick closes it"
    assert [one.side.in_balance_id for one in purchases_of(row)] == [None]

    emptied = auth_client.delete(f"/transactions/{envelope.id}/entries/{purchase.ref}")
    assert emptied.status_code == 200
    save = _the_save(_popover(auth_client, envelope.id))
    save["settled_amount"] = str(_FORTY)
    assert auth_client.patch(f"/transactions/{envelope.id}", data=save).status_code == 200
    shown(payment_of(_fresh(envelope.id)), -_FORTY, day + timedelta(days=2))
    # Typed today by the app's clock, which the calendar sweep moves; the database's it cannot.
    entered_at(payment_of(_fresh(envelope.id)), settle_instant_on(display_today()))
    db.session.commit()
    return payment_of(_fresh(envelope.id))


def test_the_payment_is_ticked_in_no_balance(auth_client, seed_user, seed_periods_today):
    """$40.00 on the line's day, and no balance is said to have had it."""
    payment = _closed_then_retyped(auth_client, seed_user, seed_periods_today, "1000.00")

    assert (payment.amount, payment.side.in_balance_id) == (_FORTY, None)
    assert payment.side.bank_day.day == display_today() - timedelta(days=3)


def test_a_high_yield_account_spends_what_its_balance_had_not_had(
    auth_client, seed_user, seed_periods_today,
):
    """$1,000.00 typed, then $40.00 left: $1,000.00 the day before the line, $960.00 from it."""
    account = make_its_typed_balance_set_it(seed_user["account"])
    _closed_then_retyped(auth_client, seed_user, seed_periods_today, "1000.00")

    context = BalanceContext.build(seed_user["user"].id)
    assert [
        cash_balance_at(account, context, display_today() - timedelta(days=ago))
        for ago in (4, 3, 1)
    ] == [Decimal("1000.00"), Decimal("960.00"), Decimal("960.00")]


@pytest.mark.parametrize("typed, unexplained", [
    ("1000.00", "0.00"),
    # The balance had had the $40.00, and nobody has said so: the records say $1,000.00.
    # step#6238 keeps the day he paid, and step#1236 lets him tick a payment already made.
    ("960.00", "-40.00"),
])
def test_checking_compares_without_it(
    auth_client, seed_user, seed_periods_today, typed, unexplained,
):
    """The $40.00 is the line's, after the typed day, so the records have not spent it by then."""
    _closed_then_retyped(auth_client, seed_user, seed_periods_today, typed)

    read = cash_outstanding_difference(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
    )
    assert (read.books, read.amount) == (Decimal("1000.00"), Decimal(unexplained))
