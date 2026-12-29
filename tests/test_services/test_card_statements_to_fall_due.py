"""
Shekel Budget App -- a card's statements still to fall due, against the plan

Plan step **credit_card:CC-6**, its task#2681 (**ruling#4116**,
**ruling#4117**, **ruling#4118**; the rule is **R-CC22**): every statement falling
due from the pass's day to the saved horizon, each with its balance and what is
still to pay of it by its due date three ways, the minimum, the statement
balance and everything on the card.  Each of the three is the figure the card
works out for a payment dated the due date, so a scheduled payment on that date
and this answer cannot disagree.  Each figure is computed by hand in the test
that asserts it.

**The calendar** is ``seed_periods``': ten paychecks from Fri Jan 2 2026,
paydays Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24
and May 8, the last ending May 21, the saved horizon.  **The card** closes on
the 5th and falls due on the 27th, its minimum 2% of the balance with a $25.00
floor, so inside the horizon it falls due Jan 27, Feb 27, Mar 27 and Apr 27, and
the Jan 5 statement is valued at the end of Jan 5.  **$800 goes on it Jan 3**,
and its payment is payoff rows each payday unless a test schedules one.  **Each
pass is held at Jan 8**, inside the Jan 2 paycheck, unless a test says
otherwise.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.exceptions import ForeignAccountError
from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    StatementShortfall,
    TrueUpDrop,
    statement_choices,
    statements_to_fall_due,
)
from app.services.card_terms import set_terms
from tests._card_charges import plan_charge
from tests._card_payments import (
    cancel_payment,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_due,
    payment_price,
    settle_payment,
    type_over_payment,
)
from tests._card_terms import a_visa, a_visa_with_no_terms, card_terms
from tests._test_helpers import add_txn, append_balance_assertion
from tests._typed_balances import true_up_card

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_8 = date(2026, 1, 8)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)

#: The card's due dates inside the saved horizon.  May 27 is the next, past
#: May 21.
_DUE_DATES = [
    _JAN_27, date(2026, 2, 27), date(2026, 3, 27), date(2026, 4, 27),
]

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _paid_off_by_payoff_rows(seed_user, seed_periods):
    """A card with payoff rows each payday and $800 bought Jan 3; the card and its payment."""
    card = a_visa(seed_user)
    template = payday_payoff(seed_user, card)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card, template


def _statements(card, as_of=_JAN_8):
    """What a fresh pass held at *as_of* lists of *card*'s statements."""
    return statements_to_fall_due(card, BalanceContext.build(card.user_id, as_of=as_of))


def _choices(card, statement, as_of=_JAN_8):
    """What a fresh pass held at *as_of* offers toward *statement*, as ``(mode, figure)`` pairs.

    The pass lists the statement again and is asked of its own listing, as the
    page and the door ask (``statement_choices`` takes a statement of the pass).
    """
    ctx = BalanceContext.build(card.user_id, as_of=as_of)
    (listed,) = [
        each for each in statements_to_fall_due(card, ctx)
        if each.due_on == statement.due_on
    ]
    return statement_choices(card, ctx, listed).offered


def _paid(statement):
    """What the plan pays *statement* with by its due date: ``(payments, credits)``.

    The payments are the minimum's X; with the credits, a refund or other
    money in, they are the statement balance's (ruling#4258).
    """
    return statement.paid_with.payments, statement.paid_with.credits


def _left(statement):
    """*statement*'s still to pay as ``(minimum, statement balance, card)``."""
    return (
        statement.still_to_pay[_MINIMUM],
        statement.still_to_pay[_STATEMENT],
        statement.still_to_pay[_CARD],
    )


class TestTheStatementsListed:
    """Every statement falling due from the pass's day to the saved horizon."""

    def test_each_due_date_to_the_horizon_in_order(self, seed_user, seed_periods):
        """Jan 27, Feb 27, Mar 27 and Apr 27, each with its own close; not May 27.

        May 27 falls past the saved horizon, May 21, where the plan holds no
        row, so its statement would read unpaid whatever the plan pays it with.
        """
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)

        statements = _statements(card)

        assert [statement.due_on for statement in statements] == _DUE_DATES
        assert [statement.closes for statement in statements] == [
            _JAN_5, date(2026, 2, 5), date(2026, 3, 5), date(2026, 4, 5),
        ]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_statement_due_on_the_horizon_is_listed(self, seed_user):
        """Due on the 21st, the last listed falls due May 21, the horizon itself."""
        card = a_visa(seed_user, due_day=21)

        assert [statement.due_on for statement in _statements(card)][-1] == (
            date(2026, 5, 21)
        )

    def test_a_statement_due_on_the_pass_day_is_listed(self, seed_user, seed_periods):
        """Read on Jan 27 the Jan 5 statement is first; read on Jan 28 it is gone."""
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)

        assert _statements(card, as_of=_JAN_27)[0].due_on == _JAN_27
        assert [
            statement.due_on for statement in _statements(card, as_of=_JAN_28)
        ] == _DUE_DATES[1:]

    def test_a_dormant_card_has_no_statements(self, seed_user, seed_periods):
        """A card with no terms has no statement: none listed, nothing refused.

        Its payoff rows read no terms, so the card has a payment all the same.
        """
        card = a_visa_with_no_terms(seed_user)
        payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        assert not _statements(card)

    def test_an_account_retyped_from_a_card_has_no_statements(
        self, seed_user, seed_periods,
    ):
        """A card re-typed as checking keeps its terms rows, and lists nothing.

        The terms outlive a re-type, so only the account's type says it is no
        longer a card.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        assert len(_statements(card)) == len(_DUE_DATES)
        card.account_type = seed_user["account"].account_type
        db.session.commit()

        assert not _statements(card)

    def test_another_owners_card_is_refused(
        self, seed_user, seed_second_user, seed_periods,
    ):
        """A pass reads its own owner's cards: another's is refused, never listed."""
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        theirs = BalanceContext.build(seed_second_user["user"].id, as_of=_JAN_8)

        with pytest.raises(ForeignAccountError):
            statements_to_fall_due(card, theirs)


class TestATermsChange:
    """Each due date lists the statement a payment dated on it pays."""

    def test_a_due_date_pays_the_statement_falling_due_on_it(
        self, seed_user, seed_periods,
    ):
        """Due the 27th, 22 days, then the 15th, 26 days, from Jan 10: Jan 27 lists Jan 5.

        The Jan 20 statement (Feb 15 less 26) has closed since Jan 5, but it
        falls due Feb 15, so a payment dated Jan 27 pays the Jan 5 one, the last
        to close before Jan 27 being Jan 20.  Then Mar 15, Apr 15 and May 15 less
        26 days are Feb 17, Mar 20 and Apr 19.

        With no payment, $800 bought Jan 3 and $100 Jan 12: the Jan 5
        statement holds ``800.00``, all of it still to pay by Jan 27, though
        the card owes ``900.00`` by then; the Jan 20 statement holds ``800.00
        + 100.00 = 900.00``.
        """
        card = a_visa(seed_user)
        set_terms(card.id, card.user_id, date(2026, 1, 10), card_terms(15, 26))
        db.session.commit()
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plan_charge(seed_user, card, seed_periods[0], "100.00", date(2026, 1, 12))

        statements = _statements(card)

        assert [(s.closes, s.due_on) for s in statements] == [
            (_JAN_5, _JAN_27),
            (_JAN_20, date(2026, 2, 15)),
            (date(2026, 2, 17), date(2026, 3, 15)),
            (date(2026, 3, 20), date(2026, 4, 15)),
            (date(2026, 4, 19), date(2026, 5, 15)),
        ]
        jan_27, feb_15 = statements[:2]
        assert jan_27.balance == Decimal("800.00")
        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("900.00"),
        )
        assert feb_15.balance == Decimal("900.00")
        assert feb_15.still_to_pay[_STATEMENT] == Decimal("900.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_later_statement_already_due_is_the_one_paid(self, seed_user):
        """Due the 19th, 27 days, then the 6th, 1 day, from Mar 1: Mar 19 lists Mar 5.

        Jan 19 and Feb 19 less 27 days are Dec 23 and Jan 23.
        Feb 20 falls due Mar 19, but Mar 5 closed after it and fell due Mar 6,
        holding all of Feb 20's balance, so a payment dated Mar 19 pays the
        Mar 5 statement, which is listed under Mar 6 and Mar 19 both.
        """
        card = a_visa(seed_user, due_day=19, days=27)
        set_terms(card.id, card.user_id, date(2026, 3, 1), card_terms(6, 1))
        db.session.commit()

        statements = _statements(card)

        assert [(s.closes, s.due_on) for s in statements] == [
            (date(2025, 12, 23), date(2026, 1, 19)),
            (date(2026, 1, 23), date(2026, 2, 19)),
            (date(2026, 3, 5), date(2026, 3, 6)),
            (date(2026, 3, 5), date(2026, 3, 19)),
            (date(2026, 4, 5), date(2026, 4, 6)),
            (date(2026, 5, 5), date(2026, 5, 6)),
        ]


    def test_terms_dated_on_the_closing_day_set_that_statements_minimum(
        self, seed_user, seed_periods,
    ):
        """New terms from Jan 5, their floor $40.00: the Jan 5 statement asks $40.00.

        The closing day is the cycle's last, so terms dated on it govern the
        statement closing that day: 2% of $800 is $16.00, under both floors, and
        the terms before asked $25.00.
        """
        card = a_visa(seed_user)
        set_terms(card.id, card.user_id, _JAN_5, {
            **card_terms(27, 22), "min_payment_floor": Decimal("40.00"),
        })
        db.session.commit()
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        jan_27 = _statements(card)[0]

        assert (jan_27.closes, jan_27.balance) == (_JAN_5, Decimal("800.00"))
        assert jan_27.minimum == Decimal("40.00")
        assert jan_27.still_to_pay[_MINIMUM] == Decimal("40.00")


class TestTheWorkedExample:
    """task#2681's three cases, on payoff rows each payday."""

    def test_a_cancelled_payoff_is_below_the_minimum(self, seed_user, seed_periods):
        """Jan 16 cancelled: $25.00, $800.00 and $800.00 still to pay by Jan 27.

        Nothing is dated from Jan 5 to Jan 27 to pay it: the Jan 30 payoff row
        falls after the due date.  Minimum ``max(25.00, 0.02 x 800 = 16.00) =
        25.00``; the statement ``800.00``; the card at the end of Jan 26
        ``800.00``.  The minimum still has money to pay, so it is below it, and
        every amount is a choice.
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))

        jan_27 = _statements(card)[0]

        assert jan_27.balance == Decimal("800.00")
        assert jan_27.minimum == Decimal("25.00")
        assert _paid(jan_27) == (_ZERO, _ZERO)
        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("800.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert _choices(card, jan_27) == (
            (_MINIMUM, Decimal("25.00")),
            (_STATEMENT, Decimal("800.00")),
            (_CARD, Decimal("800.00")),
        )

    def test_a_payoff_typed_down_is_paid_in_part(self, seed_user, seed_periods):
        """Jan 16 typed to $300: the minimum met, $500.00 of the statement left.

        Minimum ``25.00 - 300.00 < 0``, so ``0.00``; the statement ``800.00 -
        300.00 = 500.00``; the card at the end of Jan 26 ``800.00 - 300.00 =
        500.00``.  Interest on the rest, and the minimum is no choice.
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        type_over_payment(payment_due(template, _JAN_16), "300.00")

        jan_27 = _statements(card)[0]

        assert jan_27.minimum == Decimal("25.00")
        assert _paid(jan_27) == (Decimal("300.00"), _ZERO)
        assert _left(jan_27) == (_ZERO, Decimal("500.00"), Decimal("500.00"))
        assert jan_27.shortfall is StatementShortfall.PAID_IN_PART
        assert _choices(card, jan_27) == (
            (_STATEMENT, Decimal("500.00")),
            (_CARD, Decimal("500.00")),
        )

    def test_a_purchase_after_the_close_is_on_the_card_only(
        self, seed_user, seed_periods,
    ):
        """$150 bought Jan 20, Jan 16 cancelled, read Jan 20: $950.00 on the card.

        The $150 is on the Feb 5 statement, so the Jan 5 statement is still
        ``800.00`` with its ``25.00`` minimum; the card at the end of Jan 26
        owes ``800.00 + 150.00 = 950.00``.
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))
        plan_charge(seed_user, card, seed_periods[1], "150.00", _JAN_20)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert (jan_27.closes, jan_27.due_on) == (_JAN_5, _JAN_27)
        assert jan_27.balance == Decimal("800.00")
        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("950.00"),
        )


class TestPaidInFull:
    """A statement the plan pays in full by its due date is short of nothing."""

    def test_the_payoff_rows_pay_every_statement(self, seed_user, seed_periods):
        """Jan 16's payoff row pays the $800; each later statement holds $0.00.

        Jan 16's row is what the card owed at the end of Jan 15, ``800.00``, so
        nothing is left of the Jan 5 statement by Jan 27, and the Feb 5
        statement holds ``800.00 - 800.00 = 0.00``.
        """
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)

        statements = _statements(card)

        assert [statement.balance for statement in statements] == [
            Decimal("800.00"), _ZERO, _ZERO, _ZERO,
        ]
        for statement in statements:
            assert _left(statement) == (_ZERO, _ZERO, _ZERO)
            assert statement.shortfall is None
            assert not _choices(card, statement)

    def test_a_statement_paid_in_full_offers_nothing(self, seed_user, seed_periods):
        """$150 bought Jan 20 after the payoff pays the $800: no choice by Jan 27.

        Everything on the card at the end of Jan 26 is ``800.00 - 800.00 +
        150.00 = 150.00``, but the $150 is the Feb 5 statement's, so the Jan 5
        one is short of nothing and offers nothing to pay.
        """
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        plan_charge(seed_user, card, seed_periods[1], "150.00", _JAN_20)

        jan_27 = _statements(card)[0]

        assert _left(jan_27) == (_ZERO, _ZERO, Decimal("150.00"))
        assert jan_27.shortfall is None
        assert not _choices(card, jan_27)


class TestAScheduledPaymentReadsTheSameFigure:
    """A scheduled payment on the due date and this answer cannot disagree."""

    def test_a_scheduled_minimum_leaves_the_rest(self, seed_user, seed_periods):
        """The Jan 27 minimum row pays $25.00: $775.00 is left, paid in part.

        The row is priced ``25.00``; the payment asked of Jan 27 counts it, so
        the minimum is ``25.00 - 25.00 = 0.00``, the statement ``800.00 - 25.00
        = 775.00``, and everything on the card, ``800.00`` owed at the end of
        Jan 26 less the ``25.00`` dated Jan 27, ``775.00``.
        """
        card = a_visa(seed_user)
        template = due_date_payment(seed_user, card, _MINIMUM)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        jan_27 = _statements(card)[0]

        assert payment_price(template, _JAN_27, as_of=_JAN_8) == Decimal("25.00")
        assert _left(jan_27) == (_ZERO, Decimal("775.00"), Decimal("775.00"))
        assert jan_27.shortfall is StatementShortfall.PAID_IN_PART

    def test_a_scheduled_statement_balance_pays_it(self, seed_user, seed_periods):
        """The Jan 27 statement row pays $800.00, so nothing is left of it."""
        card = a_visa(seed_user)
        template = due_date_payment(seed_user, card, _STATEMENT)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        jan_27 = _statements(card)[0]

        assert payment_price(template, _JAN_27, as_of=_JAN_8) == Decimal("800.00")
        assert _left(jan_27) == (_ZERO, _ZERO, _ZERO)
        assert jan_27.shortfall is None

    @pytest.mark.parametrize(("mode", "figure"), [
        (_MINIMUM, Decimal("25.00")),
        (_STATEMENT, Decimal("800.00")),
        (_CARD, Decimal("800.00")),
    ])
    def test_a_row_scheduled_then_is_priced_at_what_was_left(
        self, seed_user, seed_periods, mode, figure,
    ):
        """Each amount left by Jan 27 is what a row of its mode dated Jan 27 asks.

        With no payment, ``25.00`` of the minimum, ``800.00`` of the statement
        and ``800.00`` on the card are left; a payment of each amount then
        scheduled on each due date is priced at its own.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        left = _statements(card)[0].still_to_pay[mode]

        template = due_date_payment(seed_user, card, mode)

        assert left == figure
        assert payment_price(template, _JAN_27, as_of=_JAN_8) == figure

    @pytest.mark.parametrize("mode", [_MINIMUM, _STATEMENT, _CARD])
    def test_a_true_up_on_the_due_day_is_read_as_a_row_reads_it(
        self, seed_user, seed_periods, mode,
    ):
        """$0.00 owed stated Jan 27 and read that day: nothing is left, as a row says.

        A row dated the pass's own day lands the next day (ruling R-G), so it
        reads a true-up dated that day, and so does the payment asked of Jan
        27.  Without it the card owes ``800.00`` until then, and ``25.00``,
        ``800.00`` and ``800.00`` would be left.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        true_up_card(card, "0.00", _JAN_27)
        jan_27 = _statements(card, as_of=_JAN_27)[0]

        template = due_date_payment(seed_user, card, mode)

        assert jan_27.still_to_pay[mode] == _ZERO
        assert jan_27.shortfall is None
        assert payment_price(template, _JAN_27, as_of=_JAN_27) == _ZERO


class TestTheMoneyCounted:
    """Money into the card counts by the rule's dates, whatever it is."""

    def test_money_dated_after_the_due_date_does_not_count(
        self, seed_user, seed_periods,
    ):
        """$800 sent once dated Jan 28, Jan 16 cancelled: still below the minimum.

        Jan 28 is inside the Jan 16 paycheck, which ends Jan 29, but after the
        due date, so none of it pays the Jan 5 statement: ``25.00``,
        ``800.00`` and ``800.00`` are still to pay.
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))
        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_28)

        jan_27 = _statements(card)[0]

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("800.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM

    def test_a_payoff_row_shrunk_by_money_after_the_due_date(
        self, seed_user, seed_periods,
    ):
        """$800 sent once dated Jan 28, in Jan 16's paycheck: Jan 16 pays $0.00.

        A payoff row counts money dated anywhere in its own paycheck, so the
        Jan 16 row is ``800.00 - 800.00 = 0.00``; but Jan 28 is after the due
        date, so nothing pays the Jan 5 statement by Jan 27: ``25.00``,
        ``800.00`` and ``800.00`` are left, below the minimum.
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_28)

        jan_27 = _statements(card)[0]

        assert payment_price(template, _JAN_16, as_of=_JAN_8) == _ZERO
        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("800.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM

    def test_money_dated_on_the_due_date_counts(self, seed_user, seed_periods):
        """The same $800 dated Jan 27 pays it in full: nothing is left."""
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))
        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_27)

        jan_27 = _statements(card)[0]

        assert _left(jan_27) == (_ZERO, _ZERO, _ZERO)
        assert jan_27.shortfall is None

    def test_money_dated_on_the_closing_day_is_off_its_balance(
        self, seed_user, seed_periods,
    ):
        """$200 sent once dated Jan 5 and not marked, read Jan 8: a $600.00 statement.

        Unmarked, it joins the card's running total the day after the pass's,
        Jan 9 (ruling R-G), but its date puts it on the Jan 5 statement:
        ``800.00 - 200.00 = 600.00``.  Jan 16's payoff row is what the card owed at the end of Jan
        15, ``600.00``, so nothing is left of it by Jan 27.
        """
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)

        jan_27 = _statements(card)[0]

        assert jan_27.balance == Decimal("600.00")
        assert _left(jan_27) == (_ZERO, _ZERO, _ZERO)

    @pytest.mark.parametrize("refund", [False, True], ids=["a-payment", "a-refund"])
    @pytest.mark.parametrize(
        ("dated", "balance", "toward_it"),
        [(_JAN_5, "600.00", "0.00"), (_JAN_6, "800.00", "200.00")],
        ids=["on-the-closing-day", "the-day-after"],
    )
    def test_money_counts_in_the_statement_or_toward_it_never_both(
        self, seed_user, seed_periods, refund, dated, balance, toward_it,
    ):
        """$200 on Jan 5, the close, is in the balance; on Jan 6 it is toward it.

        On the closing day the statement is ``800.00 - 200.00 = 600.00`` and
        nothing has come toward it since.  The day after, it is ``800.00`` with
        the ``200.00`` toward it, a payment among its payments and a refund among
        its credits.  Jan 16's payoff row is cancelled, so nothing else pays it.
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))
        if refund:
            add_txn(
                db.session, seed_user, seed_periods[0], "Visa refund",
                Decimal("200.00"), is_income=True, due_date=dated, account=card,
            )
            db.session.commit()
        else:
            one_off_payment(seed_user, card, seed_periods[0], "200.00", dated)

        jan_27 = _statements(card)[0]

        assert jan_27.balance == Decimal(balance)
        assert _paid(jan_27) == (
            (_ZERO, Decimal(toward_it)) if refund else (Decimal(toward_it), _ZERO)
        )

    def test_a_refund_planned_on_the_card_counts(self, seed_user, seed_periods):
        """A $100 refund planned on the card Jan 10, Jan 16 cancelled: $700.00 left.

        The refund is no transfer, so it carries no row's id, and it lowers
        what is owed like any money into the card: the statement ``800.00 -
        100.00 = 700.00``; the card at the end of Jan 26 ``800.00 - 100.00 =
        700.00``.  It is no payment, so the minimum is still ``25.00`` to pay
        (ruling#4258, which changed this test's minimum from ``0.00``).
        """
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))
        add_txn(
            db.session, seed_user, seed_periods[0], "Visa refund",
            Decimal("100.00"), is_income=True, due_date=date(2026, 1, 10),
            account=card,
        )
        db.session.commit()

        jan_27 = _statements(card)[0]

        assert jan_27.balance == Decimal("800.00")
        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("700.00"), Decimal("700.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM


class TestATrueUpThatLoweredTheCard:
    """Each true-up after a statement's balance and by its due date that lowered it.

    ruling#4159: the figures stay the rule's, so the minimum stands, and the
    statement names how much the true-ups since it lowered the card, added up as
    of the latest (ruling#4178).  Each
    case but the last two cancels Jan 16's payoff row, so nothing pays the Jan
    5 statement by Jan 27 unless the case says so, and reads on Jan 20 unless it
    says otherwise.
    """

    @staticmethod
    def _unpaid(seed_user, seed_periods):
        """The card with $800 bought Jan 3 and Jan 16's payoff row cancelled."""
        card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        cancel_payment(payment_due(template, _JAN_16))
        return card

    def test_the_rulings_example_leaves_the_minimum_and_names_the_drop(
        self, seed_user, seed_periods,
    ):
        """$300 owed stated Jan 20: $25.00 still to pay, $500.00 lowered on Jan 20.

        The true-up's correction is ``-300.00 - (-800.00) = +500.00`` held, so
        what is owed went down ``500.00``.  The minimum is the Jan 5
        statement's, ``max(25.00, 0.02 x 800.00) = 25.00``, with nothing dated
        to pay it; the statement balance ``min(800.00, 300.00) = 300.00``, the
        card owing ``300.00`` now; everything on the card ``300.00``.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_20)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("300.00"), Decimal("300.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert _paid(jan_27) == (_ZERO, _ZERO)
        assert jan_27.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_20, by=Decimal("500.00"),
        )

    def test_two_drops_are_added_up_as_of_the_latest(self, seed_user, seed_periods):
        """$600 owed stated Jan 10, then $300 Jan 20: $500.00 lowered by Jan 20.

        ruling#4178: each correction is against the balance the one before
        stated, ``-600.00 - (-800.00) = +200.00``, then ``-300.00 - (-600.00) =
        +300.00``, and together ``+500.00``, dated the latest.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "600.00", _JAN_10)
        true_up_card(card, "300.00", _JAN_20)

        assert _statements(card, as_of=_JAN_20)[0].lowered_by_true_ups == (
            TrueUpDrop(on=_JAN_20, by=Decimal("500.00"))
        )

    def test_a_typo_a_later_true_up_fixes_names_nothing(
        self, seed_user, seed_periods,
    ):
        """ruling#4178's first example: $300 stated Jan 10 by mistake, $800 Jan 20.

        ``-300.00 - (-800.00) = +500.00``, then ``-800.00 - (-300.00) =
        -500.00``: together ``0.00``, so nothing is named, and the figures
        are the unpaid statement's, ``25.00``, ``800.00`` and ``800.00``.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_10)
        true_up_card(card, "800.00", _JAN_20)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("800.00"),
        )
        assert jan_27.lowered_by_true_ups is None

    def test_a_charge_that_posts_after_a_true_up_names_nothing(
        self, seed_user, seed_periods,
    ):
        """ruling#4178's second: $15 bill Jan 18, $800 stated Jan 20, $815 Jan 23.

        The bill counts from its date (ruling#2926), so the card owes
        ``815.00`` from Jan 18: ``-800.00 - (-815.00) = +15.00``, then
        ``-815.00 - (-800.00) = -15.00``, together ``0.00``.  Read Jan 23.
        """
        card = self._unpaid(seed_user, seed_periods)
        plan_charge(seed_user, card, seed_periods[1], "15.00", _JAN_18)
        true_up_card(card, "800.00", _JAN_20)
        true_up_card(card, "815.00", date(2026, 1, 23))

        jan_27 = _statements(card, as_of=date(2026, 1, 23))[0]

        assert jan_27.still_to_pay[_MINIMUM] == Decimal("25.00")
        assert jan_27.lowered_by_true_ups is None

    def test_a_payment_and_a_charge_unrecorded_name_the_total(
        self, seed_user, seed_periods,
    ):
        """ruling#4178's third: $300 stated Jan 10, then $400 Jan 20: $400.00 by Jan 20.

        The $500 paid on the website and the $100 charge, neither recorded:
        ``-300.00 - (-800.00) = +500.00``, then ``-400.00 - (-300.00) =
        -100.00``, together ``+400.00``.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_10)
        true_up_card(card, "400.00", _JAN_20)

        assert _statements(card, as_of=_JAN_20)[0].lowered_by_true_ups == (
            TrueUpDrop(on=_JAN_20, by=Decimal("400.00"))
        )

    def test_two_true_ups_on_one_day_are_one_drop(self, seed_user, seed_periods):
        """$500 stated at 1 pm Jan 20, then $300 at 3 pm: $500.00 lowered by Jan 20.

        ``-500.00 - (-800.00) = +300.00`` and ``-300.00 - (-500.00) =
        +200.00``, together ``+500.00``; the last that day is the day's balance.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "500.00", _JAN_20)
        append_balance_assertion(
            db.session, card, Decimal("-300.00"),
            datetime(2026, 1, 20, 20, tzinfo=timezone.utc),
        )
        db.session.commit()

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("300.00"), Decimal("300.00"),
        )
        assert jan_27.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_20, by=Decimal("500.00"),
        )

    def test_a_true_up_that_raised_the_card_names_nothing(
        self, seed_user, seed_periods,
    ):
        """$900 owed stated Jan 20, a charge not recorded: nothing lowered.

        The correction is ``-900.00 - (-800.00) = -100.00`` held, so what is
        owed went up; the minimum ``25.00`` is still to pay.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "900.00", _JAN_20)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert jan_27.lowered_by_true_ups is None

    def test_a_true_up_the_day_after_the_close_is_named(self, seed_user, seed_periods):
        """$300 owed stated Jan 6: the balance was taken Jan 5, the close, so named.

        The statement still holds ``800.00``, the end of Jan 5, and its minimum
        ``25.00`` stands; the drop is ``500.00``.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_6)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert jan_27.balance == Decimal("800.00")
        assert jan_27.still_to_pay[_MINIMUM] == Decimal("25.00")
        assert jan_27.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_6, by=Decimal("500.00"),
        )

    def test_a_true_up_inside_the_statement_is_not_named(
        self, seed_user, seed_periods,
    ):
        """$300 owed stated Jan 5, the close: the statement holds $300.00, nothing named.

        Its balance is taken at the end of Jan 5, which the true-up states, so
        the statement is ``300.00``, its minimum ``max(25.00, 0.02 x 300.00 =
        6.00) = 25.00``, still to pay.  The drop is the statement's own.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_5)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert jan_27.balance == Decimal("300.00")
        assert jan_27.minimum == Decimal("25.00")
        assert jan_27.still_to_pay[_MINIMUM] == Decimal("25.00")
        assert jan_27.lowered_by_true_ups is None

    def test_a_true_up_on_the_due_date_is_named(self, seed_user, seed_periods):
        """$300 owed stated Jan 27 and read that day: named, the minimum standing.

        A payment asked of the pass's own day lands the next (ruling R-G), so
        the rule reads that day's true-up: the statement balance is ``min(800.00,
        300.00) = 300.00``, and the minimum ``25.00`` stands.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_27)

        jan_27 = _statements(card, as_of=_JAN_27)[0]

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("300.00"), Decimal("300.00"),
        )
        assert jan_27.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_27, by=Decimal("500.00"),
        )

    def test_a_later_statement_does_not_name_an_earlier_drop(
        self, seed_user, seed_periods,
    ):
        """Jan 20's drop is before the Feb 5 statement's balance: Feb 27 names none."""
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_20)

        statements = _statements(card, as_of=_JAN_20)

        assert statements[1].due_on == date(2026, 2, 27)
        assert statements[1].lowered_by_true_ups is None

    def test_a_payment_recorded_before_the_true_up_lowers_nothing(
        self, seed_user, seed_periods,
    ):
        """$500 sent and marked Jan 18, $300 owed stated Jan 20: nothing lowered.

        The true-up's balance before it already holds the payment, ``-800.00 +
        500.00 = -300.00``, so its correction is ``0.00``.  The minimum is met,
        ``25.00 - 500.00 < 0``, and ``800.00 - 500.00 = 300.00`` of the
        statement is still to pay: paid in part.
        """
        card = self._unpaid(seed_user, seed_periods)
        sent = one_off_payment(seed_user, card, seed_periods[1], "500.00", _JAN_18)
        settle_payment(sent, _JAN_18)
        true_up_card(card, "300.00", _JAN_20)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert _left(jan_27) == (_ZERO, Decimal("300.00"), Decimal("300.00"))
        assert jan_27.shortfall is StatementShortfall.PAID_IN_PART
        assert _paid(jan_27) == (Decimal("500.00"), _ZERO)
        assert jan_27.lowered_by_true_ups is None

    def test_a_payment_planned_by_the_true_up_is_no_part_of_the_drop(
        self, seed_user, seed_periods,
    ):
        """$500 planned Jan 18 and not marked, $300 owed stated Jan 20: $500.00 is named.

        No typed balance holds a payment not marked paid (ruling#6503), so the true-up's
        correction is ``-300.00 - (-800.00) = 500.00``, a drop no record explains.  The
        $500 is still to come, so the plan pays the statement: ``800 - 500 - 500`` and
        ``300 - 500`` are below zero, ``0.00`` left each way.
        """
        card = self._unpaid(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[1], "500.00", _JAN_18)
        true_up_card(card, "300.00", _JAN_20)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert _left(jan_27) == (_ZERO, _ZERO, _ZERO)
        assert jan_27.lowered_by_true_ups == TrueUpDrop(on=_JAN_20, by=Decimal("500.00"))

    def test_a_true_up_after_the_rule_reads_one_is_not_named(
        self, seed_user, seed_periods,
    ):
        """$300 owed stated Jan 27, read Jan 20: not named, as the rule does not read it.

        A payment asked of Jan 27 lands Jan 27, so the last true-up its rule
        reads is dated by Jan 26: the figures stay ``25.00``, ``800.00`` and
        ``800.00``, and the drop is not this statement's to name.
        """
        card = self._unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_27)

        jan_27 = _statements(card, as_of=_JAN_20)[0]

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("800.00"),
        )
        assert jan_27.lowered_by_true_ups is None

    def test_an_unmarked_payoff_row_the_bank_took_is_named_though_paid(
        self, seed_user, seed_periods,
    ):
        """Jan 16's payoff row unmarked, $0 owed stated Jan 20, read Jan 21.

        A priced row stays outside its true-up, so the correction is ``0.00 -
        (-800.00) = +800.00``: named.  The row lands Jan 22, after the true-up,
        so it reads ``min(800.00, 0.00) = 0.00`` (ruling#2948), and the
        statement's ceiling is the ``0.00`` the card owes now: nothing is left
        of it, no shortfall, so the page draws nothing.  Marking the row Paid
        is what clears the drop.
        """
        card, _template = _paid_off_by_payoff_rows(seed_user, seed_periods)
        true_up_card(card, "0.00", _JAN_20)

        jan_27 = _statements(card, as_of=date(2026, 1, 21))[0]

        assert _left(jan_27) == (_ZERO, _ZERO, _ZERO)
        assert jan_27.shortfall is None
        assert jan_27.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_20, by=Decimal("800.00"),
        )

    def test_an_unmarked_minimum_row_the_bank_took_is_named(
        self, seed_user, seed_periods,
    ):
        """A $25 minimum row each payday, Jan 16's unmarked, $775 stated Jan 20, read Jan 21.

        The correction is ``-775.00 - (-800.00) = +25.00``, the row outside it:
        named.  The row asks ``min(25.00, 775.00) = 25.00``, dated Jan 16, so
        the minimum is met; the statement ``min(800.00 - 25.00, 775.00 -
        25.00) = 750.00``, the row landing Jan 22, after the true-up: paid in
        part.
        """
        card = a_visa(seed_user)
        payday_payoff(seed_user, card, _MINIMUM)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        true_up_card(card, "775.00", _JAN_20)

        jan_27 = _statements(card, as_of=date(2026, 1, 21))[0]

        assert _left(jan_27) == (_ZERO, Decimal("750.00"), Decimal("750.00"))
        assert jan_27.shortfall is StatementShortfall.PAID_IN_PART
        assert jan_27.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_20, by=Decimal("25.00"),
        )
