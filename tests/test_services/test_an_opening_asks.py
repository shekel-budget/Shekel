"""Paid asks whether the balance an account was opened with had the money (step#7251).

**The example**, made up.  Savings is opened with $1,000.00 on a paycheck's first day, and
$200.00 goes to it from checking.  Already in: savings reads $1,000.00 from the day it opened.
Not in: 1,000 + 200 = $1,200.00 from the day the money came.  No date says which it was, so Paid
is refused until he does, and what he says is kept against that balance.

**The failing control** is the tree before the piece: Paid pressed the day savings opened was
refused with nowhere to say so, and pressed three days later it was saved with nothing asked, so
the $200.00 already in the $1,000.00 read $1,200.00.

How each answer is counted is graded in :mod:`tests.test_services.test_money_in_the_opening`;
here, when it is asked, what a save does with what he says, and what it refuses.
"""

from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.services import opening_service, transfer_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.cash_ledger import account_opening_fact
from app.services.money_moved import moved_on
from app.services.opening_service import BooksOpening
from app.services.pay_calendar import calendar_for
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service import (
    AnswerRefused,
    BalanceAnswer,
    OpeningUnanswered,
    SideDay,
    opening_questions,
)
from app.utils.balance_predicates import is_projected
from tests._empty import EMPTY_DICT
from tests._events import event_of, shown, side_on
from tests._settle_days import as_paid_before_it_asked
from tests._test_helpers import (
    an_entered_day,
    create_account_via_service,
    create_transfer,
    freeze_today,
    restate_account_opening,
    restate_opening_equity,
)

_THOUSAND, _WITH_IT = Decimal("1000.00"), Decimal("1200.00")
_LESS_IT = Decimal("800.00")


class _Asked:
    """$200.00 from one account to another, each act done on its own day.

    Days are counted from the one the accounts open: the first of a 14-day paycheck, so the
    paycheck after it ends on day 27.
    """

    def __init__(self, seed_user, paychecks):
        """The accounts open on the third paycheck's first day."""
        self.seed_user, self.paychecks = seed_user, paychecks
        self.opened_on = paychecks[2].start_date
        self.checking = seed_user["account"]
        self.transfer = None

    def day(self, after):
        """The day *after* that many days."""
        return self.opened_on + timedelta(days=after)

    @contextmanager
    def held(self, after):
        """Hold the clock at noon that many days on."""
        with pytest.MonkeyPatch.context() as clock:
            freeze_today(clock, self.day(after))
            yield

    def retype(self, account, figure):
        """Type *account*'s opening again, on the account's own page."""
        opening_service.apply_opening_restatement(account=account, opening=BooksOpening(
            opened_on=self.opened_on, equity=Decimal(figure), rewards=None,
        ))
        db.session.commit()

    def open(self, kind="Savings", figure="1000.00"):
        """Add an account as the app adds one."""
        account = create_account_via_service(
            self.seed_user, db.session, kind, f"The {kind}", Decimal(figure), self.opened_on,
        )
        db.session.commit()
        return account

    def plan(self, to_account, planned=0, *, from_account=None, amount=Decimal("200.00")):
        """Plan the transfer for a day, the $200.00 if no other."""
        paycheck = [
            one for one in self.paychecks if one.start_date <= self.day(planned)
        ][-1]
        self.transfer = create_transfer(
            self.seed_user, from_account or self.checking, to_account, paycheck,
            amount=amount, due_date=self.day(planned),
        )
        db.session.commit()

    def on_its_page(self, on, *, is_asked):
        """Each account its page speaks of that day, and what he has said of it."""
        with self.held(on):
            questions = opening_questions(
                self.transfer, calendar_for(self.transfer.user_id),
            )
        return {
            question.account.name: question.already_counted for question in questions
            if question.is_asked is is_asked
        }

    def asks(self, on):
        """Each account asked about that day, and what he has said of it."""
        return self.on_its_page(on, is_asked=True)

    def save(self, on, *answers, **changes):
        """Save it that day, each answer an account and whether its opening had the money."""
        with self.held(on):
            transfer_service.update_transfer(
                self.transfer.id, self.transfer.user_id, opening_answers=tuple(
                    BalanceAnswer(account_opening_fact(account.id).balance_id, had)
                    for account, had in answers
                ), **changes,
            )
            db.session.commit()

    def pay(self, on, *answers, **changes):
        """Mark it Paid that day, with what he says."""
        self.save(on, *answers, status_id=ref_cache.status_id(StatusEnum.DONE), **changes)

    def shows(self, account, on, amount):
        """*account*'s bank posts it that day, and the line is matched to it."""
        with self.held(on + 1):
            shown(self.transfer, Decimal(amount), self.day(on), account=account)
            db.session.commit()

    def undo(self):
        """Undo its payment."""
        transfer_service.undo_transfer(self.transfer.id, self.transfer.user_id)
        db.session.commit()

    def refuses(self, kind, act, *args, **changes):
        """Have *act* refused, and return what it says."""
        with pytest.raises(kind) as refused:
            act(*args, **changes)
        db.session.rollback()
        return refused.value.facts

    def moves_on(self, account):
        """The day the app has the money move on *account*."""
        (share,) = [
            share for share in moved_on(account.id, self.seed_user["scenario"].id)
            if share.plan.transfer is not None
            and share.plan.transfer.id == self.transfer.id
        ]
        return share.side.bank_day.civil

    def reads(self, account, *after):
        """What *account* reads at the end of each day."""
        ctx = BalanceContext.build(self.seed_user["user"].id, as_of=self.day(30))
        return [balance_at(account, ctx, self.day(days)) for days in after]


@pytest.fixture(name="asked")
def _asked(seed_user, seed_periods):
    """An owner whose paychecks began before the accounts open."""
    return _Asked(seed_user, seed_periods)


class TestWhenItIsAsked:
    """Savings opened on day 0; the paycheck after its own ends on day 27."""

    @pytest.mark.parametrize("pressed", [0, 3])
    @pytest.mark.parametrize("planned, asks", [(-1, True), (0, True), (1, False)])
    def test_the_day_it_is_planned_for_decides(self, asked, planned, asks, pressed):
        """By the day savings opened, whichever day Paid is pressed (ruling#7410)."""
        asked.plan(asked.open(), planned)

        assert asked.asks(pressed) == ({"The Savings": None} if asks else {})
        assert asked.on_its_page(pressed, is_asked=False) == EMPTY_DICT

    @pytest.mark.parametrize("planned, speaks", [(1, True), (27, True), (28, False)])
    def test_one_paid_and_never_asked_says_what_counts(self, asked, planned, speaks):
        """Planned by the end of the next paycheck, its page says so (ruling#7411)."""
        savings = asked.open()
        asked.plan(savings, planned)

        asked.pay(3)

        assert asked.asks(3) == EMPTY_DICT
        assert asked.on_its_page(3, is_asked=False) == (
            {"The Savings": None} if speaks else {}
        )
        assert asked.reads(savings, 0, 3) == [_THOUSAND, _WITH_IT]

    def test_a_day_given_for_the_account_itself_is_the_answer(self, asked):
        """Savings' bank had it on day 1: nothing left to ask, and 1,000 + 200 from then."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, side_days=(SideDay(savings.id, an_entered_day(asked.day(1))),))

        assert asked.asks(3) == EMPTY_DICT
        assert asked.reads(savings, 0, 1) == [_THOUSAND, _WITH_IT]

    def test_an_opening_nobody_typed_is_not_asked_about(self, asked):
        """The app worked it out, so there is no balance to have had it."""
        assert account_opening_fact(asked.checking.id).balance_id is None
        asked.plan(asked.checking, from_account=asked.open())

        assert asked.asks(3) == {"The Savings": None}

    def test_a_loan_is_not(self, asked):
        """It starts at the amount borrowed, which no payment was already in.

        Though the balance typed as it was added is named like any other's.
        """
        loan = asked.open("Auto Loan", "-5000.00")
        assert account_opening_fact(loan.id).balance_id is not None
        asked.plan(loan, from_account=asked.open())

        assert asked.asks(3) == {"The Savings": None}

    def test_nor_a_card_a_payment_goes_into(self, asked):
        """It has a question of its own; the account paying it is asked about like any other."""
        asked.plan(asked.open("Credit Card", "-800.00"), from_account=asked.open())

        assert asked.asks(3) == {"The Savings": None}

    def test_nor_one_closed_at_nothing(self, asked):
        """$0.00 moved no money for a balance to hold, though Paid asked before he typed it."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, True), figure=Decimal("0.00"))

        assert asked.asks(3) == EMPTY_DICT
        assert asked.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]

        asked.undo()
        assert asked.asks(3) == {"The Savings": None}


class TestWhatPaidDoesWithIt:
    """$200.00 planned for the day savings opened with $1,000.00."""

    @pytest.mark.parametrize("pressed", [0, 3])
    def test_unanswered_it_is_refused(self, asked, pressed):
        """It says which balance, and the transfer is as it was."""
        savings = asked.open()
        asked.plan(savings)

        assert asked.refuses(OpeningUnanswered, asked.pay, pressed) == (
            "Not marked Paid yet. Say whether this money was already in the $1,000.00 you "
            f"opened The Savings with on {asked.opened_on:%b} {asked.opened_on.day}."
        )
        assert is_projected(asked.transfer)
        assert asked.reads(savings, 0, 9)[0] == _THOUSAND

    @pytest.mark.parametrize("pressed, had, reads", [
        (0, True, (_THOUSAND, _THOUSAND, _THOUSAND)),
        (3, True, (_THOUSAND, _THOUSAND, _THOUSAND)),
        (0, False, (_WITH_IT, _WITH_IT, _WITH_IT)),
        (3, False, (_THOUSAND, _THOUSAND, _WITH_IT)),
    ])
    def test_each_answer_the_day_it_opened_and_three_days_on(self, asked, pressed, had, reads):
        """In it, 800 + 200 from the start; not in it, 1,000 + 200 from the press."""
        savings = asked.open()
        asked.plan(savings)

        asked.pay(pressed, (savings, had))

        assert asked.asks(pressed) == {"The Savings": had}
        assert asked.reads(savings, 0, 2, 3) == list(reads)

    def test_he_may_change_it_and_back(self, asked):
        """Paid on day 3: in it, then not, then in it again, one link at a time."""
        savings = asked.open()
        asked.plan(savings)
        balance_id = account_opening_fact(savings.id).balance_id
        asked.pay(3, (savings, True))

        for had, links, reads in (
            (False, (None, balance_id), _WITH_IT), (True, (balance_id, None), _THOUSAND),
        ):
            asked.save(3, (savings, had))
            side = side_on(event_of(asked.transfer), savings)
            assert (side.in_balance_id, side.after_balance_id) == links
            assert asked.reads(savings, 9) == [reads]

    def test_what_he_said_shows_however_the_plan_moves(self, asked):
        """Re-dated far past the paycheck it was asked for, it still says what he answered."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, True))

        asked.save(3, (savings, True), due_date=asked.day(60))

        assert asked.asks(3) == {"The Savings": True}

    def test_the_answer_it_was_drawn_with_is_no_news(self, asked):
        """A save of its name posts it back beside a day he types: the day is what he changed."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, True))

        asked.save(
            3, (savings, True), name="To savings",
            side_days=(SideDay(savings.id, an_entered_day(asked.day(1))),),
        )

        assert asked.reads(savings, 0, 1) == [_THOUSAND, _WITH_IT]

    def test_both_accounts_opened_that_day(self, asked):
        """Each is asked and each must be answered: savings had it, checking had not let it go.

        Savings holds $1,000.00 throughout, so the $200.00 had left checking by the day both
        opened: 1,000 - 200 = $800.00 from that day.
        """
        savings, checking = asked.open(), asked.open("Checking")
        asked.plan(savings, from_account=checking)
        assert asked.asks(3) == {"The Checking": None, "The Savings": None}

        said = asked.refuses(OpeningUnanswered, asked.pay, 3)
        assert "already out of the $1,000.00 you opened The Checking with" in said
        assert "whether it was already in the $1,000.00 you opened The Savings with" in said
        said = asked.refuses(OpeningUnanswered, asked.pay, 3, (savings, True))
        assert "The Checking" in said and "The Savings" not in said

        asked.pay(3, (savings, True), (checking, False))
        assert asked.reads(savings, 0, 3) == [_THOUSAND, _THOUSAND]
        assert asked.reads(checking, 0, 3) == [_LESS_IT, _LESS_IT]

    def test_undone_and_paid_again(self, asked):
        """A Yes goes with the payment it was said of, so the next Paid asks again."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, True))
        asked.undo()

        assert asked.asks(3) == {"The Savings": None}
        asked.refuses(OpeningUnanswered, asked.pay, 3)

    def test_set_back_to_planned_beside_the_yes_it_was_drawn_with(self, asked):
        """The Yes says nothing new, so what he presses is what happens."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, True))

        asked.save(
            3, (savings, True), status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        )

        assert is_projected(asked.transfer)



class TestTheOtherAccountAfterAYes:
    """$200.00 already in the balance one account was opened with had left the other by then.

    The control is the tree before the piece, which counted it on the other account from the
    day Paid was pressed: checking read $1,000.00, $200.00 too much, until then.
    """

    @pytest.mark.parametrize("pressed", [0, 3, 9])
    def test_it_left_checking_by_the_day_savings_opened(self, asked, pressed):
        """Checking holds $1,000.00 the day before, and 1,000 - 200 = $800.00 from day 0."""
        savings = asked.open()
        asked.plan(savings, -1)

        asked.pay(pressed, (savings, True))

        assert asked.reads(asked.checking, -1, 0, 9) == [_THOUSAND, _LESS_IT, _LESS_IT]
        assert asked.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]

    def test_it_reached_checking_by_the_day_savings_opened(self, asked):
        """Already out of savings' $1,000.00: checking holds 1,000 + 200 from day 0."""
        savings = asked.open()
        asked.plan(asked.checking, from_account=savings)

        asked.pay(3, (savings, True))

        assert asked.reads(asked.checking, -1, 0, 3) == [_THOUSAND, _WITH_IT, _WITH_IT]
        assert asked.reads(savings, 0, 3) == [_THOUSAND, _THOUSAND]

    @pytest.mark.parametrize("says", ["he types it", "its bank shows it"])
    def test_a_day_given_for_checking_stands(self, asked, says):
        """Day 2, for checking: $1,000.00 until then."""
        savings = asked.open()
        asked.plan(savings)

        if says == "he types it":
            asked.pay(3, (savings, True), side_days=(
                SideDay(asked.checking.id, an_entered_day(asked.day(2))),
            ))
        else:
            asked.pay(3, (savings, True))
            asked.shows(asked.checking, 2, "-200.00")

        assert asked.reads(asked.checking, 1, 2) == [_THOUSAND, _LESS_IT]

    def test_a_bank_day_of_savings_says_nothing_of_checking(self, asked):
        """Savings' bank posts it on day 2, and the $1,000.00 had it: gone by day 0."""
        savings = asked.open()
        asked.plan(savings)

        asked.pay(3, (savings, True))
        asked.shows(savings, 2, "200.00")

        assert asked.reads(asked.checking, -1, 0) == [_THOUSAND, _LESS_IT]

    def test_it_goes_with_the_answer(self, asked):
        """Changed to No, checking counts it from the day Paid was pressed; and back again."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, True))

        asked.save(5, (savings, False))
        assert asked.reads(asked.checking, 0, 2, 3) == [_THOUSAND, _THOUSAND, _LESS_IT]

        asked.save(5, (savings, True))
        assert asked.reads(asked.checking, 0, 2, 3) == [_LESS_IT] * 3

    @pytest.mark.parametrize("had, left_on", [(True, 0), (False, 2)])
    def test_two_opened_on_two_days(self, asked, had, left_on):
        """Out of savings, opened day 0, into one opened day 2 that had it: gone by day 2.

        Out of savings' $1,000.00 already, it had gone by day 0; the other counts it from
        the day it opened all the same.
        """
        savings = asked.open()
        asked.opened_on, first = asked.day(2), asked.opened_on
        other = asked.open("HYSA")
        asked.opened_on = first
        asked.plan(other, from_account=savings)

        asked.pay(5, (savings, had), (other, True))

        event = event_of(asked.transfer)
        for account, moved in ((savings, left_on), (other, 2)):
            assert asked.moves_on(account) == asked.day(moved)
            assert side_on(event, account).bank_day.day == asked.day(moved)
        assert asked.reads(other, 2, 5) == [_THOUSAND, _THOUSAND]
        assert asked.reads(savings, 1, 2, 5) == (
            [_THOUSAND] * 3 if had else [_THOUSAND, _LESS_IT, _LESS_IT]
        )

    @pytest.mark.parametrize("said_first", [False, True])
    def test_an_opening_nobody_typed_leaves_it_out_already(self, asked, said_first):
        """Checking's first balance is worked out for day 1, after the $200.00 had gone.

        In savings by day 0, it is in that balance already, so recording it takes it off a
        second time.  Refused as he says so: with Paid, and of one already Paid.
        """
        savings, checking = asked.open(), asked.open("Checking")
        restate_account_opening(db.session, checking, asked.day(1))
        db.session.commit()
        asked.plan(savings, from_account=checking)
        if said_first:
            asked.pay(3, (savings, False))

        with pytest.raises(ValidationError) as refused:
            (asked.save if said_first else asked.pay)(3, (savings, True))
        db.session.rollback()

        assert "The Checking's books open on" in str(refused.value)
        assert "anything that moved by then is already inside it" in str(refused.value)


class TestAnsweredBeforePaid:
    """$200.00 planned for the day savings opened, saved from its popup and not marked Paid."""

    @pytest.mark.parametrize("status", [None, StatusEnum.PROJECTED])
    def test_a_yes_marks_it_paid(self, asked, status):
        """It had moved: $1,000.00, where a plan still to bring it would come to $1,200.00.

        Whatever its Status box says.
        """
        savings = asked.open()
        asked.plan(savings)
        before = asked.reads(asked.checking, 3)[0]
        changes = {} if status is None else {"status_id": ref_cache.status_id(status)}

        asked.save(3, (savings, True), **changes)

        assert not is_projected(asked.transfer)
        assert asked.asks(3) == {"The Savings": True}
        assert asked.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]
        assert asked.reads(asked.checking, 3) == [before - Decimal("200.00")]

    def test_a_yes_beside_cancelled_is_refused(self, asked):
        """One of the two is wrong, and only he knows which."""
        savings = asked.open()
        asked.plan(savings)

        assert "Answer No to cancel it." in asked.refuses(
            AnswerRefused, asked.save, 3, (savings, True),
            status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        assert is_projected(asked.transfer)

    def test_a_yes_about_a_cancelled_one_is_refused(self, asked):
        """Not Paid, and never kept as the No an unpaid one keeps."""
        savings = asked.open()
        asked.plan(savings)
        asked.save(0, status_id=ref_cache.status_id(StatusEnum.CANCELLED))

        with pytest.raises(ValidationError, match="Cancelled"):
            asked.save(3, (savings, True))
        db.session.rollback()

        assert asked.transfer.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
        assert asked.transfer.after_balance_id is None

    def test_a_yes_for_one_account_asks_of_the_other(self, asked):
        """It is Paid now, and Paid waits for both.  In savings by day 0: 1,000 - 200 from then."""
        savings, checking = asked.open(), asked.open("Checking")
        asked.plan(savings, from_account=checking)

        said = asked.refuses(OpeningUnanswered, asked.save, 3, (savings, True))
        assert "The Checking" in said and "The Savings" not in said

        asked.save(3, (savings, True), (checking, False))
        assert asked.reads(savings, 0, 3) == [_THOUSAND, _THOUSAND]
        assert asked.reads(checking, 0, 3) == [_LESS_IT, _LESS_IT]

    @pytest.mark.parametrize("arrives, reads", [(True, _WITH_IT), (False, _LESS_IT)])
    def test_a_no_is_kept_until_paid_and_through_an_undo(self, asked, arrives, reads):
        """He says it once, of either account: Paid with nobody asked, undone, and Paid again.

        Paid the day it opened, and three days on.  One place holds it at a time.
        """
        savings = asked.open()
        accounts = {"to_account": savings} if arrives else {
            "to_account": asked.checking, "from_account": savings,
        }
        asked.plan(**accounts)

        asked.save(0, (savings, False))
        assert is_projected(asked.transfer)
        opened_with = account_opening_fact(savings.id).balance_id
        for paid_on in (0, 3):
            assert asked.asks(3) == {"The Savings": False}
            [leg] = [
                leg for leg in transfer_sides(asked.transfer) if leg.account_id == savings.id
            ]
            assert leg.after_balance_id == opened_with
            with asked.held(paid_on):
                transfer_service.press_paid(asked.transfer.id, asked.transfer.user_id)
                db.session.commit()
            side = side_on(event_of(asked.transfer), savings)
            assert side.after_balance_id == opened_with
            assert asked.transfer.paying_after_balance_id is None
            assert asked.asks(3) == {"The Savings": False}
            assert asked.reads(savings, 3) == [reads]
            asked.undo()

    def test_a_no_changed_to_a_yes(self, asked):
        """The Yes is what he says now, and the record keeps that alone."""
        savings = asked.open()
        asked.plan(asked.checking, from_account=savings)
        asked.save(0, (savings, False))

        asked.save(3, (savings, True))

        side = side_on(event_of(asked.transfer), savings)
        assert (side.in_balance_id, side.after_balance_id) == (
            account_opening_fact(savings.id).balance_id, None,
        )
        assert asked.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]

    @pytest.mark.parametrize("arrives", [True, False])
    def test_the_opening_typed_again_ends_it(self, asked, arrives):
        """He said it of the $1,000.00, and it is asked of the $900.00."""
        savings = asked.open()
        accounts = {"to_account": savings} if arrives else {
            "to_account": asked.checking, "from_account": savings,
        }
        asked.plan(**accounts)
        asked.save(0, (savings, False))

        asked.retype(savings, "900.00")

        assert asked.asks(3) == {"The Savings": None}

    def test_the_transfer_moved_to_another_account_ends_it(self, asked):
        """What he said was of savings, which the money no longer leaves."""
        savings, spare = asked.open(), asked.open("Checking")
        asked.plan(asked.checking, from_account=savings)
        asked.save(0, (savings, False))

        asked.save(3, from_account_id=spare.id)

        assert asked.asks(3) == {"The Checking": None}

    def test_a_day_before_the_balance_ends_it(self, asked):
        """Not out of day 0's $1,000.00; the opening is moved to day -5, and it left on day -2."""
        savings = asked.open()
        asked.plan(asked.checking, from_account=savings)
        asked.save(0, (savings, False))
        opening_service.apply_opening_restatement(account=savings, opening=BooksOpening(
            opened_on=asked.day(-5), equity=Decimal("1200.00"), rewards=None,
        ))
        db.session.commit()
        assert asked.asks(3) == EMPTY_DICT

        asked.pay(3, side_days=(SideDay(savings.id, an_entered_day(asked.day(-2))),))

        assert side_on(event_of(asked.transfer), savings).after_balance_id is None


class TestOnePlannedLater:
    """$200.00 planned for day 4, which nobody is asked about."""

    @pytest.mark.parametrize("arrives", [True, False])
    def test_paid_by_the_day_it_opened_it_says_what_to_change(self, asked, arrives):
        """On top it may count twice.  Dated day 0 it asks: $1,000.00 where it was counted."""
        savings = asked.open()
        accounts = (savings, asked.checking) if arrives else (asked.checking, savings)
        asked.plan(accounts[0], 4, from_account=accounts[1])
        opened, planned = (
            f"{asked.day(after):%b} {asked.day(after).day}" for after in (0, 4)
        )

        with pytest.raises(ValidationError) as refused:
            asked.pay(0)
        db.session.rollback()

        assert str(refused.value) == (
            f"Not saved: The Savings was opened with $1,000.00 on {opened}, and this "
            f"money had moved by then, but it is planned for {planned}. Change its date to "
            f"{opened} or earlier, and you will be asked whether the $1,000.00 already counts "
            f"it. The payment is {asked.transfer.name}."
        )
        assert is_projected(asked.transfer)
        asked.save(0, due_date=asked.day(0))
        assert asked.asks(0) == {"The Savings": None}
        asked.pay(0, (savings, True))
        assert asked.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]

    def test_he_may_say_it_was_in_it_all_the_same(self, asked):
        """Counted on top on day 3, until its page's Change says the $1,000.00 had it."""
        savings = asked.open()
        asked.plan(savings, 4)
        asked.pay(3)

        asked.save(5, (savings, True))

        assert asked.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]
        assert asked.asks(5) == {"The Savings": True}

    def test_a_save_beside_it_waits_for_no_answer(self, asked):
        """A day given for checking leaves savings counting it on top, from that day."""
        savings = asked.open()
        asked.plan(savings, 4)
        asked.pay(6)

        asked.save(6, side_days=(SideDay(asked.checking.id, an_entered_day(asked.day(5))),))

        assert asked.reads(savings, 4, 5) == [_THOUSAND, _WITH_IT]


class TestWhatItRefuses:
    """What cannot be so, and a door that did not ask."""

    def test_a_yes_beside_a_day_after_the_opening(self, asked):
        """Money savings' bank had on day 2 was not in what it opened with on day 0."""
        savings = asked.open()
        asked.plan(savings)

        said = asked.refuses(
            AnswerRefused, asked.pay, 3, (savings, True),
            side_days=(SideDay(savings.id, an_entered_day(asked.day(2))),),
        )

        assert said.startswith("Nothing was saved.") and "or answer No" in said
        assert is_projected(asked.transfer)

    def test_an_answer_about_what_it_no_longer_opened_with(self, asked):
        """The opening was typed again since the page was drawn."""
        savings = asked.open()
        asked.plan(savings)
        drawn = BalanceAnswer(account_opening_fact(savings.id).balance_id, True)
        asked.retype(savings, "900.00")

        with asked.held(3), pytest.raises(PageOutOfDate) as refused:
            transfer_service.update_transfer(
                asked.transfer.id, asked.transfer.user_id,
                status_id=ref_cache.status_id(StatusEnum.DONE), opening_answers=(drawn,),
            )
        assert "What the account was opened with has changed" in refused.value.facts

    @pytest.mark.parametrize("planned", [0, 4])
    def test_an_opening_that_names_no_balance_still_refuses(self, asked, planned):
        """Nothing can be said of it, so Paid the day it opened is refused as it always was.

        Whatever day it is planned for: changing that would have him asked nothing.
        """
        savings = asked.open()
        restate_opening_equity(db.session, savings, Decimal("900.00"))
        db.session.commit()
        asked.plan(savings, planned)

        with pytest.raises(ValidationError, match="The Savings's books open") as refused:
            asked.pay(0)
        assert not isinstance(refused.value, OpeningUnanswered)

    def test_a_loan_planned_later_says_nothing_of_its_date(self, asked):
        """It is asked nothing, so another date would not have him asked either."""
        asked.plan(asked.open("Auto Loan", "-5000.00"), 4)

        with pytest.raises(ValidationError, match="^Money cannot have moved on "):
            asked.pay(0)

    def test_the_one_click_paid(self, asked):
        """It has no page to answer on, so it says what to answer and marks nothing."""
        asked.plan(asked.open())

        with asked.held(3), pytest.raises(OpeningUnanswered):
            transfer_service.press_paid(asked.transfer.id, asked.transfer.user_id)

    @pytest.mark.parametrize("on", [0, 3])
    def test_whatever_marks_it_paid_and_says_nothing(self, asked, on):
        """The settle and the save, with no word of an answer: refused as a press is."""
        asked.plan(asked.open())
        named = asked.transfer.id, asked.transfer.user_id
        paid = ref_cache.status_id(StatusEnum.DONE)

        with asked.held(on), pytest.raises(OpeningUnanswered):
            transfer_service.settle_transfer(*named)
        db.session.rollback()
        with asked.held(on), pytest.raises(OpeningUnanswered):
            transfer_service.update_transfer(*named, status_id=paid)
        db.session.rollback()

        assert is_projected(asked.transfer)

    def test_whatever_dates_a_paid_one_and_says_nothing(self, asked):
        """Paid before the app asked, then given checking's day by a save with no answer."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(3, (savings, False))
        as_paid_before_it_asked(asked.transfer, savings)
        db.session.commit()

        with asked.held(4), pytest.raises(OpeningUnanswered):
            transfer_service.update_transfer(
                asked.transfer.id, asked.transfer.user_id,
                side_days=(SideDay(asked.checking.id, an_entered_day(asked.day(2))),),
            )

    @pytest.mark.parametrize("had, reads", [(True, _THOUSAND), (False, _WITH_IT)])
    def test_what_he_said_holds_for_the_saves_that_ask_nobody(self, asked, had, reads):
        """Answered the day it opened, then renamed: the same check reads what he said."""
        savings = asked.open()
        asked.plan(savings)
        asked.pay(0, (savings, had))

        with asked.held(0):
            transfer_service.update_transfer(
                asked.transfer.id, asked.transfer.user_id, figure=Decimal("200.00"),
                side_days=(SideDay(asked.checking.id, an_entered_day(asked.day(0))),),
            )
        db.session.commit()

        assert asked.reads(savings, 0, 9) == [reads, reads]
