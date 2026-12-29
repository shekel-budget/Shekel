"""
Shekel Budget App -- a card payment nobody was asked about, by the day it was sent

Plan step **step#6768**, its task#6848.  The card's website drops as soon as he pays
(ruling#6700) and its file posts the payment a day or more later, stating both days.  So the
first balance typed for the card on or after the day it was SENT already had it.

**The one example**, made up: $1,000.00 bought on the card on Jan 3, $200.00 sent from checking
and $800.00 typed for Jan 17, and the card's own line posted Jan 18.  By hand:

* sent by Jan 17: the $800.00 had it, and the card owes $800.00 from Jan 17 on;
* sent on Jan 18: it did not, and the card owes 800 - 200 = $600.00 from Jan 18 on.

**The failing control** is the tree before the task, which read $600.00 for every one of them.
Each payment here is one the app asks nothing about: marked Paid before the balance was typed,
or dated where the balance could not hold it by its plan.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum, StatementSourceEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import transfer_service
from app.services.money_moved import moved_on, payment_of, share_of
from app.services.statement_match import accept_match, release_match
from app.services.transfer_legs import leg_of
from tests._card_charges import post_charge
from tests._card_payments import (
    checking_and_card,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_price,
    settle_payment,
)
from tests._card_terms import a_visa
from tests._cards import add_savings
from tests._events import match_on, matched, unmatched
from tests._made_transfers import make_transfer
from tests._match_submission import a_submission
from tests._review_pass import a_scope, accepted_acts
from tests._statement_rows import a_bank_line, a_sighting, an_import
from tests._test_helpers import (
    an_entered_day,
    append_balance_assertion,
    capture_sql_statements,
    make_its_typed_balance_set_it,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_repeating_row_moved import _row_of

_JAN = {day: date(2026, 1, day) for day in range(1, 32)}


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """A card with $1,000.00 bought on it on Jan 3."""
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "1000.00", _JAN[3])
    return card


@pytest.fixture(name="paid")
def _the_paid_payment(seed_user, seed_periods, card):
    """The $200.00, marked Paid on Jan 17."""
    payment = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN[17])
    settle_payment(payment, _JAN[17])
    return payment


def _line(seed_user, card, *, sent, posted=18, amount="200.00"):
    """The card's own line for money *sent* on one day of January and *posted* on another."""
    line = a_bank_line(
        seed_user, an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount=amount, posted_on=_JAN[posted], transaction_on=_JAN[sent],
        description="CAPITAL ONE MOBILE PYMT", merchant="CAPITAL ONE MOBILE PYMT",
    )
    db.session.commit()
    return line


def _matched(line, payment):
    """Match *line* to *payment*, and commit."""
    matched(line, payment)
    db.session.commit()
    db.session.expire_all()


def _owes(seed_user, card, *days):
    """What *card* owes at the end of each of *days*, read on Jan 22."""
    return [
        str(-checking_and_card(seed_user, card, _JAN[22], _JAN[day])[1]) for day in days
    ]


class TestAPaymentAlreadyPaid:
    """Marked Paid before the $800.00 was typed, so nobody was asked."""

    @pytest.mark.parametrize(("sent", "owes"), [
        pytest.param(16, ["800.00", "800.00", "800.00"], id="the day before the balance"),
        pytest.param(17, ["800.00", "800.00", "800.00"], id="the balance's day"),
        pytest.param(18, ["800.00", "600.00", "600.00"], id="the day after"),
    ])
    def test_the_line_places_it(
        self, seed_user, card, paid, sent, owes,
    ):
        """800 where it was sent by Jan 17, and 800 - 200 = 600 from Jan 18 where after."""
        true_up_card(card, "800.00", _JAN[17])
        _matched(_line(seed_user, card, sent=sent), paid)

        assert _owes(seed_user, card, 17, 18, 22) == owes

    def test_its_plan_says_the_day_as_the_payment_does(self, seed_user, card, paid):
        """Sent Jan 17 on the card, asked either way, and no such day on checking's side."""
        _matched(_line(seed_user, card, sent=17), paid)
        on_the_card, on_checking = (
            leg_of(paid, account.id) for account in (card, seed_user["account"])
        )

        assert payment_of(on_the_card).side.sent_on == _JAN[17]
        assert share_of(on_the_card.record).side.sent_on == _JAN[17]
        assert payment_of(on_checking).side.sent_on is None

    def test_a_balance_typed_after_the_match(self, seed_user, card, paid):
        """1,000 - 200 from the posting day, until $800.00 typed for Jan 17 turns up."""
        _matched(_line(seed_user, card, sent=17), paid)
        assert _owes(seed_user, card, 17, 18, 22) == ["1000.00", "800.00", "800.00"]

        true_up_card(card, "800.00", _JAN[17])
        assert _owes(seed_user, card, 16, 17, 18, 22) == [
            "1000.00", "800.00", "800.00", "800.00",
        ]

    def test_a_later_file_that_says_it_was_sent_earlier(self, seed_user, card, paid):
        """Sent Jan 18 by the first file, and Jan 17 by the second: the earliest stands."""
        true_up_card(card, "800.00", _JAN[17])
        line = _line(seed_user, card, sent=18)
        _matched(line, paid)
        assert _owes(seed_user, card, 22) == ["600.00"]

        a_sighting(seed_user, an_import(seed_user, card), line, transaction_on=_JAN[17])
        db.session.commit()
        db.session.expire_all()
        assert _owes(seed_user, card, 22) == ["800.00"]

    def test_a_line_that_says_it_was_sent_after_it_posted(self, seed_user, card, paid):
        """Posted Jan 18, stated sent Jan 20: the card had it by Jan 18, so in Jan 19's $800.00."""
        true_up_card(card, "800.00", _JAN[19])
        _matched(_line(seed_user, card, sent=20, posted=18), paid)

        assert _owes(seed_user, card, 19, 20, 22) == ["800.00", "800.00", "800.00"]

    def test_a_day_he_types_himself_wins(self, seed_user, card, paid):
        """Jan 19 typed for the card once the match is undone: the day is his.

        While the match stands the day is the line's, and his is refused (ruling#563).
        """
        true_up_card(card, "800.00", _JAN[17])
        line = _line(seed_user, card, sent=17)
        _matched(line, paid)
        his = {"side_days": (transfer_service.SideDay(card.id, an_entered_day(_JAN[19])),)}
        with pytest.raises(ValidationError, match="undo the match first"):
            transfer_service.update_transfer(paid.id, paid.user_id, **his)
        db.session.rollback()
        unmatched(match_on(line.id))

        transfer_service.update_transfer(paid.id, paid.user_id, **his)
        db.session.commit()

        assert _owes(seed_user, card, 17, 18, 19, 22) == [
            "800.00", "800.00", "600.00", "600.00",
        ]

    def test_the_day_goes_with_the_line(self, seed_user, card, paid):
        """The match undone leaves the posting day, and nothing that says when it was sent.

        By hand the $800.00 still has the payment, as before the match.  The app reads
        800 - 200 = $600.00, as it did before step#6768 for as long as the line was matched:
        Jan 18 stays on the payment, after the balance, until its right line is matched.
        step#6237 stores no such day, and this figure goes with it.
        """
        true_up_card(card, "800.00", _JAN[17])
        _matched(_line(seed_user, card, sent=17), paid)
        (act,) = accepted_acts(seed_user, card)
        release_match(act.match_id, card.user_id, card.id)
        db.session.commit()
        db.session.expire_all()

        assert _owes(seed_user, card, 22) == ["600.00"]

    def test_a_statement_that_closed_between_the_two_days(
        self, seed_user, seed_periods, card,
    ):
        """Sent and $800.00 typed Jan 4, closed Jan 5 at $800.00, posted Jan 6: Jan 27 pays 800."""
        payment = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN[4])
        settle_payment(payment, _JAN[4])
        true_up_card(card, "800.00", _JAN[4])
        _matched(_line(seed_user, card, sent=4, posted=6), payment)
        template = due_date_payment(seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE)

        assert payment_price(template, _JAN[27], _JAN[22]) == Decimal("800.00")


class TestAPaymentTheLinePays:
    """Unpaid until the card's own line is matched to it."""

    @pytest.mark.parametrize(("dated", "sent", "owes"), [
        pytest.param((1, _JAN[17]), 16, "800.00", id="dated by the balance, sent before it"),
        pytest.param((1, _JAN[20]), 16, "800.00", id="dated after the balance, sent before it"),
        pytest.param(
            (3, date(2026, 2, 13)), 17, "600.00", id="two paychecks on, sent on its day",
        ),
    ])
    def test_the_line_places_it(  # pylint: disable=too-many-arguments
        self, seed_user, seed_periods, card, dated, sent, owes,
    ):
        """Sent before the balance's day, the $800.00 had it: 800, else 800 - 200 = 600.

        Sent on the day itself, the two days cannot say, and the plan does of a payment
        planned past the paycheck after the balance's: still to come when it was typed, it is
        not in it (task#5093).  Of a nearer one the match asks (step#6682).

        Pylint: ``too-many-arguments`` -- the example's fixtures and its row of the table.
        """
        period, day = dated
        payment = one_off_payment(seed_user, card, seed_periods[period], "200.00", day)
        true_up_card(card, "800.00", _JAN[17])
        _matched(_line(seed_user, card, sent=sent), payment)

        assert _owes(seed_user, card, 17, 22) == ["800.00", owes]

    def test_a_payoff_of_the_balance_itself(self, seed_user, card):
        """The $1,000.00 typed Jan 17 paid off that day and posted Jan 18 leaves $0.00.

        The card worked the payoff out from the $1,000.00, so it is not in it, though it was
        sent by the end of its day (ruling#4906).  By the day alone it would read as owed for
        good.
        """
        true_up_card(card, "1000.00", _JAN[17])
        payoff = _row_of(payday_payoff(seed_user, card), _JAN[16])
        _matched(_line(seed_user, card, sent=17, amount="1000.00"), payoff)

        assert _owes(seed_user, card, 17, 18, 22) == ["1000.00", "0.00", "0.00"]

    def test_two_lines_for_one_payment(self, seed_user, seed_periods, card):
        """$150.00 sent Jan 16 and $50.00 sent Jan 18, posted 18 and 19: sent by the first."""
        payment = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN[17])
        true_up_card(card, "800.00", _JAN[17])
        lines = [
            _line(seed_user, card, sent=16, posted=18, amount="150.00"),
            _line(seed_user, card, sent=18, posted=19, amount="50.00"),
        ]
        scope = a_scope(seed_user, card)
        accept_match(a_submission(scope, lines=lines, transfers=[payment]), scope)
        db.session.commit()

        assert _owes(seed_user, card, 17, 19, 22) == ["800.00", "800.00", "800.00"]

    def test_one_the_transfer_button_makes(self, seed_user, card):
        """Not in the app until its line is pressed: dated Jan 18 by the bank, not by a plan."""
        true_up_card(card, "800.00", _JAN[17])
        make_transfer(
            seed_user, _line(seed_user, card, sent=17), seed_user["account"], account=card,
        )
        db.session.commit()

        assert _owes(seed_user, card, 17, 18, 22) == ["800.00", "800.00", "800.00"]


def test_an_account_that_is_no_card_goes_by_its_bank(seed_user, seed_periods):
    """$200.00 into savings sent Jan 17, posted Jan 18, beside $500.00 typed for Jan 17.

    A savings balance drops and rises as its bank posts, so the $500.00 did not have it:
    500 + 200 = $700.00.  The savings here is one whose typed balance sets it.
    """
    savings = make_its_typed_balance_set_it(
        add_savings(seed_user, observed_on=_JAN[2]),
    )
    payment = one_off_payment(seed_user, savings, seed_periods[1], "200.00", _JAN[17])
    settle_payment(payment, _JAN[17])
    append_balance_assertion(
        db.session, savings, Decimal("500.00"),
        datetime(2026, 1, 17, 18, tzinfo=timezone.utc),
    )
    db.session.commit()
    _matched(_line(seed_user, savings, sent=17), payment)

    assert [
        str(checking_and_card(seed_user, savings, _JAN[22], _JAN[day])[1]) for day in (17, 18)
    ] == ["500.00", "700.00"]


def test_the_lines_are_read_once_for_every_payment(seed_user, seed_periods, card):
    """One query for the card's two payments, and none for the account that paid them."""
    for sent, amount in ((16, "200.00"), (17, "150.00")):
        payment = one_off_payment(seed_user, card, seed_periods[1], amount, _JAN[17])
        settle_payment(payment, _JAN[17])
        _matched(_line(seed_user, card, sent=sent, amount=amount), payment)
    scenario_id = seed_user["scenario"].id

    def lines_read(account):
        """``(days a balance has each payment from, queries that load bank lines)``.

        The records' own SELECT reads a matched line's day and amount and loads none.
        """
        db.session.expire_all()
        account_id = account.id
        shares, statements = capture_sql_statements(
            lambda: moved_on(account_id, scenario_id)
        )
        return (
            [share.side.in_balances_from for share in shares if not share.is_purchase],
            sum("AS budget_bank_statement_lines_id" in sql for sql, _ in statements),
        )

    assert lines_read(card) == ([_JAN[3], _JAN[16], _JAN[17]], 1)
    assert lines_read(seed_user["account"])[1] == 0
