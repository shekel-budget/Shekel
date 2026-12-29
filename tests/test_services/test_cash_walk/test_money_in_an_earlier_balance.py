"""
Shekel Budget App -- money a typed balance held before the bank took it

Plan step **step#6768**, its task#6847.  He sends the card a payment, types the card's balance
off its website, which has dropped already (ruling#6700), and the bank posts the payment a day
later.  The balance that held it still holds it, and the card counts it from that balance's day.

**The one example**, made up: $1,000.00 bought on the card on Jan 3, $200.00 sent from checking,
$800.00 typed for Jan 17, and the card's own line posted Jan 18.  By hand, the card owes
$1,000.00 on Jan 16 and 1,000 - 200 = $800.00 from Jan 17 on.

**The failing control** is the tree before the task, which went by the bank's day whatever the
payment said: from Jan 18 the $200.00 came off the $800.00 again, and the card owed $600.00.

The payment is marked as in its balance straight through the status seam here, the fact under
test.  The pages that mark it are graded where they are.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.services import bank_agreement, cash_ledger, money_writer
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import StatementCoverage
from app.services.money_moved import Side
from app.services.transfer_legs import transfer_sides
from app.utils.kinds_of_day import MovedOn, ObservedOn
from tests._card_charges import post_charge
from tests._card_payments import (
    checking_and_card,
    due_date_payment,
    one_off_payment,
    payment_price,
)
from tests._card_terms import a_visa
from tests._empty import EMPTY_LIST
from tests._events import matched
from tests._ledger_reads import linked_key_of, linked_net_by_date
from tests._statement_rows import seed_import
from tests._test_helpers import (
    an_entered_day,
    an_observed_day,
    make_its_typed_balance_set_it,
)
from tests._typed_balances import say_checking_holds, true_up_card

#: When a side built here was recorded, which no rule graded here reads.
_RECORDED = datetime(2026, 1, 21, 12, 0, tzinfo=timezone.utc)

_FIRST, _SECOND, _THIRD, _LAST = 11, 12, 13, 14
#: Balances typed for Jan 5, twice for Jan 17, and for Jan 20.
_TYPED = StatementCoverage(
    anchor_ids=(_FIRST, _SECOND, _THIRD, _LAST),
    observed_days=tuple(ObservedOn(date(2026, 1, day)) for day in (5, 17, 17, 20)),
)

_JAN = {day: date(2026, 1, day) for day in range(1, 32)}
_ZERO = Decimal("0.00")


@pytest.mark.parametrize(("bank_day", "names", "not_in", "held_by", "counted"), [
    pytest.param(18, _SECOND, None, _SECOND, 17, id="posted after the balance it names"),
    pytest.param(18, _THIRD, None, _THIRD, 17, id="and after the second of that day"),
    pytest.param(21, _LAST, None, _LAST, 20, id="posted after every balance"),
    pytest.param(21, _FIRST, None, _FIRST, 5, id="named three balances back"),
    pytest.param(18, None, None, _LAST, 18, id="naming none, its own day places it"),
    pytest.param(21, None, None, None, 21, id="naming none and after them all"),
    pytest.param(17, _THIRD, None, _THIRD, 17, id="of one day, the one it names"),
    pytest.param(17, _LAST, None, _SECOND, 17, id="a later one it names loses to its day"),
    pytest.param(18, _SECOND, _THIRD, _LAST, 18, id="not in a later one than it names"),
    pytest.param(18, _SECOND, _FIRST, _SECOND, 17, id="not in an earlier one"),
    pytest.param(18, _SECOND, _SECOND, _LAST, 18, id="not in the one it names"),
])
def test_the_balance_that_holds_it_and_the_day_it_counts(
    bank_day, names, not_in, held_by, counted,
):
    """The earlier of the balance it names and its own day's, never one it is not in."""
    side = Side(
        id=1, account_id=1,
        bank_day=MovedOn(_JAN[bank_day], an_entered_day(_JAN[bank_day]).basis),
        balance_id=names, after_balance_id=not_in, sent_on=None,
        recorded_at=_RECORDED,
    )

    assert _TYPED.anchor_holding(side) == held_by
    assert _TYPED.counted_from(side) == _JAN[counted]


@pytest.mark.parametrize(("sent", "not_in", "held_by", "counted"), [
    pytest.param(17, None, _SECOND, 17, id="nothing said, its day places it"),
    pytest.param(16, _SECOND, _SECOND, 17, id="sent the day before the one it is not in"),
    pytest.param(17, _SECOND, _THIRD, 17, id="sent on its day, so the next that day"),
    pytest.param(17, _THIRD, _LAST, 20, id="sent on its day, so the next after it"),
    pytest.param(18, _THIRD, _LAST, 20, id="sent after it"),
    pytest.param(17, _LAST, _LAST, 20, id="before the last, on the day of two it is not in"),
    pytest.param(16, _LAST, _SECOND, 17, id="before three it is not in"),
    pytest.param(4, _LAST, _FIRST, 5, id="before them all"),
    pytest.param(20, _LAST, None, 21, id="on the last one's day"),
])
def test_a_line_against_what_was_known(sent, not_in, held_by, counted):
    """Posted Jan 21: a line overrules "not in it" only for a balance after the day sent."""
    side = Side(
        id=1, account_id=1,
        bank_day=MovedOn(_JAN[21], an_observed_day(_JAN[21]).basis),
        balance_id=None, after_balance_id=not_in, sent_on=_JAN[sent],
        recorded_at=_RECORDED,
    )

    assert _TYPED.anchor_holding(side) == held_by
    assert _TYPED.counted_from(side) == _JAN[counted]


def _names(payment, account, side):
    """Mark *payment* as in *account*'s last typed balance, on *side*, and commit."""
    money_writer.in_balance(
        [transfer_sides(payment)[side].record.id],
        cash_ledger.governing_anchor(account.id).anchor_id,
    )
    db.session.commit()


def _line_of(account, day):
    """*account*'s one bank line posted on *day*."""
    return db.session.query(BankStatementLine).filter_by(
        account_id=account.id, posted_on=day,
    ).one()


def a_card_owing_a_thousand(seed_user, seed_periods):
    """Return a card with $1,000.00 bought on it on Jan 3."""
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "1000.00", _JAN[3])
    return card


def the_payment_in_its_balance(seed_user, seed_periods, card):
    """Return the example's $200.00, matched to the card's line of Jan 18, naming the $800.00."""
    payment = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN[17])
    true_up_card(card, "800.00", _JAN[17])
    seed_import(
        card, stated="-800.00", effective_on=_JAN[21], proved=True,
        lines=[(_JAN[18], "200.00")], period=(_JAN[15], _JAN[21]), file_name="jan.ofx",
    )
    db.session.commit()
    matched(_line_of(card, _JAN[18]), payment)
    _names(payment, card, 1)
    return payment


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The example's card."""
    return a_card_owing_a_thousand(seed_user, seed_periods)


@pytest.fixture(name="payment")
def _the_payment(seed_user, seed_periods, card):
    """The example's payment."""
    return the_payment_in_its_balance(seed_user, seed_periods, card)


def _owes(seed_user, card, *days):
    """What *card* owes at the end of each of *days*, read on Jan 22."""
    return [
        str(-checking_and_card(seed_user, card, _JAN[22], _JAN[day])[1]) for day in days
    ]


def _compared(seed_user, account):
    """*account*'s Books vs bank on Jan 22, and its days by number."""
    report = bank_agreement.bank_agreement(
        account, BalanceContext.build(seed_user["user"].id, as_of=_JAN[22]),
    )
    return report, {each.day.day: each for each in report.days}


@pytest.mark.usefixtures("payment")
class TestThePaymentOnTheCard:
    """The example, on everything that reads the day the card counts the payment."""

    def test_the_card_owes_what_he_typed(self, seed_user, card):
        """1,000 until Jan 16, and 1,000 - 200 = $800.00 on the balance's day and after."""
        assert _owes(seed_user, card, 16, 17, 18, 21) == [
            "1000.00", "800.00", "800.00", "800.00",
        ]

    def test_the_ledger_steps_with_the_balance(self, seed_user, card):
        """The card's own line, summed by day, is what it owes on each of them."""
        steps = linked_net_by_date(
            db.session, linked_key_of(db.session, card.id), seed_user["scenario"].id,
        )

        for day in (16, 17, 18, 21):
            by_then = sum(
                (amount for on, amount in steps.items() if on <= _JAN[day]), _ZERO,
            )
            assert [str(-by_then)] == _owes(seed_user, card, day)

    def test_no_day_disagrees_with_the_bank(self, seed_user, card):
        """The bank's day has the $200.00 on both sides, and neither level is off.

        The bank held -800 - 200 = -$1,000.00 until the line posted.  On Jan 17 the books
        say -$800.00, so they are apart by $200.00, all of it yet to post.
        """
        report, days = _compared(seed_user, card)

        assert report.disagreeing == EMPTY_LIST
        assert (report.standing_gap, report.constant_offset) == (_ZERO, _ZERO)
        assert (report.waiting_days, report.waiting_total) == ([], _ZERO)
        early, posted = days[17], days[18]
        assert (early.recorded, early.bank_lines, early.early) == (
            _ZERO, _ZERO, Decimal("200.00"),
        )
        assert (early.gap, early.waiting_through, early.off_by) == (
            Decimal("200.00"), Decimal("200.00"), _ZERO,
        )
        assert (posted.recorded, posted.bank_lines, posted.caught_up) == (
            Decimal("200.00"), Decimal("200.00"), Decimal("200.00"),
        )
        assert (posted.early, posted.gap, posted.waiting_through) == (_ZERO, _ZERO, _ZERO)

    def test_each_day_moves_by_its_parts(self, seed_user, card):
        """The balance's change is the parts' sum on every day, caught_up taken off."""
        _, days = _compared(seed_user, card)

        for day in range(16, 22):
            now, before = days[day], days[day - 1]
            assert now.app_balance - before.app_balance == (
                now.recorded + now.waiting + now.early - now.caught_up + now.asserted
            )

    def test_the_day_opened_names_the_other(self, seed_user, card):
        """Listed on both days, each saying the other."""
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN[22])
        (early,) = bank_agreement.day_detail(card, ctx, _JAN[17]).rows
        (posted,) = bank_agreement.day_detail(card, ctx, _JAN[18]).rows

        assert (early.amount, early.taken_later_on, early.counted_since) == (
            Decimal("200.00"), _JAN[18], None,
        )
        assert (posted.amount, posted.taken_later_on, posted.counted_since) == (
            Decimal("200.00"), None, _JAN[17],
        )
        assert early.matched and posted.matched


def test_a_statement_that_closed_between_the_two_days(seed_user, seed_periods):
    """$200.00 inside the $800.00 typed Jan 4, the statement closed Jan 5, posted Jan 6.

    The statement closed at 1,000 - 200 = $800.00, which the payment had already lowered, so
    Jan 27 pays $800.00.  Dated Jan 6 it would come off the $800.00 again and ask $600.00.
    """
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "1000.00", _JAN[3])
    payment = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN[4])
    true_up_card(card, "800.00", _JAN[4])
    seed_import(card, lines=[(_JAN[6], "200.00")], file_name="jan.ofx")
    db.session.commit()
    matched(_line_of(card, _JAN[6]), payment)
    _names(payment, card, 1)
    template = due_date_payment(seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE)

    assert payment_price(template, _JAN[27], _JAN[22]) == Decimal("800.00")


@pytest.fixture(name="paid_from_checking")
def _the_payment_out_of_checking(seed_user, seed_periods, card):
    """$2,000.00 typed for checking on Jan 17 after the $200.00 had left it, posted Jan 18.

    It is not in the card's first balance, of Jan 2, which the match asks.
    """
    checking = seed_user["account"]
    payment = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN[17])
    say_checking_holds(seed_user, "2000.00", _JAN[17])
    seed_import(
        checking, lines=[(_JAN[18], "-200.00")], period=(_JAN[15], _JAN[21]),
        file_name="jan.csv",
    )
    db.session.commit()
    matched(_line_of(checking, _JAN[18]), payment, already_in=False)
    _names(payment, checking, 0)
    return payment


@pytest.mark.usefixtures("paid_from_checking")
def test_the_same_on_an_account_that_paid(seed_user, card):
    """Where a typed balance sets it, $2,000.00 on both days, the $200.00 named on each."""
    account = make_its_typed_balance_set_it(seed_user["account"])

    assert [
        str(checking_and_card(seed_user, card, _JAN[22], _JAN[day])[0]) for day in (17, 18, 21)
    ] == ["2000.00", "2000.00", "2000.00"]
    report, days = _compared(seed_user, account)
    assert report.disagreeing == EMPTY_LIST
    assert (days[17].early, days[18].caught_up) == (Decimal("-200.00"), Decimal("-200.00"))


@pytest.mark.usefixtures("paid_from_checking")
def test_checking_counts_it_from_its_banks_day(seed_user, card):
    """Checking opened with $1,000.00 and holds it until the bank takes the $200.00 on Jan 18.

    The $2,000.00 typed is a check and moves nothing (step#1226, ruling#5020), so whether it
    already left out the $200.00 moves no day either: $1,000.00 on Jan 17, and
    1,000 - 200 = $800.00 from Jan 18.  The books and the bank take it on one day.
    """
    assert [
        str(checking_and_card(seed_user, card, _JAN[22], _JAN[day])[0]) for day in (17, 18, 21)
    ] == ["1000.00", "800.00", "800.00"]
    report, days = _compared(seed_user, seed_user["account"])
    assert report.disagreeing == EMPTY_LIST
    assert (days[17].early, days[18].caught_up) == (_ZERO, _ZERO)
    assert days[18].recorded == days[18].bank_lines == Decimal("-200.00")
