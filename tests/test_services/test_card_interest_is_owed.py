"""
Shekel Budget App -- a card's worked-out interest, in what it owes from the day a cycle closes

Step#1247's Decisions, task#6676.  The interest worked out for a close
(``test_card_interest_for_a_cycle.py``'s subject) is a line of the card's books on its
closing day, never stored: the balance, the statement that closes, its minimum and every
payment after it hold it.  A payment rests on the charges before it and a charge on the
payments before it, so the two are priced in one walk by date.

**The card** is that module's: opened owing $0.00, closing on the 5th, due on the 27th,
at 29%.  Every figure is worked by hand, there or beside the test, from its table of
``n`` days' growth and from:

====  ===========
days  growth
====  ===========
3     0.002385456
21    0.016818166
27    0.021675102
====  ===========
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.balance_at import (
    BalanceContext,
    _cash_fold,
    books_lines_on,
    card_books,
    cash_balance_at,
    cash_balance_without_movement,
    cash_outstanding_difference,
    grid_balance_view,
    payments_lowered_on,
    records_balance_at,
    statement_closed_on,
    StatementNotKnown,
)
from app.services.balance_at._card_cycle_doors import card_interest
from app.services.balance_at._card_interest import interest_at
from app.services.card_interest import AprNotStated
from app.services.card_statement import statement_sequence
from tests.test_services.test_card_interest_for_a_cycle import (
    _at_29,
    _bought,
    _opened_owing,
    _paid,
    _spent,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import (
    _card,
    _price,
    _row,
    _works_out,
)
from tests.test_services.test_card_rewards import (
    _bought as _bought_on_the_visa,
    _day,
    _period,
    _visa,
)

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_FEB_4 = date(2026, 2, 4)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_FEB_27 = date(2026, 2, 27)
_MAR_5 = date(2026, 3, 5)
_MAR_27 = date(2026, 3, 27)
_APR_5 = date(2026, 4, 5)
_APR_6 = date(2026, 4, 6)
_APR_27 = date(2026, 4, 27)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE


def _pass(card, as_of=_APR_6):
    """A fresh read pass held at *as_of*."""
    return BalanceContext.build(card.user_id, as_of=as_of)


def _owes(card, day, as_of=_APR_6):
    """What *card* owes at the end of *day*, as a fresh pass held at *as_of* says."""
    return -cash_balance_at(card, _pass(card, as_of), day)


def _cancelled(template, due):
    """Cancel *template*'s row dated *due*, committed."""
    row = _row(template, due)
    transfer_service.update_transfer(
        row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()


class TestTheChargeAndThePaymentsAfterIt:
    """$500 of the $800.00 paid Jan 20, and the statement balance from Feb 27 on, read Feb 6.

    Feb 5 charges 300 x 0.024925941 = 7.477782.  Feb 27 pays that statement's $307.48, so
    Mar 5 charges its 21 days, 307.48 x 0.016818166 = 5.171250, and 7 days of that
    interest alone, x 0.005574918 = 0.028829: 5.200079.  Mar 27 pays it, so Apr 5
    charges nothing.
    """

    @pytest.fixture(name="card")
    def _paid_in_part(self, seed_user, seed_periods):
        """The card, Jan 27's row cancelled."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("500.00", _JAN_20, _JAN_20))
        return card

    @pytest.fixture(name="template")
    def _template(self, seed_user, card):
        """The statement balance paid on each due date from Feb 27."""
        template = _works_out(seed_user, card, _STATEMENT, on_due_dates=True)
        _cancelled(template, _JAN_27)
        return template

    @pytest.mark.usefixtures("template")
    def test_each_close_charges_what_the_payments_before_it_leave(self, card):
        """$7.48, $5.20 and $0.00."""
        ctx = _pass(card, _FEB_6)

        assert [
            card_interest(card, ctx, closes) for closes in (_FEB_5, _MAR_5, _APR_5)
        ] == [Decimal("7.48"), Decimal("5.20"), _ZERO]

    def test_each_payment_asks_what_the_closes_before_it_charged(self, template):
        """$307.48, $5.20 and $0.00, on checking's side as on the card's."""
        assert [
            _price(template, due, _FEB_6) for due in (_FEB_27, _MAR_27, _APR_27)
        ] == [Decimal("307.48"), Decimal("5.20"), _ZERO]

    @pytest.mark.usefixtures("template")
    def test_the_card_owes_it_from_the_closing_day(self, card):
        """$300.00 on Feb 4 and $307.48 on Feb 5; paid, $5.20 on Mar 5 and nothing Mar 27."""
        assert [
            _owes(card, day, _FEB_6)
            for day in (_FEB_4, _FEB_5, _FEB_27, _MAR_5, _MAR_27)
        ] == [
            Decimal("300.00"), Decimal("307.48"), _ZERO, Decimal("5.20"), _ZERO,
        ]

    @pytest.mark.usefixtures("template")
    def test_the_statement_that_closes_holds_it(self, card):
        """Feb 5's statement is $307.48, its minimum on that and none of it left once paid."""
        statement = statement_closed_on(card, _pass(card, _FEB_6), _FEB_5)

        assert (statement.balance, statement.minimum) == (
            Decimal("307.48"), Decimal("25.00"),
        )
        assert statement.paid_with.payments == Decimal("307.48")
        assert statement.still_to_pay[_STATEMENT] == _ZERO

    def test_a_payment_left_out_charges_what_it_would_have(self, seed_user, seed_periods):
        """The $500 undone, all $800.00 was missed: Feb 5 owes 800 + 19.94 = $819.94."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("500.00", _JAN_20, _JAN_20))
        ctx = _pass(card, _FEB_6)
        (paid,) = books_lines_on(card, ctx, _JAN_20)

        assert cash_balance_without_movement(
            card, ctx, _FEB_5, movement_id=paid.movement_id,
        ) == Decimal("-819.94")


class TestABalanceTypedAfterTheClose:
    """Jan 27's row unmarked, a balance typed Feb 10, read Feb 20 (step#1247's Decision).

    Whether January's statement was paid rests on that balance, which holds whatever Feb 5
    charged, so it is measured without that charge when January is asked about, and with it
    when February is.
    """

    @pytest.mark.parametrize(("bought", "typed", "charged", "asked"), [
        # Nothing went: 800 x 0.024925941 = 19.940753.  Of February's 819.94, 800 is
        # January's row and the balance leaves out the 19.94.
        (None, "800.00", "19.94", ("800.00", "0.00")),
        # The same, the charge in the balance.
        (None, "819.94", "19.94", ("800.00", "19.94")),
        # 400 went: 400 x 0.024925941 = 9.970376.
        (None, "400.00", "9.97", ("400.00", "0.00")),
        # All 800 went.
        (None, "0.00", "0.00", ("0.00", "0.00")),
        # 5,000 more bought Jan 10 and 799 gone, $1.00 short: 4 days of 1.00, 0.003182,
        # then 27 of 5,001.00, 5001.003182 x 0.021675102 = 108.397254.
        ("5000.00", "5001.00", "108.40", ("1.00", "5000.00")),
    ], ids=["none-of-it", "with-the-charge", "half", "all", "a-dollar-short"])
    def test_it_says_what_went_and_what_is_owed(
        self, seed_user, seed_periods, bought, typed, charged, asked,
    ):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        """The charge, what is owed from Feb 10 on, and the Jan 27 and Feb 27 rows.

        Pylint: ``too-many-arguments`` (7/5), ``too-many-positional-arguments`` (7/5)
        -- the two seeds beside one row of the Decision's table.
        """
        card = _bought(seed_user, seed_periods)
        if bought is not None:
            _spent(seed_user, card, seed_periods[0], bought, _JAN_10)
        template = _works_out(seed_user, card, _STATEMENT, on_due_dates=True)
        _true_up(card, typed, _FEB_10)

        assert card_interest(card, _pass(card, _FEB_20), _FEB_5) == Decimal(charged)
        assert [_owes(card, day, _FEB_20) for day in (_FEB_10, _FEB_20)] == [
            Decimal(typed), Decimal(typed),
        ]
        assert (
            _price(template, _JAN_27, _FEB_20), _price(template, _FEB_27, _FEB_20),
        ) == tuple(Decimal(each) for each in asked)

    @pytest.mark.parametrize(("typed_on", "owed_before"), [
        (_FEB_5, Decimal("800.00")), (_FEB_6, Decimal("819.94")),
    ], ids=["the-closing-day", "the-day-after"])
    def test_it_is_taken_to_hold_the_charge(
        self, seed_user, seed_periods, typed_on, owed_before,
    ):
        """$819.94 typed: owed that day and after, one typed on the closing day too.

        Feb 4 owes $800.00 and Feb 5 $819.94 either way.
        """
        card = _bought(seed_user, seed_periods)
        _true_up(card, "819.94", typed_on)
        eve = date.fromordinal(typed_on.toordinal() - 1)

        assert _owes(card, eve) == owed_before
        assert [_owes(card, day) for day in (typed_on, _FEB_10)] == [
            Decimal("819.94"), Decimal("819.94"),
        ]


    def test_one_short_of_the_charge_takes_it_off_from_its_own_day(
        self, seed_user, seed_periods,
    ):
        """$800.00 typed Feb 10 and no payment planned: Mar 5 charges $18.05.

        4 days of $819.94: x 0.003181872 = 2.608944; then 24 of $800.00: 802.608944 x
        0.019243741 = 15.445199.  Together 18.054143.  With Jan 27's row unmarked, the
        $19.94 is taken as sent then, and the $800.00 accrues from the first day
        (``test_card_payment_known_by_the_due_date.py``).
        """
        card = _bought(seed_user, seed_periods)
        _true_up(card, "800.00", _FEB_10)

        assert card_interest(card, _pass(card, _FEB_20), _MAR_5) == Decimal("18.05")


class TestWhatIsNotWorkedOut:
    """It adds nothing, and is never taken for a charge of $0.00."""

    def test_no_apr_stated(self, seed_user, seed_periods):
        """$800.00 missed and no rate: $800.00 still, on every close."""
        card = _card(seed_user)
        _spent(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        assert card_interest(card, _pass(card), _FEB_5) == AprNotStated(on=date(2026, 1, 6))
        assert [_owes(card, day) for day in (_FEB_5, _MAR_5, _APR_5)] == [
            Decimal("800.00"),
        ] * 3

    @pytest.mark.usefixtures("seed_periods")
    def test_a_statement_from_before_the_books(self, seed_user):
        """Opened Jan 5 owing $800.00: Feb 5's is not known, Mar 5's $17.99 is owed from Mar 5."""
        card = _opened_owing(seed_user, "800.00", _JAN_5)

        assert card_interest(card, _pass(card), _FEB_5) == StatementNotKnown(
            closes=date(2025, 12, 5),
        )
        assert [_owes(card, day) for day in (_FEB_5, _FEB_27, _MAR_5)] == [
            Decimal("800.00"), Decimal("800.00"), Decimal("817.99"),
        ]

    @pytest.mark.usefixtures("seed_periods")
    def test_the_close_the_books_open_on_is_in_the_opening(self, seed_user):
        """Opened Jan 5, a closing day: the $800.00 holds what it charged, so it is not asked."""
        card = _opened_owing(seed_user, "800.00", _JAN_5)

        assert _owes(card, _JAN_5) == Decimal("800.00")
        with pytest.raises(ValueError, match="after its books opened"):
            card_interest(card, _pass(card), _JAN_5)


class TestTheBooks:
    """One line of the card's books on its day, and every reader of them holds it."""

    @pytest.fixture(name="card")
    def _missed(self, seed_user, seed_periods):
        """$800.00 bought Jan 3 and nothing paid: $19.94 on Feb 5, $18.44 on Mar 5."""
        return _bought(seed_user, seed_periods)

    def test_its_day_lists_it_by_name(self, card):
        """Feb 5: one line, $19.94 out of the card, no movement behind it and nothing waiting."""
        (line,) = books_lines_on(card, _pass(card), _FEB_5)

        assert (line.amount, line.movement_id, line.waiting, line.name) == (
            Decimal("-19.94"), None, False, "Interest the app works out",
        )

    def test_the_figure_a_balance_is_checked_against_holds_it(self, card):
        """To type for Feb 10 the records say $819.94; for Feb 4, $800.00."""
        ctx = _pass(card)

        assert records_balance_at(card, ctx, _FEB_10).balance == Decimal("-819.94")
        assert records_balance_at(card, ctx, _FEB_4).balance == Decimal("-800.00")

    def test_the_books_agree_with_the_bank_that_charged_it(self, card):
        """$819.94 typed Feb 10: the books come to it, and the balance corrects nothing."""
        _true_up(card, "819.94", _FEB_10)
        ctx = _pass(card)

        difference = cash_outstanding_difference(card, ctx)

        assert (difference.asserted, difference.books) == (
            Decimal("-819.94"), Decimal("-819.94"),
        )
        assert card_books(card, ctx).corrections[-1].delta == _ZERO

    def test_a_statement_says_nothing_was_lowered(self, card):
        """The same balance: neither January's statement nor February's names a drop."""
        _true_up(card, "819.94", _FEB_10)
        ctx = _pass(card)

        assert [
            statement_closed_on(card, ctx, closes).lowered_by_true_ups
            for closes in (_JAN_5, _FEB_5)
        ] == [None, None]

    def test_the_grid_draws_no_row_and_no_timing_for_it(self, card, seed_periods):
        """The paycheck holding Feb 5 owes $19.94 more, and none of it is a row or a gap."""
        before, column = (
            grid_balance_view(card, _pass(card)).columns[
                _period(seed_periods, day).id
            ]
            for day in (_JAN_20, _FEB_5)
        )

        assert before.balance - column.balance == Decimal("19.94")
        assert (column.expense, column.period_timing, column.book_vs_bank) == (
            _ZERO, _ZERO, _ZERO,
        )

    def test_the_walk_and_the_balance_read_one_figure(
        self, card, seed_user, seed_periods,
    ):
        """What each statement held is what the card owed that day, balances typed between.

        The walk lays each charge on the books it prices from; the balance steps on the
        books holding them all.  $100 bought Feb 10, $900.00 typed Feb 20 and $950.00
        on Mar 5, a closing day.
        """
        _spent(seed_user, card, seed_periods[2], "100.00", _FEB_10)
        _true_up(card, "900.00", _FEB_20)
        _true_up(card, "950.00", _MAR_5)
        ctx = _pass(card)

        held = [
            statement_closed_on(card, ctx, closes).balance
            for closes in (_JAN_5, _FEB_5, _MAR_5, _APR_5)
        ]

        assert held == [
            _owes(card, closes) for closes in (_JAN_5, _FEB_5, _MAR_5, _APR_5)
        ]
        assert held[:3] == [Decimal("800.00"), Decimal("819.94"), Decimal("950.00")]


class TestOnePassIsEnough:
    """Worked again over the books holding every charge, each price and charge is the same.

    The walk reads each day before any later close is priced, so what it read must be
    what every later reader reads (:mod:`app.services.balance_at._card_walk`).
    """

    @pytest.mark.parametrize("as_of", [
        date(2026, 1, 15), _FEB_5, _FEB_20, _MAR_5, date(2026, 3, 31), date(2026, 5, 10),
    ])
    @pytest.mark.parametrize(
        "mode", [_MINIMUM, _STATEMENT, CardPaymentModeEnum.CARD_BALANCE],
    )
    def test_no_price_and_no_charge_moves(self, seed_user, seed_periods, mode, as_of):
        """No row marked, balances typed Feb 10 and on the Mar 5 close, purchases between.

        Read before Feb 10, nothing typed says Jan 27's row had not gone, so it is
        cancelled there: January's statement is missed in every case, and charged.
        """
        card = _bought(seed_user, seed_periods)
        _spent(seed_user, card, seed_periods[2], "450.00", _FEB_4)
        _spent(seed_user, card, seed_periods[4], "120.00", date(2026, 3, 3))
        _spent(seed_user, card, seed_periods[5], "75.00", date(2026, 3, 20))
        template = _works_out(seed_user, card, mode, on_due_dates=True)
        if as_of < _FEB_10:
            _cancelled(template, _JAN_27)
        for typed, on in (("1200.00", _FEB_10), ("1310.00", _MAR_5)):
            if on <= as_of:
                _true_up(card, typed, on)
        ctx = _pass(card, as_of)
        payments = _cash_fold.assembled_fold(card, ctx).card_payments
        pricing = payments.pricing
        rows = [row.credit for row in payments.priced_rows]

        again = {
            cycle.closes: interest_at(cycle, pricing, rows, as_of)
            for cycle in statement_sequence(
                payments.terms.versions,
                pricing.owed.walk.opening.opened_on + timedelta(days=1),
                pricing.calendar.horizon(),
            )
        }

        assert payments.charges and rows
        assert tuple(pricing.in_date_order(pricing.payments, [])) == payments.priced_rows
        assert again == {closes: card_interest(card, ctx, closes) for closes in again}


class TestAPaymentTheCardRedeemsOff:
    """Its marker says what the redemption took off it, and no interest (step#1247's Decision).

    $1,250.00 bought Feb 3, $25.00 redeemed by itself Feb 4 and $100.00 more bought Mar 3,
    so Feb 5's statement is $1,225.00.  Read Mar 10, Jan 27's and Feb 27's rows cancelled.
    """

    @staticmethod
    def _read(seed_user, seed_periods, *, paid):
        """The card, its payment's template and the pass, with *paid* in on Feb 20."""
        card = _at_29(_visa(seed_user))
        template = _works_out(seed_user, card, _STATEMENT, on_due_dates=True)
        for due in (_JAN_27, _FEB_27):
            _cancelled(template, due)
        for amount, on in (("1250.00", _day(2, 3)), ("100.00", _day(3, 3))):
            _bought_on_the_visa(seed_user, seed_periods, card, (amount, on, on))
        if paid is not None:
            _paid(
                seed_user, card, _period(seed_periods, _FEB_20),
                (paid, _FEB_20, _FEB_20),
            )
        return card, template, _pass(card, date(2026, 3, 10))

    def test_a_statement_paid_to_the_cent_brings_no_interest_into_it(
        self, seed_user, seed_periods,
    ):
        """$1,225.00 paid: Mar 27 asks the $100.00, $25.00 less than with no redemption.

        Worked out again without it, Feb 5's statement would be $25.00 short, so Mar 5
        would charge 25 x 0.022486844 = 0.562171 and 3 days of the new $100.00, x
        0.002385456 = 0.238546: $0.80, and the marker would say $25.80 less.
        """
        card, template, ctx = self._read(seed_user, seed_periods, paid="1225.00")

        assert card_interest(card, ctx, _MAR_5) == _ZERO
        assert _price(template, _MAR_27, ctx.as_of) == Decimal("100.00")
        assert [
            (each.dated_on, each.less) for each in payments_lowered_on(card, ctx).values()
        ] == [(_MAR_27, Decimal("25.00"))]

    def test_a_charge_in_what_it_asks_is_in_both(self, seed_user, seed_periods):
        """Nothing paid: Mar 27 asks 1,225 + 100 + 27.78 = $1,352.78, still $25.00 less.

        Mar 5 charges the $1,225.00 for 28 days, x 0.022486844 = 27.546384, and the new
        $100.00 for 3, 0.238546: 27.784930.  Left out of the second pricing, the payment
        would read as raised and carry no marker.
        """
        card, template, ctx = self._read(seed_user, seed_periods, paid=None)

        assert card_interest(card, ctx, _MAR_5) == Decimal("27.78")
        assert _price(template, _MAR_27, ctx.as_of) == Decimal("1352.78")
        assert [
            (each.dated_on, each.less) for each in payments_lowered_on(card, ctx).values()
        ] == [(_MAR_27, Decimal("25.00"))]
