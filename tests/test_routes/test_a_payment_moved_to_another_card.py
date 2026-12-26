"""
Shekel Budget App -- a payment on one card's due dates is sent to another card

Step#5218, its task#7044.  A transfer that repeats on each statement's due date takes its
dates from the card it is sent to.  Sent to another card it takes that card's, from the first
payment not yet due or from the date typed beside the amount, and every payment before it
keeps the day it had (Decisions on the card).  Before, each was counted again from the day the
transfer first started: an Amex due the 10th lost its February, and the two payments still
going to the Visa took the Amex's days.

**The calendar and the cards** are ``test_due_date_repeat_read_pass``'s: ten biweekly
paychecks from Fri 2026-01-02, the last ending May 21, and a Visa due on the 27th.  $200.00
goes to it on each due date from Jan 27.  January's is paid on Jan 28 unless a case says
otherwise, and every save posts what its page renders.
"""

from datetime import date
from decimal import Decimal
from html import unescape
from typing import NamedTuple

import pytest

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.services import transfer_recurrence
from app.services.balance_at import BalanceContext, balance_at
from app.services.generation_schedule import GenerationSchedule
from app.utils.account_validation import DUE_DATE_PAYMENTS_KEEP_THEIR_CARD
from tests._test_helpers import create_account_of_type, restate_account_opening
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._not_in_the_balance import says_it_is_not_in
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_line_re_dated import _pay, _rows
from tests.test_routes.test_a_terms_change_moves_the_payments import _corrected
from tests.test_routes.test_a_transfer_move_asks_about_rows_changed_by_hand import _where
from tests.test_routes.test_an_account_change_has_a_start import (
    _add_paychecks,
    _remove_the_later_paychecks,
)
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _answered,
    _delete,
    _type_over,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _saved
from tests.test_routes.test_card_payment_doors import _store_credit_type
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of, _save
from tests.test_services.test_due_date_repeat_read_pass import _card, _payment

_JAN_3 = date(2026, 1, 3)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_FEB_1 = date(2026, 2, 1)
_FEB_5 = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_15 = date(2026, 2, 15)
_FEB_20 = date(2026, 2, 20)
_FEB_27 = date(2026, 2, 27)
_MAR_1 = date(2026, 3, 1)
_MAR_10 = date(2026, 3, 10)
_MAR_20 = date(2026, 3, 20)
_MAR_27 = date(2026, 3, 27)
_APR_1 = date(2026, 4, 1)
_APR_10 = date(2026, 4, 10)
_APR_27 = date(2026, 4, 27)
_MAY_10 = date(2026, 5, 10)
_FROM_APR_1 = {"effective_from": _APR_1.isoformat()}


@pytest.fixture(name="visa")
def _visa(auth_client, seed_user, seed_periods):  # pylint: disable=unused-argument
    """The card due on the 27th, added on Jan 3.

    Pylint: ``unused-argument`` -- *seed_periods* is asked for only so the paychecks exist.
    """
    with _later(auth_client, _JAN_3):
        card = _card(seed_user)
        db.session.commit()
    return card


@pytest.fixture(name="amex")
def _amex(auth_client, seed_user, visa):  # pylint: disable=unused-argument
    """A second card, due on the 10th.

    Pylint: ``unused-argument`` -- *visa* is asked for only so the paychecks exist first.
    """
    return _another(auth_client, seed_user, "Amex", 10)


def _another(client, seed_user, name, due_day):
    """A card of *seed_user*'s added on Jan 3, due on *due_day*."""
    with _later(client, _JAN_3):
        card = _card(seed_user, name, due_day=due_day)
        db.session.commit()
    return card


def _paying(client, seed_user, card, starts_on=_JAN_27):
    """$200.00 to *card* on each due date from *starts_on*, set up on Jan 3."""
    with _later(client, _JAN_3):
        template = _payment(seed_user, card, starts_on=starts_on)
        transfer_recurrence.generate_for_template(
            template,
            GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id)),
            seed_user["scenario"].id,
        )
        db.session.commit()
    return template


@pytest.fixture(name="payment")
def _the_payment(auth_client, seed_user, visa):
    """The payment into the Visa, January's paid on Jan 28."""
    template = _paying(auth_client, seed_user, visa)
    with _later(auth_client, _JAN_28):
        says_it_is_not_in(auth_client, _row_of(template, _JAN_27))
        _pay(auth_client, _row_of(template, _JAN_27))
    return template


def _sent(template):
    """``(due date, the account it goes to)`` of each live payment, in order of date."""
    names = {account.id: account.name for account in db.session.query(Account)}
    return sorted(
        (row.due_date, names[row.to_account_id]) for row in _rows(template).values()
        if not row.is_deleted
    )


def _answered_dates(template):
    """``(the date it answers, the account it goes to)`` of each live payment, in order."""
    names = {account.id: account.name for account in db.session.query(Account)}
    return sorted(
        (row.occurs_on, names[row.to_account_id]) for row in _rows(template).values()
        if not row.is_deleted
    )


def _moved(client, template, card, **typed):
    """Send *template* to *card* and return what the save leaves (:func:`_sent`).

    The page's list, asked first, names the day of each payment the save leaves unpaid.
    """
    typed = {"to_account_id": str(card.id), **typed}
    listing = listed_by(client, template, **typed)
    assert listing.refusal is None
    _saved(client, template, **typed)
    assert [one.due_after for one in listing.still_due if one.paycheck is not None] == sorted(
        row.due_date for row in _rows(template).values()
        if not row.is_deleted and not row.status.is_settled
    ), "the page listed other dates than the save left"
    return _sent(template)


class TestWithNoDateTyped:
    """The new card's dates begin at the first payment not yet due; every unpaid one moves."""

    @pytest.mark.parametrize(("due_day", "days"), [
        (10, [_FEB_10, _MAR_10, _APR_10, _MAY_10]),
        (15, [_FEB_15, date(2026, 3, 15), date(2026, 4, 15), date(2026, 5, 15)]),
        (28, [date(2026, 2, 28), date(2026, 3, 28), date(2026, 4, 28)]),
        (1, [_FEB_1, _MAR_1, _APR_1, date(2026, 5, 1)]),
    ])
    @pytest.mark.parametrize("starts_on", [_JAN_3, _JAN_27])
    def test_no_due_date_of_the_new_card_is_skipped(
        self, auth_client, seed_user, visa, due_day, days, starts_on,
    ):
        """Moved on Feb 1: the first is the new card's next, whenever the payment started.

        Counted from Jan 27 on an Amex due the 10th, February's payment, the second, was Mar
        10 and Feb 10 was planned nowhere.
        """
        payment = _paying(auth_client, seed_user, visa, starts_on)
        amex = _another(auth_client, seed_user, "Amex", due_day)
        with _later(auth_client, _JAN_28):
            says_it_is_not_in(auth_client, _row_of(payment, _JAN_27))
            _pay(auth_client, _row_of(payment, _JAN_27))
        with _later(auth_client, _FEB_1):
            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"), *((day, "Amex") for day in days),
            ]

    def test_one_already_gone_by_is_not_planned(self, auth_client, payment, amex):
        """Moved on Feb 15: Feb 10 has passed, so the first is Mar 10."""
        with _later(auth_client, _FEB_15):
            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"),
                (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]

    def test_an_overdue_one_moves_and_keeps_its_day(self, auth_client, payment, amex):
        """Moved on Mar 1 with Feb 27's unpaid: it goes to the Amex, and answers Feb 27 still.

        The Amex counts it from Mar 1, the day it came there, as a card does any row put on
        it (**ruling#4836**).
        """
        late = _row_of(payment, _FEB_27)
        with _later(auth_client, _MAR_1):
            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"), (_MAR_1, "Amex"),
                (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]
            _saved(auth_client, payment, name="Pay the Amex")

            assert _row_of(payment, _FEB_27).id == late.id
        assert _sent(payment)[1:3] == [(_MAR_1, "Amex"), (_MAR_10, "Amex")], "saved again"

    def test_one_paid_ahead_is_not_asked_for_again(self, auth_client, payment, amex):
        """Feb 27's paid on Feb 1: the Amex's first is the one after it, Mar 10."""
        with _later(auth_client, _FEB_1):
            _pay(auth_client, _row_of(payment, _FEB_27))

            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"),
                (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]

    def test_one_paid_ahead_is_not_the_new_cards_next(
        self, auth_client, seed_user, payment,
    ):
        """Feb 27's paid to the Visa on Feb 1, and an Amex is due on the 28th: it is owed Feb 28.

        The new card's dates begin at the first payment not yet paid, the day after the one
        before it.  Begun at the one paid, Feb 28 would be that one's and planned nowhere.
        """
        amex = _another(auth_client, seed_user, "Amex", 28)
        with _later(auth_client, _FEB_1):
            _pay(auth_client, _row_of(payment, _FEB_27))

            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"), (date(2026, 2, 28), "Amex"),
                (date(2026, 3, 28), "Amex"), (date(2026, 4, 28), "Amex"),
            ]

    def test_one_the_new_cards_opening_counts_is_not_its_first(
        self, auth_client, seed_user, payment,
    ):
        """Moved on Feb 10 to an Amex due that day and opened that day: the first is Mar 10.

        Its opening is what it owed at the end of Feb 10.  Three payments in all: January's to
        the Visa, then Mar 10 and Apr 10, since a date the opening holds takes no place.
        """
        with _later(auth_client, _FEB_10):
            amex = _card(seed_user, "Amex", due_day=10)
            # The helper opens every account's books before the calendar.
            restate_account_opening(db.session, amex, _FEB_10)
            db.session.commit()

            assert _moved(
                auth_client, payment, amex,
                recurrence_end_mode="after_occurrences", max_occurrences="3",
            ) == [(_JAN_27, "Visa"), (_MAR_10, "Amex"), (_APR_10, "Amex")]

    def test_a_deleted_one_stays_deleted(self, auth_client, payment, amex):
        """Feb 27's deleted on Feb 1: nothing is due until Mar 10."""
        with _later(auth_client, _FEB_1):
            _delete(auth_client, _row_of(payment, _FEB_27))

            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"),
                (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]

    def test_one_that_has_not_started_waits_for_its_start(
        self, auth_client, seed_user, visa, amex,
    ):
        """Set to start Feb 15: moved on Feb 1, it does not pay the Amex on Feb 10."""
        payment = _paying(auth_client, seed_user, visa, _FEB_15)
        with _later(auth_client, _FEB_1):
            assert _moved(auth_client, payment, amex) == [
                (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]

    def test_an_end_is_read_on_the_new_dates(self, auth_client, payment, amex):
        """Ended Mar 15 in the same save: Feb 10 and Mar 10 are due, and Apr 10 is not."""
        with _later(auth_client, _FEB_1):
            assert _moved(
                auth_client, payment, amex,
                recurrence_end_mode="on_date", end_date="2026-03-15",
            ) == [(_JAN_27, "Visa"), (_FEB_10, "Amex"), (_MAR_10, "Amex")]


class TestTheDaysTheOldCardGave:
    """An overdue payment answers the day the old card had, whatever that card's days were."""

    @pytest.mark.parametrize(("starts_on", "due_day", "days"), [
        (_JAN_27, 31, [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]),
        (_FEB_1, 31, [date(2026, 2, 28), date(2026, 3, 31)]),
        (_FEB_1, 30, [date(2026, 2, 28), date(2026, 3, 30)]),
        (_FEB_1, 28, [date(2026, 2, 28), date(2026, 3, 28)]),
    ])
    def test_a_day_a_short_month_has_not(
        self, auth_client, seed_user, amex, starts_on, due_day, days,
    ):
        """Moved on Apr 1 with each unpaid: the 31st is Feb 28 and then Mar 31, not Mar 28."""
        card = _another(auth_client, seed_user, "Discover", due_day)
        payment = _paying(auth_client, seed_user, card, starts_on)
        with _later(auth_client, _APR_1):
            _moved(auth_client, payment, amex)
            _saved(auth_client, payment, name="Pay the Amex")

        assert _answered_dates(payment) == [
            *((day, "Amex") for day in days), (_APR_10, "Amex"), (_MAY_10, "Amex"),
        ]
        assert len(payment.recurrence_rule.stretches) == 2, "one day needs one set of terms"

    def test_a_day_the_old_cards_terms_moved(self, auth_client, seed_user, visa, amex):
        """The Visa's next statement due the 15th since Jan 28: Jan 27's, then Feb 15's.

        Both unpaid on Mar 1, each answers its own day once they go to the Amex.
        """
        payment = _paying(auth_client, seed_user, visa)
        with _later(auth_client, _JAN_28):
            _corrected(
                auth_client, visa, effective_date="2026-01-28",
                statement_closes_on="2026-02-05", payment_due_on="2026-02-15",
            )
            assert _sent(payment)[:3] == [
                (_JAN_27, "Visa"), (_FEB_15, "Visa"), (date(2026, 3, 15), "Visa"),
            ], "the case's premise"
        with _later(auth_client, _MAR_1):
            _moved(auth_client, payment, amex)
            _saved(auth_client, payment, name="Pay the Amex")

        assert _answered_dates(payment) == [
            (_JAN_27, "Amex"), (_FEB_15, "Amex"),
            (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
        ]


class TestFromADateTyped:
    """The payments due before it stay on the old card and its days."""

    def test_each_card_gives_its_own_days(self, auth_client, payment, amex):
        """From Apr 1: the Visa's Feb 27 and Mar 27, then the Amex's Apr 10."""
        with _later(auth_client, _FEB_1):
            assert _moved(auth_client, payment, amex, **_FROM_APR_1) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_27, "Visa"),
                (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]

    def test_each_cards_balance_counts_its_own(self, auth_client, payment, visa, amex):
        """Through May 21 the Visa is paid 3 x $200.00 and the Amex 2 x $200.00.

        Read against each card's own balance on Jan 26, before the first payment, the same with
        the later paychecks saved, removed and added back.
        """
        def paid_down():
            """What each card's balance rises by from Jan 26 to May 21, read on Feb 1."""
            ctx = BalanceContext.build(payment.user_id, as_of=_FEB_1)
            return [
                balance_at(card, ctx, date(2026, 5, 21))
                - balance_at(card, ctx, date(2026, 1, 26))
                for card in (visa, amex)
            ]

        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)
            assert paid_down() == [Decimal("600.00"), Decimal("400.00")]

            _remove_the_later_paychecks(auth_client, _FEB_13)
            assert paid_down() == [Decimal("600.00"), Decimal("400.00")], "none saved"

            _add_paychecks(auth_client, 6)
            assert paid_down() == [Decimal("600.00"), Decimal("400.00")], "saved again"

        assert _sent(payment) == [
            (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_27, "Visa"),
            (_APR_10, "Amex"), (_MAY_10, "Amex"),
        ]

    def test_a_correction_moves_only_the_corrected_cards(
        self, auth_client, payment, visa, amex,
    ):
        """The Visa due the 20th since Feb 5: Feb 20 and Mar 20, and the Amex's stay."""
        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)
        with _later(auth_client, _FEB_5):
            _corrected(auth_client, visa)

            assert _sent(payment) == [
                (_JAN_27, "Visa"), (_FEB_20, "Visa"), (_MAR_20, "Visa"),
                (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]
            _saved(auth_client, payment, name="Pay the cards")
        assert _sent(payment)[1:3] == [(_FEB_20, "Visa"), (_MAR_20, "Visa")], "saved again"

    def test_a_correction_of_the_card_still_to_come(self, auth_client, payment, amex):
        """The Amex due the 20th since Feb 5: Apr 20, May 20, and the Visa's stay."""
        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)
        with _later(auth_client, _FEB_5):
            _corrected(auth_client, amex)

        assert _sent(payment) == [
            (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_27, "Visa"),
            (date(2026, 4, 20), "Amex"), (date(2026, 5, 20), "Amex"),
        ]

    def test_a_third_card_before_it(self, auth_client, seed_user, payment, amex):
        """The Amex from Apr 1, then a Discover due the 20th from Mar 1 instead."""
        discover = _another(auth_client, seed_user, "Discover", 20)
        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)

            assert _moved(
                auth_client, payment, discover, effective_from=_MAR_1.isoformat(),
            ) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_20, "Discover"),
                (date(2026, 4, 20), "Discover"), (date(2026, 5, 20), "Discover"),
            ]

    def test_taken_back(self, auth_client, payment, visa, amex):
        """The Amex from Apr 1, then the Visa again: every one is on the 27th."""
        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)

            assert _moved(auth_client, payment, visa) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_27, "Visa"), (_APR_27, "Visa"),
            ]

    def test_the_card_it_leaves_stays_a_card(
        self, auth_client, seed_user, payment, visa, amex,
    ):
        """February's and March's are for the Visa's statements, whatever April's are for."""
        store_credit = _store_credit_type(seed_user)
        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)
            page = auth_client.post(f"/accounts/{visa.id}", data={
                "account_type_id": str(store_credit.id),
            }, follow_redirects=True).data.decode()

        assert DUE_DATE_PAYMENTS_KEEP_THEIR_CARD.format(
            card="Visa", payment="Pay the Visa",
        ) in unescape(page)
        db.session.expire_all()
        assert visa.account_type_id != store_credit.id

    def test_made_every_month_while_the_move_waits(self, auth_client, payment, amex):
        """On the 15th of each month from Mar 15: the Visa's until Apr 1, then the Amex's."""
        with _later(auth_client, _FEB_1):
            _moved(auth_client, payment, amex, **_FROM_APR_1)
            _saved(
                auth_client, payment, starts_on="2026-03-15",
                **_repeats(RecurrenceUnitEnum.MONTH),
            )

        assert _sent(payment) == [
            (_JAN_27, "Visa"), (_FEB_27, "Visa"), (date(2026, 3, 15), "Visa"),
            (date(2026, 4, 15), "Amex"), (date(2026, 5, 15), "Amex"),
        ]


class _Correction(NamedTuple):
    """A due day corrected while a move waits, and the unpaid payments it leaves.

    Attributes:
        start: The day the payment goes to the Amex from.
        card: The card corrected.
        closed_on: A day a statement of it closes.
        due_on: The day that one is due once corrected.
        left: ``(due date, card)`` of each payment after January's.
    """

    start: date
    card: str
    closed_on: str
    due_on: str
    left: list[tuple[date, str]]


_AMEX_FROM_APRIL = [(_APR_10, "Amex"), (_MAY_10, "Amex")]


class TestADueDayCorrectedAcrossTheMove:
    """A corrected date can pass the day the move starts, either way (a Decision).

    Each day's payment is its own card's: none is due twice, and no due date is left out.
    The Visa is due the 27th and the Amex the 10th, and the correction is made on Feb 5.
    """

    @pytest.mark.parametrize("case", [
        # Mar 27's statement is due Apr 2, when the payment is the Amex's.  It was planned on
        # the Amex's Apr 10, beside the Amex's own.
        pytest.param(_Correction(
            _APR_1, "Visa", "2026-01-05", "2026-02-02",
            [(date(2026, 3, 2), "Visa"), *_AMEX_FROM_APRIL],
        ), id="the-old-cards-last-passes-it"),
        # Mar 27's was the Amex's to pay; the Visa's Mar 10 comes before Mar 14.
        pytest.param(_Correction(
            date(2026, 3, 14), "Visa", "2026-01-05", "2026-01-10",
            [(_FEB_10, "Visa"), (_MAR_10, "Visa"), *_AMEX_FROM_APRIL],
        ), id="the-old-card-has-one-more-before-it"),
        # The Amex's Mar 10 came before Mar 14, and its Mar 20 comes after.
        pytest.param(_Correction(
            date(2026, 3, 14), "Amex", "2026-01-05", "2026-01-20",
            [
                (_FEB_27, "Visa"), (_MAR_20, "Amex"), (date(2026, 4, 20), "Amex"),
                (date(2026, 5, 20), "Amex"),
            ],
        ), id="the-new-card-has-one-more-after-it"),
        # The Amex's Mar 10 was its first after Mar 5; due the 1st, its first is Apr 1.
        pytest.param(_Correction(
            date(2026, 3, 5), "Amex", "2026-01-19", "2026-02-01",
            [(_FEB_27, "Visa"), (_APR_1, "Amex"), (date(2026, 5, 1), "Amex")],
        ), id="the-new-cards-first-falls-before-it"),
    ])
    def test_each_due_date_is_paid_once(
        self, auth_client, payment, visa, amex, case,
    ):
        """The payments left, the same once saved again; and the due day put back restores them."""
        january = [(_JAN_27, "Visa")]
        card, first = {
            "Visa": (visa, {"statement_closes_on": "2026-01-05", "payment_due_on": "2026-01-27"}),
            "Amex": (amex, {"statement_closes_on": "2026-01-19", "payment_due_on": "2026-02-10"}),
        }[case.card]
        with _later(auth_client, _FEB_1):
            before = _moved(auth_client, payment, amex, effective_from=case.start.isoformat())
        with _later(auth_client, _FEB_5):
            _corrected(
                auth_client, card,
                statement_closes_on=case.closed_on, payment_due_on=case.due_on,
            )
            db.session.expire_all()
            assert _sent(payment) == january + case.left

            _saved(auth_client, payment, name="Pay the cards")
            assert _sent(payment) == january + case.left, "saved again"

            _corrected(auth_client, card, **first)
            db.session.expire_all()
            assert _sent(payment) == before, "put back"

    def test_those_paid_ahead_leave_the_next_cards_first(
        self, auth_client, payment, visa, amex,
    ):
        """The Visa's Feb 27 and Mar 27 are paid on Feb 1, then its due day becomes the 2nd.

        Those statements' new dates are Mar 2 and Apr 2, and both are paid.  Apr 2 is a day
        the payment is the Amex's, so the Visa has one date fewer: the next is still Apr 10.
        """
        with _later(auth_client, _FEB_1):
            _pay(auth_client, _row_of(payment, _FEB_27))
            _pay(auth_client, _row_of(payment, _MAR_27))
            _moved(auth_client, payment, amex, **_FROM_APR_1)
        with _later(auth_client, _FEB_5):
            _corrected(auth_client, visa, payment_due_on="2026-02-02")
            db.session.expire_all()

        assert _sent(payment) == [
            (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_27, "Visa"), *_AMEX_FROM_APRIL,
        ]


class TestOneChangedByHand:
    """Feb 27's payment typed as $350.00: the page asks before the card move takes it."""

    @pytest.mark.parametrize(("answer", "february"), [
        ("use", (_FEB_10, "Amex")), ("keep", (_FEB_27, "Visa")),
    ])
    def test_each_answer(self, auth_client, payment, amex, answer, february):
        """Followed, it is the Amex's Feb 10; kept, it stays the Visa's Feb 27."""
        with _later(auth_client, _FEB_1):
            row = _row_of(payment, _FEB_27)
            _type_over(auth_client, row, "350.00")

            _answered(
                auth_client, payment, _where(row, answer),
                to_account_id=str(amex.id),
            )

        assert _sent(payment) == [
            (_JAN_27, "Visa"), february,
            (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
        ]

    def test_kept_it_is_no_part_of_the_other_cards_correction(
        self, auth_client, payment, amex,
    ):
        """Kept on the Visa, then the Amex due the 20th since Feb 5: it stays.

        The Amex's own three move, and the page names the Visa's as the next one due alone, not
        as one that could not follow.
        """
        with _later(auth_client, _FEB_1):
            row = _row_of(payment, _FEB_27)
            _type_over(auth_client, row, "350.00")
            _answered(
                auth_client, payment, _where(row, "keep"), to_account_id=str(amex.id),
            )
        with _later(auth_client, _FEB_5):
            said = _corrected(auth_client, amex)

        assert _sent(payment) == [
            (_JAN_27, "Visa"), (_FEB_27, "Visa"),
            (_MAR_20, "Amex"), (date(2026, 4, 20), "Amex"), (date(2026, 5, 20), "Amex"),
        ]
        assert said == ["Pay the Visa: The next payment is due Feb 27, 2026."]

    def test_one_holding_a_note_stays_on_its_cards_day(self, auth_client, payment, amex):
        """Feb 27's holds a note: a save keeps it on the Visa, so it is due Feb 27 still."""
        with _later(auth_client, _FEB_1):
            assert _save(
                auth_client, _row_of(payment, _FEB_27), notes="Call them first",
            ).status_code == 200

            assert _moved(auth_client, payment, amex) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"),
                (_MAR_10, "Amex"), (_APR_10, "Amex"), (_MAY_10, "Amex"),
            ]


class TestToAnAccountThatIsNoCard:
    """Sent to Savings it repeats another way, and no earlier payment loses its day."""

    @pytest.fixture(name="savings")
    def _savings(self, auth_client, seed_user, payment):  # pylint: disable=unused-argument
        """A savings account, added on Jan 3.

        Pylint: ``unused-argument`` -- *payment* is asked for only so the paychecks exist.
        """
        with _later(auth_client, _JAN_3):
            account = create_account_of_type(seed_user, db.session, "Savings", "Savings")
            db.session.commit()
        return account

    def test_every_unpaid_one(self, auth_client, payment, savings):
        """On Mar 1, monthly on the 15th: Feb 27's goes to Savings and keeps its day."""
        with _later(auth_client, _MAR_1):
            assert _moved(
                auth_client, payment, savings, starts_on="2026-03-15",
                **_repeats(RecurrenceUnitEnum.MONTH),
            ) == [
                (_JAN_27, "Visa"), (_FEB_27, "Savings"), (date(2026, 3, 15), "Savings"),
                (date(2026, 4, 15), "Savings"), (date(2026, 5, 15), "Savings"),
            ]
            _saved(auth_client, payment, name="To Savings")

        assert _sent(payment)[1] == (_FEB_27, "Savings"), "saved again"

    def test_from_a_date_typed_the_others_follow_the_card(
        self, auth_client, payment, visa, savings,
    ):
        """Monthly on the 15th from Apr 1: Feb 27 and Mar 27 are the Visa's still.

        Its day corrected to the 20th on Feb 5, they are due Feb 20 and Mar 20.
        """
        with _later(auth_client, _FEB_1):
            assert _moved(
                auth_client, payment, savings, starts_on="2026-04-15",
                **_repeats(RecurrenceUnitEnum.MONTH), **_FROM_APR_1,
            ) == [
                (_JAN_27, "Visa"), (_FEB_27, "Visa"), (_MAR_27, "Visa"),
                (date(2026, 4, 15), "Savings"), (date(2026, 5, 15), "Savings"),
            ]
        with _later(auth_client, _FEB_5):
            _corrected(auth_client, visa)

        assert _sent(payment)[1:3] == [(_FEB_20, "Visa"), (_MAR_20, "Visa")]
