"""Typing what an account was opened with again asks whether the new balance had the money.

**The example**, made up (step#7251).  Savings was opened with $1,000.00, and he said the $200.00
from checking was already in it.  He then types the opening again:

* $800.00 for the same day, because the $200.00 was not in it: 800 + 200 = $1,000.00.
* $900.00 for the same day, the $1,000.00 having been a typing slip: $900.00.

No date tells the two apart, and what he said of the $1,000.00 is no answer about either.

**The failing control** is the tree before the piece: the day worked out for the $200.00 is the
day savings opened, so the opening could be typed again for no day from then on, "this account
already records money moving", over a day nobody had said.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.routes.accounts.opening import books_opening_context
from app.services import cash_ledger, opening_service, transfer_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening, OpeningRestatementOutcome
from app.services.transfer_service import (
    OpeningUnanswered,
    SideDay,
    TransfersUnanswered,
    still_asked,
)
from app.utils.balance_predicates import is_projected
from tests._empty import EMPTY_TUPLE
from tests._events import event, event_of, in_balance, shown, side_on
from tests._ledger_rows import a_purchase, a_transaction
from tests._settle_days import as_paid_before_it_asked
from tests._test_helpers import (
    an_entered_day,
    restate_opening_equity,
    typed,
)
from tests.test_services.test_a_new_card_and_its_payer_ask import _Paying

_THOUSAND, _WITH_IT = Decimal("1000.00"), Decimal("1200.00")


class _Again(_Paying):
    """$200.00 to an account whose opening is then typed again."""

    def again(self, account, figure, after=0, *, said=None, rewards=None):
        """Type *account*'s opening for a day, answering each question with *said*.

        With ``None`` for *said* nothing is answered.  Returns what the save asked about.
        """
        opening = BooksOpening(self.day(after), Decimal(figure), rewards)
        try:
            opening_service.apply_opening_restatement(account=account, opening=opening)
        except TransfersUnanswered as refused:
            asked = refused.transfers
            assert not db.session.dirty and not db.session.new
        else:
            db.session.commit()
            return ()
        if said is None:
            return asked
        opening_service.apply_opening_restatement(
            account=account, opening=opening,
            answers={one.transfer_id: one.answer(said) for one in asked},
        )
        db.session.commit()
        return asked

    def paid(self, account, had, *, planned=0, on=0, **changes):
        """Plan the $200.00 into *account* and mark it Paid, with what he says."""
        self.plan(account, planned)
        self.pay(on, *(() if had is None else ((account, had),)), **changes)


@pytest.fixture(name="again")
def _again(seed_user, seed_periods):
    """An owner whose paychecks began before the accounts open."""
    return _Again(seed_user, seed_periods)


class TestTheSameDay:
    """Savings, opened with $1,000.00 on day 0 and typed again for day 0."""

    @pytest.mark.parametrize("before", [True, False])
    def test_it_asks_and_says_what_he_answered_last_time(self, again, before):
        """Unanswered, nothing is saved: savings opened with $1,000.00 still, his answer kept."""
        savings = again.open()
        again.paid(savings, before)

        [asked] = again.again(savings, "800.00")

        assert (asked.transfer_id, asked.amount) == (again.transfer.id, Decimal("200.00"))
        assert (asked.other_account, asked.dated) == (again.checking.name, again.day(0))
        assert asked.said_before is before
        assert asked.question.already_counted is None
        assert asked.question.asked_as.startswith("already in the $800.00 you opened The Sav")
        assert again.asks(3) == {"The Savings": before}
        assert again.reads(savings, 0, 9) == [_THOUSAND if before else _WITH_IT] * 2

    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("figure, said, reads", [
        ("800.00", False, _THOUSAND), ("900.00", True, Decimal("900.00")),
    ])
    def test_the_new_answer_is_what_counts(self, again, before, figure, said, reads):
        """800 + 200 = $1,000.00 where it was not in it, $900.00 where it was."""
        savings = again.open()
        again.paid(savings, before)

        again.again(savings, figure, said=said)

        assert again.reads(savings, 0, 9) == [reads, reads]
        assert again.asks(3) == {"The Savings": said}

    @pytest.mark.parametrize("figure, after", [("700.00", 0), ("800.00", 1)])
    def test_an_answer_about_another_balance_is_none(self, again, figure, after):
        """Answered of day 0's $800.00, and then the figure or the day typed over beside it."""
        savings = again.open()
        again.paid(savings, True)
        [asked] = again.again(savings, "800.00")

        with pytest.raises(TransfersUnanswered) as refused:
            opening_service.apply_opening_restatement(
                account=savings,
                opening=BooksOpening(again.day(after), Decimal(figure), None),
                answers={asked.transfer_id: asked.answer(False)},
            )

        assert refused.value.facts.startswith("Nothing was saved.")
        assert account_opening_fact(savings.id).opening_equity == _THOUSAND

    def test_typed_as_it_stands_it_asks_nothing(self, again):
        """The same day and figure change nothing."""
        savings = again.open()
        again.paid(savings, True)

        outcome = opening_service.apply_opening_restatement(
            account=savings, opening=BooksOpening(again.day(0), _THOUSAND, None),
        )

        assert outcome is OpeningRestatementOutcome.UNCHANGED

    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("said, left", [(True, "800.00"), (False, "600.00")])
    def test_money_that_left_the_account(self, again, before, said, left):
        """$200.00 out of savings: gone from the $800.00 already, or 800 - 200 = $600.00."""
        savings, holiday = again.open(), again.open("Checking")
        again.plan(holiday, from_account=savings)
        again.pay(0, (savings, before), (holiday, False))

        [asked] = again.again(savings, "800.00", said=said)

        assert (asked.other_account, asked.amount) == ("The Checking", Decimal("200.00"))
        assert asked.said_before is before
        assert asked.question.arriving is False
        assert again.reads(savings, 0, 9) == [Decimal(left)] * 2
        assert again.reads(holiday, 9) == [_WITH_IT]

    def test_each_transfer_is_asked_about_the_earliest_first(self, again):
        """$200.00 planned for day -1 and $50.00 for day -2: 800 + 50 = $850.00, one of each."""
        savings = again.open()
        again.paid(savings, True, planned=-1)
        later = again.transfer
        again.plan(savings, -2, amount=Decimal("50.00"))
        again.pay(0, (savings, True))

        asked = again.again(savings, "800.00")
        opening_service.apply_opening_restatement(
            account=savings, opening=BooksOpening(again.day(0), Decimal("800.00"), None),
            answers={
                one.transfer_id: one.answer(one.transfer_id == later.id) for one in asked
            },
        )
        db.session.commit()

        assert [one.transfer_id for one in asked] == [again.transfer.id, later.id]
        assert again.reads(savings, 9) == [Decimal("850.00")]

    def test_an_opening_that_named_no_balance(self, again):
        """An older account's, where nobody could be asked: typed again, it can be.

        $200.00 marked Paid on day 3 and counted on top.  Already in the $1,000.00 after all.
        """
        savings = again.open()
        restate_opening_equity(db.session, savings, _THOUSAND)
        db.session.commit()
        again.paid(savings, None, on=3)
        assert again.reads(savings, 9) == [_WITH_IT]

        [asked] = again.again(savings, "1000.00", said=True)

        assert asked.said_before is None
        assert again.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]


class TestAnotherDay:
    """The $1,000.00 was another day's balance."""

    @pytest.mark.parametrize("had", [True, False])
    @pytest.mark.parametrize("said, reads", [(True, _WITH_IT), (False, Decimal("1400.00"))])
    def test_a_later_one(self, again, had, said, reads):
        """$1,200.00 on day 5: with the $200.00 in it, or 1,200 + 200 = $1,400.00."""
        savings = again.open()
        again.paid(savings, had, on=3)

        [asked] = again.again(savings, "1200.00", 5, said=said)

        assert asked.said_before is had
        assert again.reads(savings, 5, 9) == [reads, reads]

    def test_the_date_box_takes_it(self, again):
        """The card's last day is today, not the day before one the app worked out itself."""
        savings = again.open()
        again.paid(savings, True)

        with again.held(5):
            assert books_opening_context(savings)["ceiling"].day == again.day(5)

    def test_never_past_a_day_somebody_gave(self, again):
        """Savings' own bank had the money on day 3, so the opening stays before it."""
        savings = again.open()
        again.paid(savings, None, on=3, side_days=(
            SideDay(savings.id, an_entered_day(again.day(3))),
        ))

        with pytest.raises(ValidationError, match=again.day(3).isoformat()):
            again.again(savings, "1200.00", 3)
        db.session.rollback()

        assert again.again(savings, "900.00", 2) == EMPTY_TUPLE
        assert again.reads(savings, 2, 3) == [Decimal("900.00"), Decimal("1100.00")]

    @pytest.mark.parametrize("said, reads", [
        (False, ["500.00", "500.00", "700.00", "700.00"]),
        (True, ["500.00"] * 4),
    ])
    def test_an_earlier_one(self, again, said, reads):
        """$500.00 on day -5, the $200.00 of that day paid on day 0 and in its $1,000.00.

        That says nothing of day -5, so it asks: 500 + 200 = $700.00 from day 0, or $500.00.
        """
        savings = again.open()
        again.paid(savings, True, planned=-5)

        [asked] = again.again(savings, "500.00", -5, said=said)

        assert (asked.said_before, asked.question.already_counted) == (True, None)
        assert again.reads(savings, -5, -1, 0, 9) == [Decimal(one) for one in reads]

    def test_an_earlier_one_it_was_planned_after(self, again):
        """Planned for day -4, so day -5's $500.00 is not asked about: 500 + 200 from day 0."""
        savings = again.open()
        again.paid(savings, True, planned=-4)

        assert again.again(savings, "500.00", -5) == EMPTY_TUPLE

        assert again.reads(savings, -1, 0, 9) == [
            Decimal("500.00"), Decimal("700.00"), Decimal("700.00"),
        ]

    @pytest.mark.parametrize("paid_on, refused", [(3, True), (5, True), (6, False)])
    def test_a_later_one_before_the_day_it_was_planned_for(self, again, paid_on, refused):
        """Planned for day 9 and paid early.  Day 5's $1,200.00 may have it, if paid by then.

        Nobody is asked of one planned after day 5, so its date is what to put right.  Paid on
        day 6 it was not in it: 1,200 + 200 = $1,400.00 from then.
        """
        savings = again.open()
        again.paid(savings, None, planned=9, on=paid_on)

        if refused:
            with pytest.raises(ValidationError, match=r"\. Undo it, change its date to .* or"):
                again.again(savings, "1200.00", 5)
            db.session.rollback()
            assert account_opening_fact(savings.id).opening_equity == _THOUSAND
        else:
            assert again.again(savings, "1200.00", 5) == EMPTY_TUPLE
            assert again.reads(savings, 5, 6) == [_WITH_IT, Decimal("1400.00")]

    def test_an_earlier_one_he_answered_by_saying_no(self, again):
        """Not in day 0's $1,000.00, so not in day -5's $500.00: 500 + 200 from day 0."""
        savings = again.open()
        again.paid(savings, False)

        assert again.again(savings, "500.00", -5) == EMPTY_TUPLE

        assert again.reads(savings, -1, 0, 9) == [
            Decimal("500.00"), Decimal("700.00"), Decimal("700.00"),
        ]


class TestWhatItDoesNotAskAbout:
    """Where the app knows, or where nobody could have been counted twice."""

    def test_a_transfer_planned_after_the_day(self, again):
        """Planned for the day after it opened, and paid that day: 800 + 200 from then."""
        savings = again.open()
        again.paid(savings, None, planned=1, on=1)

        assert again.again(savings, "800.00") == EMPTY_TUPLE
        assert again.reads(savings, 0, 1) == [Decimal("800.00"), _THOUSAND]

    def test_one_not_paid_waits_for_paid(self, again):
        """It is in no balance yet, and Paid asks about the figure that stands then."""
        savings = again.open()
        again.plan(savings)

        assert again.again(savings, "800.00") == EMPTY_TUPLE

        said = again.refuses(OpeningUnanswered, again.pay, 3)
        assert "already in the $800.00 you opened The Savings with" in said
        assert is_projected(again.transfer)

    def test_one_closed_at_nothing(self, again):
        """$0.00 moved no money."""
        savings = again.open()
        again.paid(savings, True, on=3, figure=typed(Decimal("0.00")))

        assert again.again(savings, "800.00") == EMPTY_TUPLE

    def test_a_no_whose_day_came_since(self, again):
        """Not in the $1,000.00, and he types that it moved on day 2: 900 + 200 from then."""
        savings = again.open()
        again.paid(savings, False)
        again.save(3, side_days=(SideDay(savings.id, an_entered_day(again.day(2))),))

        assert again.again(savings, "900.00") == EMPTY_TUPLE

        assert again.reads(savings, 0, 2) == [Decimal("900.00"), Decimal("1100.00")]


@pytest.mark.parametrize("before", [False, None])
@pytest.mark.parametrize("said, reads", [(True, "900.00"), (False, "1100.00")])
def test_its_own_banks_day_is_no_answer(again, before, said, reads):
    """Savings' bank had it on day 2, by when the $900.00 of day 0 could have had it too.

    900 + 200 = $1,100.00 from day 2 where it had not.
    """
    savings = again.open()
    again.paid(savings, False)
    shown(again.transfer, Decimal("200.00"), again.day(2), account=savings)
    db.session.commit()
    if before is None:
        as_paid_before_it_asked(again.transfer, savings)
        db.session.commit()

    [asked] = again.again(savings, "900.00", said=said)

    assert asked.said_before is before
    assert again.reads(savings, 0, 2) == [Decimal("900.00"), Decimal(reads)]


def test_a_no_about_money_that_left_goes_with_its_balance(again):
    """Not out of the $1,000.00, and he types that it left on day 2: 900 - 200 from then.

    A page drawn before the save is out of date, so the transfer's version rises.
    """
    savings, holiday = again.open(), again.open("Checking")
    again.plan(holiday, from_account=savings)
    again.pay(0, (savings, False), (holiday, False))
    again.save(3, side_days=(SideDay(savings.id, an_entered_day(again.day(2))),))
    drawn = again.transfer.version_id

    assert again.again(savings, "900.00") == EMPTY_TUPLE

    assert side_on(event_of(again.transfer), savings).after_balance_id is None
    assert again.transfer.version_id > drawn
    assert again.reads(savings, 0, 2) == [Decimal("900.00"), Decimal("700.00")]


def test_a_yes_is_asked_again_though_the_bank_posted_it_later(again):
    """In the $1,000.00 on day 0, and savings' own line of day 2 says nothing against it.

    Typed again as $900.00, day 2 alone would add it: 900 + 200 = $1,100.00.
    """
    savings = again.open()
    again.paid(savings, True)
    shown(again.transfer, Decimal("200.00"), again.day(2), account=savings)
    db.session.commit()
    assert again.reads(savings, 0, 2) == [_THOUSAND, _THOUSAND]

    [asked] = again.again(savings, "900.00", said=True)

    assert asked.said_before is True
    assert again.reads(savings, 0, 2) == [Decimal("900.00")] * 2


class TestACard:
    """A card opened owing $800.00 on day 0, and $200.00 sent to it the day before."""

    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("said, owes", [(True, "-700.00"), (False, "-500.00")])
    def test_a_paid_payment_is_asked_about(self, again, before, said, owes):
        """It owed $700.00 with the payment off it already, or 700 - 200 = $500.00."""
        card = again.card()
        again.plan(card, -1)
        again.pay(0, balance_answer=again.says(0, before))

        [asked] = again.again(card, "-700.00", said=said)

        assert asked.said_before is before
        assert asked.question.asked_as.startswith("already in the $700.00 you opened The Cr")
        assert again.reads(card, 0, 9) == [Decimal(owes)] * 2
        assert again.question(3).already_in is said

    def test_an_unpaid_one_he_said_was_not_in_it(self, again):
        """The question is put again on its popup, about the balance that stands."""
        card = again.card()
        again.plan(card, -1)
        again.save(0, balance_answer=again.says(0, False))
        assert again.question(0).already_in is False

        assert again.again(card, "-700.00") == EMPTY_TUPLE

        assert again.question(0).already_in is None
        assert again.question(0).owed == Decimal("700.00")

    def test_its_cash_back_alone_asks_nothing(self, again):
        """The balance is the one that stood, so what he said of it does too.

        Of a payment no door asked about, he is not asked by a save that is not about it.
        """
        card = again.card()
        again.plan(card, -1)
        transfer_service.update_transfer(
            again.transfer.id, again.transfer.user_id,
            status_id=ref_cache.status_id(StatusEnum.DONE),
            side_days=(SideDay(again.checking.id, an_entered_day(again.day(1))),),
        )
        db.session.commit()

        assert again.again(card, "-800.00", rewards=Decimal("12.00")) == EMPTY_TUPLE

        assert account_opening_fact(card.id).opening_rewards == Decimal("12.00")

    def test_a_drop_he_explained_in_a_balance_no_longer_read(self, again):
        """The $800.00 of day 0, once the card opened on day -5, and then typed again."""
        card = again.card()
        named = account_opening_fact(card.id).balance_id
        again.again(card, "-900.00", -5)
        db.session.add(UnexplainedDropAnswer(account_id=card.id, anchor_id=named))
        db.session.commit()

        again.again(card, "-700.00")

        assert db.session.query(UnexplainedDropAnswer).count() == 0
        assert still_asked(card, BalanceContext.build(card.user_id)) is None


def test_a_purchase_bought_by_then_refuses_the_opening_though_its_line_posts_later(again):
    """$55.00 bought on day -2, on a card opened on day -5, and ticked in day 0's balance.

    Its line posts on day 1, and his own day stands under it: undoing the match gives it back,
    so the card cannot be opened on day 0 (the Decision on step#7252).  Until step#7252 the
    line's day was stored over his, and the $755.00 typed for day 0 was taken.
    """
    card = again.card()
    named = account_opening_fact(card.id).balance_id
    again.again(card, "-700.00", -5)
    envelope = a_transaction(
        again.seed_user, name="Groceries", amount="500.00", is_envelope=True, account=card,
        period=again.paychecks[1], template=False,
    )
    bought = a_purchase(
        again.seed_user, envelope, amount="55.00", purchased_on=again.day(-2), account=card,
    )
    in_balance(db.session.get(AccountAnchorHistory, named), bought)
    shown(event(bought.ref), Decimal("-55.00"), again.day(1))
    db.session.commit()

    opened_with = account_opening_fact(card.id).balance_id

    with pytest.raises(ValidationError, match=f"money moving on {again.day(-2)}"):
        again.again(card, "-755.00")

    assert account_opening_fact(card.id).balance_id == opened_with
    assert event(bought.ref).side.in_balance_id == named


def test_a_day_worked_out_still_bounds_a_loan(again):
    """Nobody is asked about a loan, so its start stays before money moved into it."""
    savings = again.open()
    again.paid(savings, True)

    assert cash_ledger.earliest_stated_movement_day(savings.id) is None
    assert cash_ledger.earliest_recorded_movement_day(savings.id) == again.day(0)
    assert side_on(event_of(again.transfer), savings).in_balance_id is not None
