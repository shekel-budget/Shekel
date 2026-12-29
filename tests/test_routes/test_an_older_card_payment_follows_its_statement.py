"""
Shekel Budget App -- an older card payment goes with its statement when the terms are corrected

Step#5216, its task#6621.  A payment that repeats on a card's due dates moves to its
statement's new one when the terms are corrected (**ruling#2671**).  One left unpaid from
before the schedule's current dates was dated by its own row (**ruling#5685**), and it stayed
behind with no word: seven days after its statement was due.  Its place says which statement
it is for, under the dates it was planned on (a Decision on step#5218).

The card closes on the 5th and its payments are due the 27th, $200.00 each; January's is paid.
Today is Feb 10, and "Apr 27" typed as the next due date for March's payment leaves Feb 27's
as the older one: two statements before April's and one place.  The terms are corrected on
Feb 11, to a due day of the 20th unless a case says another.  Paydays are every second Friday
from Jan 2, and the last paycheck ends May 21, before May 27's.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._empty import EMPTY_LIST
from tests._events import transferred
from tests._held_clock import signed_in_on
from tests._recurring_items import every_row_of, row_answering
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _to_pay
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _card_with_payment,
    _corrected,
)
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_end_before_the_current_dates import _NEVER, _ends
from tests.test_routes.test_card_repeating_row_moved import _move

_JAN_27 = date(2026, 1, 27)
_FEB_10 = date(2026, 2, 10)
_FEB_11 = date(2026, 2, 11)
_FEB_20 = date(2026, 2, 20)
_FEB_21 = date(2026, 2, 21)
_FEB_27 = date(2026, 2, 27)
_MAR_13 = date(2026, 3, 13)
_APR_20 = date(2026, 4, 20)
_APR_27 = date(2026, 4, 27)
_MAY_20 = date(2026, 5, 20)

_DUE_27 = {"payment_due_on": "2026-01-27"}


@pytest.fixture(name="paid_into")
def _an_older_payment_left(request, auth_client, seed_user):
    """``(card, payment)`` on Feb 10, Feb 27's $200.00 left before the current dates.

    *seed_periods* is asked for so the paychecks exist.
    """
    request.getfixturevalue("seed_periods")
    with signed_in_on(auth_client, _FEB_10):
        card, payment = _card_with_payment(seed_user)
        transferred(row_answering(payment, _JAN_27))
        db.session.commit()
        save_edit(auth_client, payment, starts_on=_APR_27.isoformat(), next_due_taken_by="3")
        assert _days(payment, _FEB_10) == [_FEB_27, _APR_27]
    return card, payment


def _days(payment, today):
    """The days *payment* still has money to pay on, in date order."""
    return [day for day, _figure in _to_pay(payment, today)]


def _live(payment):
    """The dates of *payment*'s rows that are not deleted, paid ones among them."""
    db.session.expire_all()
    return sorted(row.occurs_on for row in every_row_of(payment).values() if not row.is_deleted)


class TestItMovesWithItsStatement:
    """Feb 27's statement is due Feb 20 once the due day is the 20th."""

    def test_it_is_due_on_its_statements_new_day(self, auth_client, paid_into, seed_periods):
        """In Feb 13's paycheck, still $200.00, and it is named as the next one due.

        March's statement asks for nothing: its payment was given April's date.  Before, Feb
        27's stayed on Feb 27 and the notice said "The next payment is due Feb 27, 2026".
        """
        card, payment = paid_into
        older = row_answering(payment, _FEB_27).id

        with signed_in_on(auth_client, _FEB_11):
            said = _corrected(auth_client, card)

            assert said == ["Pay the Visa: The next payment is due Feb 20, 2026."]
            assert _to_pay(payment, _FEB_11)[0] == (_FEB_20, Decimal("200.00"))
            assert _live(payment) == [_JAN_27, _FEB_20, _APR_20, _MAY_20]
        moved = db.session.get(Transfer, older)
        assert (moved.occurs_on, moved.due_date, moved.pay_period_id) == (
            _FEB_20, _FEB_20, seed_periods[3].id,
        )
        assert moved.place_in_line == 2 and moved.is_override is False

    def test_corrected_back_it_is_where_it_was(self, auth_client, paid_into):
        """The 20th, then the 27th again."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            _corrected(auth_client, card)
            _corrected(auth_client, card, **_DUE_27)

            assert _live(payment) == [_JAN_27, _FEB_27, _APR_27]

    def test_a_typed_amount_goes_with_it(self, auth_client, paid_into):
        """$300.00 typed over it is due Feb 20, and the page says so."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            _type_over(auth_client, row_answering(payment, _FEB_27), "300.00")

            assert _corrected(auth_client, card) == [
                "Pay the Visa: Your $300.00 payment is now due Feb 20, 2026. "
                "The next payment is due Feb 20, 2026.",
            ]
            assert _to_pay(payment, _FEB_11)[0] == (_FEB_20, Decimal("300.00"))

    def test_a_payment_that_has_ended(self, auth_client, paid_into):
        """Ended Feb 27, it has the older one alone to pay; with "Never" April's is back."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            save_edit(auth_client, payment, **_ends(_FEB_27))
            assert _live(payment) == [_JAN_27, _FEB_27]

            _corrected(auth_client, card)
            assert _live(payment) == [_JAN_27, _FEB_20]

            save_edit(auth_client, payment, **_NEVER)
            assert _live(payment) == [_JAN_27, _FEB_20, _APR_20, _MAY_20]

    def test_saving_the_payment_afterwards_leaves_it_there(self, auth_client, paid_into):
        """The date is its own row's from then on: a rename moves nothing."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            _corrected(auth_client, card)
            save_edit(auth_client, payment, name="Pay the card")

            assert _live(payment) == [_JAN_27, _FEB_20, _APR_20, _MAY_20]


    def test_it_moves_with_a_second_correction_too(self, auth_client, paid_into):
        """Kept on Feb 27 on Feb 21, its Feb 20 passed; the due day is then the 25th.

        Its place says which statement it is for, whatever day it sits on, so it is due Feb
        25 as a current one would be (**ruling#2671**, a Decision on step#5218).
        """
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_21):
            _corrected(auth_client, card)
            assert _live(payment) == [_JAN_27, _FEB_27, _APR_20, _MAY_20]

            assert _corrected(auth_client, card, payment_due_on="2026-01-25") == [
                "Pay the Visa: The next payment is due Feb 25, 2026.",
            ]
            assert _live(payment) == [_JAN_27, date(2026, 2, 25), date(2026, 4, 25)]


class TestItStays:
    """What stops any other payment moving stops an older one, and the page says why."""

    def test_its_new_day_has_passed(self, auth_client, paid_into):
        """Corrected on Feb 21, the day after its statement was due (ruling#5204)."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_21):
            assert _corrected(auth_client, card) == [
                "Pay the Visa: The payment due Feb 27, 2026 stays because its new date, "
                "Feb 20, 2026, has passed. The next payment is due Feb 27, 2026.",
            ]
            assert _live(payment) == [_JAN_27, _FEB_27, _APR_20, _MAY_20]

    def test_its_owner_put_it_in_another_paycheck(self, auth_client, paid_into, seed_periods):
        """Mar 13's, where it stays and is still $200.00."""
        card, payment = paid_into
        older = row_answering(payment, _FEB_27)

        with signed_in_on(auth_client, _FEB_11):
            _move(auth_client, older, seed_periods[5])

            said = " ".join(_corrected(auth_client, card))

            assert "stays where you put it." in said
            db.session.expire_all()
            assert older.pay_period_id == seed_periods[5].id
            assert older.occurs_on == _FEB_27

    def test_it_was_deleted(self, auth_client, paid_into):
        """It stays deleted, and nothing is owed on Feb 20."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            delete_by_its_popover(auth_client, row_answering(payment, _FEB_27))

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The Feb 27, 2026 payment you deleted stays deleted, so none "
                "is due Feb 20, 2026. The next payment is due Apr 20, 2026.",
            ]
            assert _live(payment) == [_JAN_27, _APR_20, _MAY_20]

    def test_deleted_on_a_date_that_did_not_move_it_is_not_named(self, auth_client, paid_into):
        """New terms from Feb 11: Feb 27's statement closed Feb 5 and is due when it was."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            delete_by_its_popover(auth_client, row_answering(payment, _FEB_27))

            assert _corrected(auth_client, card, effective_date=_FEB_11.isoformat()) == [
                "Pay the Visa: The next payment is due Apr 20, 2026.",
            ]
            assert _live(payment) == [_JAN_27, _APR_20, _MAY_20]

    def test_it_was_paid(self, auth_client, paid_into):
        """Paid early on Feb 11: it is said nothing of and is not owed again."""
        card, payment = paid_into

        with signed_in_on(auth_client, _FEB_11):
            transferred(row_answering(payment, _FEB_27))
            db.session.commit()

            assert _corrected(auth_client, card) == [
                "Pay the Visa: The next payment is due Apr 20, 2026.",
            ]
            assert _live(payment) == [_JAN_27, _FEB_27, _APR_20, _MAY_20]
            assert _days(payment, _FEB_11) == [_APR_20, _MAY_20]

    def test_a_payment_with_nothing_left_to_pay_is_not_named(self, auth_client, paid_into):
        """Ended Feb 27 and that one paid: on Mar 13 the correction says nothing of it."""
        card, payment = paid_into
        with signed_in_on(auth_client, _FEB_11):
            save_edit(auth_client, payment, **_ends(_FEB_27))
            transferred(row_answering(payment, _FEB_27))
            db.session.commit()

        with signed_in_on(auth_client, _MAR_13):
            assert _corrected(auth_client, card) == EMPTY_LIST
            assert _live(payment) == [_JAN_27, _FEB_27]
