"""One function answers what day a paid item's is, whichever kind of item it is.

``status_seam.day_on_record`` is what the popover's day box shows and what a save compares the
box with.  A bill's day is its payment's: the day the money moved, however that is known.  An
item that holds no payment moved no money of its own, so its day is the day it was closed.

Every day is counted from the first day of the paycheck, day 0.
"""

from decimal import Decimal

from app.services import status_seam
from tests._events import bought, paid, reopened, shown
from tests._test_helpers import an_entered_day, an_observed_day

# Pylint: ``shekel-private-module-import`` -- the plans the event package's own tests are made on.
# pylint: disable=shekel-private-module-import
from tests.test_events._plans import a_plan, day_of, savings_of


class TestTheDayOnRecord:
    """The payment's day where there is one, else the day it was closed."""

    def test_a_paid_bill_answers_its_payments_day(self, app, db, seed_user):
        """Electric, $120.00, paid on day 3 by the owner's word."""
        del app, db
        electric = a_plan(seed_user, "Electric", "120.00")
        paid(electric, on=day_of(seed_user, 3))

        assert status_seam.day_on_record(electric) == an_entered_day(day_of(seed_user, 3))

    def test_a_bill_the_bank_showed_answers_the_banks_day(self, app, db, seed_user):
        """Paid on day 3 by the owner's word, then matched to a line of day 5."""
        del app, db
        electric = a_plan(seed_user, "Electric", "120.00")
        payment = paid(electric, on=day_of(seed_user, 3))
        shown(payment, Decimal("-120.00"), day_of(seed_user, 5))

        assert status_seam.day_on_record(electric) == an_observed_day(day_of(seed_user, 5))

    def test_a_bill_paid_from_another_account_answers_its_payments_day(
        self, app, db, seed_user,
    ):
        """The day is the money's, on the account it moved through."""
        del app, db
        electric = a_plan(seed_user, "Electric", "120.00")
        paid(electric, on=day_of(seed_user, 4), account=savings_of(seed_user))

        assert status_seam.day_on_record(electric) == an_entered_day(day_of(seed_user, 4))

    def test_an_envelope_answers_the_day_it_was_closed(self, app, db, seed_user):
        """Its one purchase cleared on day 3 and it was closed on day 6: day 6.

        No money moved on day 6, and day 3 is the purchase's own.
        """
        del app, db
        groceries = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        bought(
            groceries, Decimal("40.25"), day_of(seed_user, 2), bank_day=day_of(seed_user, 3),
        )
        paid(groceries, on=day_of(seed_user, 6))

        assert status_seam.day_on_record(groceries).day == day_of(seed_user, 6)

    def test_a_bill_closed_at_nothing_answers_the_day_it_was_closed(self, app, db, seed_user):
        """Water, planned at $45.00 and closed at $0.00 on day 4, holds no payment."""
        del app, db
        water = a_plan(seed_user, "Water", "45.00")
        assert paid(water, on=day_of(seed_user, 4), amount=Decimal("0.00")) is None

        assert status_seam.day_on_record(water).day == day_of(seed_user, 4)

    def test_an_open_item_has_no_day(self, app, db, seed_user):
        """Before it is paid, and again once the payment is undone."""
        del app, db
        electric = a_plan(seed_user, "Electric", "120.00")
        assert status_seam.day_on_record(electric) is None

        paid(electric, on=day_of(seed_user, 3))
        reopened(electric)

        assert status_seam.day_on_record(electric) is None
