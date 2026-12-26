"""
Shekel Budget App -- a statement's warning names the next payment, saved or estimated

Plan step **credit_card:CC-6**, task#4551 (ruling#4546 and ruling#4556):
the card's page warns of a statement paid below its minimum by its due date and
names the first payment into the card after that date.  Past the last saved
paycheck it read nothing until this task, so a statement falling due in the
last saved paycheck said "Anything paid after Jan 27 is late" while the page's
balance already took the estimated payment that follows.  Now it names that
payment, at the figure the balance takes, reading the estimate as far as the
card payment's first day past the last saved paycheck and the money that
payment counts.  Every request goes through the card's page, as a browser asks
for it.

**The card** is :mod:`tests.test_routes.test_card_statement_warning_words`':
the Visa closes on the 5th and falls due on the 27th, its minimum 2% with a
$25.00 floor; $800 goes on it Jan 3, so the Jan 5 statement is $800.00 with a
``max(25.00, 0.02 x 800.00 = 16.00) = 25.00`` minimum, due Jan 27.  Today is
held at Jan 8.  **The calendar** is the owner's, rebuilt here as two saved
biweekly paychecks from Fri Jan 2 (Jan 2-15 and Jan 16-29), so the last saved
paycheck ends Jan 29 and Jan 30 is the first projected payday, its paycheck
Jan 30-Feb 12; one case saves a third (Jan 30-Feb 12), so Feb 13 is.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from tests._test_helpers import (
    freeze_today,
    make_cadence_rule,
    rebuild_calendar,
    state_template_price,
    leftover_answer_for,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes.test_a_terms_change_moves_the_payments import _row_on
from tests.test_routes.test_card_statement_payment import _page
from tests.test_routes.test_card_statement_warning_words import _words
from tests.test_routes.test_the_card_payment_door import _card, _with_its_payoff
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _cancel,
    _scheduled,
)
from tests.test_services.test_card_payment_price import _spend
from tests.test_services.test_the_recurring_page_counts_a_card_bill_once import (
    _plain_transfer,
)

_TODAY = date(2026, 1, 8)
_FIRST_PAYDAY = date(2026, 1, 2)
_CADENCE_DAYS = 14
_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)

#: The warning's key on the page: the statement's due date.
_DUE_KEY = "2026-01-27"

#: The late sentence with no payment to name.
_NOTHING_AFTER = "Anything paid after Jan 27 is late"


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the page and its pass read at Jan 8."""
    freeze_today(monkeypatch, _TODAY)


def _saved(seed_user, paychecks):
    """Rebuild the owner's schedule as *paychecks* saved biweekly paychecks from Jan 2."""
    return rebuild_calendar(
        seed_user["user"].id, _FIRST_PAYDAY, paychecks, _CADENCE_DAYS,
    )


def _payoff_unpaid(seed_user, periods):
    """The card, $800 on it Jan 3, its payoff each payday, Jan 16's cancelled.

    Returns:
        ``(card, the payoff's definition)``.
    """
    card = _card(seed_user)
    payoff = _with_its_payoff(seed_user, periods, card)
    _cancel(_row_on(payoff, _JAN_16))
    return card, payoff


def _late_sentence(dollars, on):
    """The warning's sentence naming *dollars* paid *on* a day after Jan 27."""
    return (
        f"Your next payment to the card, ${dollars} on {on}, is after Jan 27: "
        "the minimum is missed, so a late fee, and interest."
    )


def _warning(auth_client, card):
    """The Jan 27 warning's words on the card's page."""
    return _words(_page(auth_client, card), _DUE_KEY)


def _monthly_credit_on(seed_user, card, amount, starts_on):
    """A credit of *amount* into *card* each month from *starts_on*, as a refund repeats.

    A transaction, not a transfer, so it lowers what the card owes but is no
    payment toward a minimum (ruling#4258).  No row is generated: past
    the last saved paycheck only the estimate holds it.
    """
    credit = TransactionTemplate(
        user_id=seed_user["user"].id,
        newest_account_id=card.id,
        category_id=next(iter(seed_user["categories"].values())).id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        leftover_answer_id=leftover_answer_for(),
        name="Visa credit",
    )
    db.session.add(credit)
    db.session.flush()
    state_template_price(credit, Decimal(amount))
    make_cadence_rule(credit, MONTHLY, starts_on=starts_on)
    db.session.commit()
    return credit


class TestTheEstimatedPaydayIsNamed:
    """ruling#4546: the payment after the due date can be an estimated one."""

    def test_the_rulings_example(self, app, auth_client, seed_user):
        """The estimated Jan 30 payday pays the $800.00 still owed, and is named.

        Jan 16's payoff is cancelled and Jan 2's is ``0.00``, the card owing
        nothing at the end of Jan 1, so nothing pays the Jan 5 statement by
        Jan 27.  Jan 30 is past the last saved paycheck: its payoff is the card
        at the end of Jan 29, $800.00, less nothing sent in its paycheck,
        ``800.00``.  Before this task the warning read saved payments alone and
        said "Anything paid after Jan 27 is late".
        """
        with app.app_context():
            card, _payoff = _payoff_unpaid(seed_user, _saved(seed_user, 2))

            words = _warning(auth_client, card)

            assert (
                "The statement closing Jan 5 needs at least $25.00 by Jan 27. "
                "Your payments by then come to $0.00. "
                + _late_sentence("800.00", "Jan 30")
            ) in words
            assert _NOTHING_AFTER not in words

    def test_money_sent_the_same_day_is_one_payment_with_it(
        self, app, auth_client, seed_user,
    ):
        """$100 sent each month on the 30th: Jan 30's payoff is $700.00, and $800.00 is named.

        The payoff counts money sent anywhere in its own paycheck, so it is
        ``800.00 - 100.00 = 700.00``; the $100 transfer is a payment the
        estimate holds beside it, dated the same day, so the day pays
        ``700.00 + 100.00 = 800.00`` (ruling#3854's one payment a day).
        Read without the estimate's other transfers, it would name $700.00.
        """
        with app.app_context():
            card, _payoff = _payoff_unpaid(seed_user, _saved(seed_user, 2))
            _plain_transfer(
                seed_user, card, "100.00", MONTHLY, "A hundred to the Visa",
                starts_on=_JAN_30,
            )

            assert _late_sentence("800.00", "Jan 30") in _warning(auth_client, card)


class TestTheMoneyThePaymentCounts:
    """ruling#4556: the estimate is read through the money its first payment counts."""

    def test_a_0_payoff_and_the_transfer_that_empties_it(
        self, app, auth_client, seed_user,
    ):
        """$800 sent monthly from Feb 2: Jan 30's payoff is $0.00, and Feb 2's $800.00 is named.

        The ruling's first example.  Jan 30's payoff counts money sent in its
        own paycheck, Jan 30-Feb 12, so it is ``800.00 - 800.00 = 0.00``, which
        pays nothing (ruling#3854); the $800 goes Feb 2.  Were that
        paycheck saved the page would name Feb 2 as well
        (``test_card_statement_words``' ``test_a_0_row_before_it_is_no_payment``).
        Read only to Jan 30's own day, it would say "Anything paid after".
        """
        with app.app_context():
            card, _payoff = _payoff_unpaid(seed_user, _saved(seed_user, 2))
            _plain_transfer(
                seed_user, card, "800.00", MONTHLY, "Eight hundred to the Visa",
                starts_on=date(2026, 2, 2),
            )

            words = _warning(auth_client, card)

            assert _late_sentence("800.00", "Feb 2") in words
            assert _NOTHING_AFTER not in words

    def test_a_cancelled_payoff_does_not_end_the_look(
        self, app, auth_client, seed_user,
    ):
        """The last saved paycheck ends Feb 12, Jan 30's payoff cancelled too: Feb 13's $800.00.

        The ruling's second example.  The payoff's next day after Jan 27 is
        Jan 30, saved and cancelled; the estimate goes on from the saved
        payments to the first projected payday, Feb 13, whose payoff is the
        card at the end of Feb 12, $800.00, nothing having paid it.  Read only
        as far as Jan 30, it would say "Anything paid after".
        """
        with app.app_context():
            card, payoff = _payoff_unpaid(seed_user, _saved(seed_user, 3))
            _cancel(_row_on(payoff, _JAN_30))

            words = _warning(auth_client, card)

            assert _late_sentence("800.00", "Feb 13") in words
            assert _NOTHING_AFTER not in words

    def test_a_due_date_payment_reads_to_its_own_day_and_a_credit_is_no_payment(
        self, app, auth_client, seed_user,
    ):
        """The minimum on each due date, Jan 27's cancelled, a $50 credit monthly: Feb 27's $25.00.

        The credit comes on the 10th of each month from Feb 10.

        The first estimated payment is Feb 27's, the next due date, and a
        payment on a due date counts money dated by its own day.  It pays the
        Feb 5 statement's minimum: the card at the end of Feb 4 owes $800.00,
        so ``max(25.00, 0.02 x 800.00 = 16.00) = 25.00``, less the payments
        dated after Feb 4 and by Feb 27, none, the credit being no payment
        (ruling#4258); what is left now, ``800.00 - 50.00 = 750.00``, is
        more.  So Feb 27's $25.00 is named, and not the $50.00 credit of Feb
        10, though it comes first.
        """
        with app.app_context():
            periods = _saved(seed_user, 2)
            card = _card(seed_user)
            payment = _scheduled(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT)
            _spend(seed_user, card, periods[0], "800.00", _JAN_3)
            _cancel(_row_on(payment, _JAN_27))
            _monthly_credit_on(seed_user, card, "50.00", date(2026, 2, 10))

            words = _warning(auth_client, card)

            assert _late_sentence("25.00", "Feb 27") in words
            assert "$50.00 on Feb 10" not in words
