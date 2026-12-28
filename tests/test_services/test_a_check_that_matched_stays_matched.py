"""What is entered after a balance is typed for Checking, and a bill the bank dates later.

Two of step#1226's Decisions.  A balance typed for Checking checks the records and moves
nothing (ruling#5020), and it is SECU's available balance at the moment it was typed:

* **what he enters later that day counts until the two agree, and no further.**  It may be
  what the balance was missing, or new spending, and nothing stored says which;
* **a bill he had marked Paid is out of it**, whatever later day the bank's line then has.

Checking opened with $1,000.00 and $40.00 of groceries were bought on Jan 8, which SECU has not
posted: ``1,000 - 40 = $960.00`` is what it should show on Jan 10.  The balance is typed that
morning, and what a case enters after it is worked by hand beside the case.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    cash_outstanding_difference,
    records_balance_at,
)
from tests._events import bought, entered_at, in_balance, paid, shown
from tests._test_helpers import (
    append_balance_assertion,
    create_envelope_txn,
    generate_row_of,
    make_expense_template,
    make_income_template,
)

_ZERO = Decimal("0.00")
_JAN_8 = date(2026, 1, 8)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_12 = date(2026, 1, 12)

#: Jan 10 in New York, by the hour the app stores: 7 AM, 9 AM, 11 AM, 3 PM.
_TYPED = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
_AT_9 = datetime(2026, 1, 10, 14, 0, tzinfo=timezone.utc)
_AT_11 = datetime(2026, 1, 10, 16, 0, tzinfo=timezone.utc)
_AT_3 = datetime(2026, 1, 10, 20, 0, tzinfo=timezone.utc)
_EARLIER = datetime(2026, 1, 9, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(name="groceries")
def _groceries(seed_user, seed_periods):
    """A $300.00 envelope, $40.00 of it spent on Jan 8 and entered on Jan 9."""
    envelope = create_envelope_txn(
        seed_user, db.session, seed_periods[0], "Groceries", Decimal("300.00"),
    )
    entered_at(bought(envelope, Decimal("40.00"), _JAN_8), _EARLIER)
    return envelope


def _bill(seed_user, period, amount="200.00"):
    """A bill planned on Checking, unpaid."""
    return generate_row_of(
        make_expense_template(db.session, seed_user, amount=amount, name="Power"), period,
    )


def _typed(seed_user, balance, moment=_TYPED, on=_JAN_10):
    """*balance* typed for Checking on *on*, at *moment*."""
    row = append_balance_assertion(
        db.session, seed_user["account"], Decimal(balance),
        datetime(on.year, on.month, on.day, 12, 0, tzinfo=timezone.utc), recorded_at=moment,
    )
    db.session.commit()
    return row


def _page(seed_user):
    """``(records, unexplained, whether something entered later is left out)``."""
    db.session.commit()
    db.session.expire_all()
    read = cash_outstanding_difference(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
    )
    return read.books, read.amount, read.left_out.spent_since


class TestWhatIsEnteredLaterThatDay:
    """It counts until the records agree with the balance."""

    def test_new_spending_after_a_match_is_left_out(self, seed_user, groceries):
        """$960.00 matched, then $30.00 is spent: still $960.00, and Checking has the $30.00.

        *It read $30.00 more at the bank than the records until this rule.*
        """
        _typed(seed_user, "960.00")
        assert _page(seed_user) == (Decimal("960.00"), _ZERO, False)

        entered_at(bought(groceries, Decimal("30.00"), _JAN_10), _AT_3)

        assert _page(seed_user) == (Decimal("960.00"), _ZERO, True)
        # What the bank should show now has all of it: 1,000 - 40 - 30.
        assert records_balance_at(
            seed_user["account"], BalanceContext.build(seed_user["user"].id), _JAN_10,
        ).balance == Decimal("930.00")

    @pytest.mark.usefixtures("groceries")
    def test_a_bill_paid_after_a_match_is_too(self, seed_user, seed_periods):
        """$960.00 matched, then a $200.00 bill marked Paid: Checking 800, the check $960.00."""
        _typed(seed_user, "960.00")
        entered_at(paid(_bill(seed_user, seed_periods[0]), on=_JAN_10), _AT_3)

        assert _page(seed_user) == (Decimal("960.00"), _ZERO, True)
        assert cash_balance_at(
            seed_user["account"], BalanceContext.build(seed_user["user"].id), _JAN_10,
        ) == Decimal("800.00")

    def test_what_was_missing_settles_it(self, seed_user, groceries):
        """$935.00 is $25.00 less; the missing $25.00 is entered, and then $30.00 is spent."""
        _typed(seed_user, "935.00")
        assert _page(seed_user) == (Decimal("960.00"), Decimal("-25.00"), False)

        entered_at(bought(groceries, Decimal("25.00"), _JAN_10), _AT_9)
        assert _page(seed_user) == (Decimal("935.00"), _ZERO, False)

        entered_at(bought(groceries, Decimal("30.00"), _JAN_10), _AT_3)
        assert _page(seed_user) == (Decimal("935.00"), _ZERO, True)

    def test_his_own_order(self, seed_user, seed_periods, groceries):
        """Type $735.00, mark the pending $200.00 Paid, enter the $25.00: 960 - 200 - 25."""
        _typed(seed_user, "735.00")
        assert _page(seed_user) == (Decimal("960.00"), Decimal("-225.00"), False)

        entered_at(paid(_bill(seed_user, seed_periods[0]), on=_JAN_10), _AT_9)
        assert _page(seed_user) == (Decimal("760.00"), Decimal("-25.00"), False)

        entered_at(bought(groceries, Decimal("25.00"), _JAN_10), _AT_11)
        assert _page(seed_user) == (Decimal("735.00"), _ZERO, False)

    def test_where_they_never_agree_all_of_it_counts(self, seed_user, groceries):
        """$950.00 over $960.00, then $30.00: 930, and the bank has 950 - 930 = $20.00 more."""
        _typed(seed_user, "950.00")
        entered_at(bought(groceries, Decimal("30.00"), _JAN_10), _AT_3)

        assert _page(seed_user) == (Decimal("930.00"), Decimal("20.00"), False)

    def test_the_order_is_the_one_he_entered_them_in(self, seed_user, groceries):
        """Stored first and entered last: the $25.00 settles $935.00, and the $30.00 is new."""
        _typed(seed_user, "935.00")
        entered_at(bought(groceries, Decimal("30.00"), _JAN_10), _AT_3)
        entered_at(bought(groceries, Decimal("25.00"), _JAN_10), _AT_9)

        assert _page(seed_user) == (Decimal("935.00"), _ZERO, True)

    def test_late_in_the_evening_is_still_that_day(self, seed_user, groceries):
        """Typed at 10:30 PM in New York, which is Jan 11 where the app stores it."""
        _typed(seed_user, "960.00", datetime(2026, 1, 11, 3, 30, tzinfo=timezone.utc))
        entered_at(
            bought(groceries, Decimal("30.00"), _JAN_10),
            datetime(2026, 1, 11, 4, 15, tzinfo=timezone.utc),
        )

        assert _page(seed_user) == (Decimal("960.00"), _ZERO, True)


class TestWhatAlwaysCounts:
    """What the bank had by then, whenever it was entered."""

    def test_money_spent_on_an_earlier_day(self, seed_user, groceries):
        """$960.00 matched without a $30.00 purchase of Jan 9: the bank has $30.00 more."""
        _typed(seed_user, "960.00")
        entered_at(bought(groceries, Decimal("30.00"), _JAN_9), _AT_3)

        assert _page(seed_user) == (Decimal("930.00"), Decimal("30.00"), False)

    def test_what_he_ticks_as_in_the_balance(self, seed_user, groceries):
        """He says the $960.00 had the $30.00 out of it, so the records do too: 930."""
        typed = _typed(seed_user, "960.00")
        in_balance(typed, entered_at(bought(groceries, Decimal("30.00"), _JAN_10), _AT_3))

        assert _page(seed_user) == (Decimal("930.00"), Decimal("30.00"), False)

    def test_a_balance_typed_for_a_past_day(self, seed_user, groceries):
        """Typed on Jan 12 for the 10th: what was spent on the 10th was spent before it."""
        on_the_12th = datetime(2026, 1, 12, 15, 0, tzinfo=timezone.utc)
        _typed(seed_user, "960.00", on_the_12th)
        entered_at(
            bought(groceries, Decimal("30.00"), _JAN_10), on_the_12th.replace(hour=18),
        )

        assert _page(seed_user) == (Decimal("930.00"), Decimal("30.00"), False)


class TestABillTheBankDatesLater:
    """Marked Paid on Jan 10, and on the bank's file two days on."""

    @pytest.mark.usefixtures("groceries")
    def test_it_is_out_of_the_balance_still(self, seed_user, seed_periods):
        """960 - 200 = $760.00 typed, and the line dated Jan 12 changes nothing of the 10th.

        *It read $200.00 less at the bank until this rule.*
        """
        bill = entered_at(paid(_bill(seed_user, seed_periods[0]), on=_JAN_10), _EARLIER)
        _typed(seed_user, "760.00")
        assert _page(seed_user) == (Decimal("760.00"), _ZERO, False)

        shown(bill, Decimal("-200.00"), _JAN_12)

        assert _page(seed_user) == (Decimal("760.00"), _ZERO, False)
        records = records_balance_at(
            seed_user["account"], BalanceContext.build(seed_user["user"].id), _JAN_10,
        )
        assert (records.balance, records.not_posted) == (
            Decimal("760.00"), Decimal("-240.00"),
        )

    @pytest.mark.usefixtures("groceries")
    def test_one_paid_after_the_match_is_left_out_still(self, seed_user, seed_periods):
        """$960.00 matched, the bill marked Paid that afternoon, its line on Jan 12: $960.00.
        """
        _typed(seed_user, "960.00")
        bill = entered_at(paid(_bill(seed_user, seed_periods[0]), on=_JAN_10), _AT_3)
        shown(bill, Decimal("-200.00"), _JAN_12)

        assert _page(seed_user) == (Decimal("960.00"), _ZERO, True)

    @pytest.mark.usefixtures("groceries")
    def test_one_first_recorded_after_the_day_is_not(self, seed_user, seed_periods):
        """Recorded on Jan 12, so nothing says it was paid by the 10th: $960.00.
        """
        _typed(seed_user, "960.00")
        entered_at(
            paid(_bill(seed_user, seed_periods[0]), on=_JAN_12),
            datetime(2026, 1, 12, 15, 0, tzinfo=timezone.utc),
        )

        assert _page(seed_user) == (Decimal("960.00"), _ZERO, False)

    @pytest.mark.usefixtures("groceries")
    def test_a_deposit_is_not(self, seed_user, seed_periods):
        """$500.00 marked Received and posted on Jan 12: no bank had it available on the 10th.
        """
        deposit = generate_row_of(
            make_income_template(db.session, seed_user, amount="500.00"), seed_periods[0],
        )
        came_in = entered_at(paid(deposit, on=_JAN_10), _EARLIER)
        shown(came_in, Decimal("500.00"), _JAN_12)
        _typed(seed_user, "960.00")

        assert _page(seed_user) == (Decimal("960.00"), _ZERO, False)


def test_the_page_says_what_it_left_out(auth_client, seed_user, groceries):
    """Matched at $960.00 and $30.00 spent since: the card says so, and calls it a match."""
    _typed(seed_user, "960.00")
    entered_at(bought(groceries, Decimal("30.00"), _JAN_10), _AT_3)
    db.session.commit()

    page = " ".join(auth_client.get(
        f"/accounts/{seed_user['account'].id}/outstanding-difference",
    ).get_data(as_text=True).split())

    assert "Leaves out what you entered later that day, after the two had matched." in page
    assert "Your bank and your records match." in page
    # The $30.00 is not in the figure, so it is not in what that figure leaves out either.
    assert "Leaves out $40.00 you spent that your bank had not posted" in page
