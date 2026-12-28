"""A payment into a card, and the balance the card or the account paying it was opened with.

**The example**, made up (step#7251).  A card is opened owing $800.00 the day after $300.00 was
sent to it.  Already off it: it owes $800.00, not $500.00.  Not yet: $500.00.  And checking opened
with $700.00, which the $300.00 had already left: $700.00, not $400.00.

**The failing control** is the tree before the piece.  The card's own question stopped short of
the balance it was opened with, so a Yes was refused with "Give a later day" and a payment marked
Paid later came off the $800.00 with nothing asked.  Checking was asked about under a Yes alone,
and never about its opening, whose words were "Cancel this payment instead".
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.services import money_writer, transfer_service
from app.services.anchor_service import AnchorTrueUpOutcome
from app.services.balance_at import BalanceContext
from app.services.cash_anchor_service import Told, apply_anchor_true_up
from app.services.cash_ledger import (
    account_opening_fact,
    cash_anchor_facts,
    walk_cash_ledger,
)
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service import (
    AnswerRefused,
    BalanceAnswer,
    OpeningUnanswered,
    PaymentAnswer,
    PaymentsUnanswered,
    SideDay,
    balance_question,
    days_a_statement_shows,
    line_asks,
    paying_question,
    settle_as_said,
)
from app.utils.balance_predicates import is_projected
from tests._empty import EMPTY_DICT
from tests._events import HowKnown, event_of, side_on
from tests._test_helpers import (
    an_observed_day,
    create_transfer,
    left_unexplained,
    restate_opening_equity,
)
from tests.test_services.test_an_opening_asks import _Asked

_THREE_HUNDRED = Decimal("300.00")
_OWES_800, _OWES_500 = Decimal("-800.00"), Decimal("-500.00")


class _Paying(_Asked):
    """$300.00 sent to a card the day before the accounts open."""

    def card(self, after=0):
        """Open a card owing $800.00 that many days on."""
        opened_on, self.opened_on = self.opened_on, self.day(after)
        card = self.open("Credit Card", "-800.00")
        self.opened_on = opened_on
        return card

    def question(self, on):
        """The question about the card's last typed balance, asked that day."""
        with self.held(on):
            return balance_question(
                self.transfer, BalanceContext.build(self.transfer.user_id),
            )

    def says(self, on, already_in, sent=-1):
        """What the popup posts for an answer about the card, a Yes with the day it was sent."""
        answer = self.question(on).answer(already_in)
        return replace(answer, sent_on=self.day(sent)) if already_in else answer

    def on(self, account):
        """What is recorded on *account*'s side."""
        return side_on(event_of(self.transfer), account)

    def given(self, account):
        """The day somebody gave for *account*'s side, or ``None`` for one worked out."""
        moved = self.on(account).bank_day
        return None if moved.known is HowKnown.WORKED_OUT else moved.day

    def type_balance(self, account, figure, after):
        """Type a balance of *account* for a day, on that day, with nothing to be asked."""
        with self.held(after):
            apply_anchor_true_up(
                account=account, new_balance=figure, observed_on=self.day(after),
            )

    def type_for(self, card, figure, after, *, said):
        """Type *figure* owed on *card* for a day, with what is said of the payment."""
        with self.held(after):
            return apply_anchor_true_up(
                account=card, new_balance=-Decimal(figure), observed_on=self.day(after),
                told=Told(answers={self.transfer.id: said}),
            ).outcome


@pytest.fixture(name="paying")
def _paying(seed_user, seed_periods):
    """An owner whose paychecks began before the accounts open."""
    return _Paying(seed_user, seed_periods)


class TestTheCardOpened:
    """$800.00 owed, typed as the card is added, the day after $300.00 was sent to it."""

    @pytest.mark.parametrize("pressed", [0, 3])
    def test_already_off_it(self, paying, pressed):
        """1,100 - 300 = $800.00 owed from the day it opened, checking having let it go before.

        The day it was sent is written on checking alone: the card has none by its opening.
        """
        card = paying.card()
        paying.plan(card, -1, amount=_THREE_HUNDRED)

        paying.pay(pressed, balance_answer=paying.says(pressed, True))

        assert paying.reads(card, 0, 3, 9) == [_OWES_800] * 3
        level = walk_cash_ledger(card, paying.seed_user["scenario"].id).opening_level
        assert level == Decimal("-1100.00")
        assert paying.on(card).in_balance_id == account_opening_fact(card.id).balance_id
        assert (paying.given(card), paying.given(paying.checking)) == (None, paying.day(-1))

    @pytest.mark.parametrize("pressed, reads", [
        (0, [_OWES_500] * 3), (3, [_OWES_800, _OWES_500, _OWES_500]),
    ])
    def test_not_yet_off_it(self, paying, pressed, reads):
        """800 - 300 = $500.00 owed, from the day Paid is pressed."""
        card = paying.card()
        paying.plan(card, -1, amount=_THREE_HUNDRED)

        paying.pay(pressed, balance_answer=paying.says(pressed, False))

        assert paying.reads(card, 0, 3, 9) == reads

    def test_unanswered_it_is_refused(self, paying):
        """Three days later as on the day: it was marked Paid, and $500.00 owed, in silence."""
        paying.plan(paying.card(), -1, amount=_THREE_HUNDRED)

        paying.refuses(transfer_service.AskedBeforePaid, paying.pay, 3, balance_answer=None)

        assert is_projected(paying.transfer)

    @pytest.mark.parametrize("pressed", [0, 3])
    def test_he_may_change_his_answer(self, paying, pressed):
        """The question stays on a payment he said No to, and a Yes then puts it right."""
        card = paying.card()
        paying.plan(card, -1, amount=_THREE_HUNDRED)
        paying.pay(pressed, balance_answer=paying.says(pressed, False))
        assert paying.question(3).already_in is False

        paying.save(3, balance_answer=paying.question(3).answer(True))

        assert paying.question(3).already_in is True
        assert paying.reads(card, 0, 3, 9) == [_OWES_800] * 3

    def test_nothing_is_asked_of_one_cancelled(self, paying):
        """Nothing was sent, whatever the $800.00 had."""
        card = paying.card()
        paying.plan(card, -1, amount=_THREE_HUNDRED)

        paying.save(0, status_id=ref_cache.status_id(StatusEnum.CANCELLED))

        assert paying.question(0) is None

    def test_of_a_balance_typed_since_the_dates_answer(self, paying):
        """Typed for day 5, and he said No and paid on day 8: after it by its days, as ever."""
        card = paying.card()
        paying.type_balance(card, _OWES_800, 5)
        paying.plan(card, 20, amount=_THREE_HUNDRED)

        paying.pay(8, balance_answer=paying.says(8, False))

        assert paying.question(8) is None

    def test_a_card_whose_opening_names_no_balance(self, paying):
        """Nothing could be recorded of its first balance, nor of that one put right."""
        card = paying.card()
        restate_opening_equity(db.session, card, _OWES_800)
        db.session.commit()
        paying.plan(card, -1, amount=_THREE_HUNDRED)
        assert paying.question(3) is None

        typed = apply_anchor_true_up(
            account=card, new_balance=_OWES_500, observed_on=paying.opened_on,
        )

        assert typed.outcome is AnchorTrueUpOutcome.COMMITTED
        assert paying.question(3) is None

    def test_a_balance_typed_since_is_the_one_asked_about(self, paying):
        """$500.00 owed typed on day 2: a day by the card's opening is no day it can hold."""
        card = paying.card()
        paying.type_balance(card, _OWES_500, 2)
        paying.plan(card, -1, amount=_THREE_HUNDRED)

        said = paying.refuses(
            AnswerRefused, paying.pay, 3, balance_answer=paying.says(3, True),
        )

        assert said.endswith("Give a later day.")

    @pytest.mark.parametrize("already_in, reads", [
        (True, [_OWES_800] * 3), (False, [_OWES_800, _OWES_500, _OWES_500]),
    ])
    def test_put_right_the_same_day(self, paying, already_in, reads):
        """Opened at $700.00 and typed again at $800.00: in the $800.00, or 800 - 300."""
        card = paying.open("Credit Card", "-700.00")
        apply_anchor_true_up(
            account=card, new_balance=_OWES_800, observed_on=paying.opened_on,
        )
        paying.plan(card, -1, amount=_THREE_HUNDRED)

        paying.pay(3, balance_answer=paying.says(3, already_in))

        assert paying.question(3).already_in is already_in
        assert paying.reads(card, 0, 3, 9) == reads

    def test_a_line_of_checking_on_the_day_it_opened(self, paying):
        """Checking's bank took it the day the card opened, and the $800.00 had it."""
        card = paying.card()
        paying.plan(card, -1, amount=_THREE_HUNDRED)
        line = SideDay(paying.checking.id, an_observed_day(paying.day(0)))
        with paying.held(1):
            asks = line_asks(
                paying.transfer, BalanceContext.build(paying.transfer.user_id), line,
            )
            settle_as_said(asks, asks.about.answer(True), line, submitted=None)
        db.session.commit()

        assert paying.reads(card, 0, 3, 9) == [_OWES_800] * 3

    def test_a_line_of_checking_beside_a_yes(self, paying):
        """Planned for day 0 and in the $800.00: the line is checking's, and the card has none."""
        card = paying.card()
        paying.plan(card, amount=_THREE_HUNDRED)
        line = SideDay(paying.checking.id, an_observed_day(paying.day(1)))

        shown, on_the_card = days_a_statement_shows(
            paying.transfer, line, paying.question(1), paying.says(1, True, 0),
        )

        assert (shown, on_the_card) == (line, SideDay(card.id, None, in_a_balance=True))


class TestOnePlannedAfterTheCardOpened:
    """$300.00 planned for day 1, and the card opened owing $800.00 on day 0."""

    def test_nobody_is_asked(self, paying):
        """It comes off the $800.00 by its own date: 800 - 300 = $500.00 (ruling#7410)."""
        card = paying.card()
        paying.plan(card, 1, amount=_THREE_HUNDRED)
        assert paying.question(3) is None

        paying.pay(3)

        assert paying.reads(card, 0, 9) == [_OWES_800, _OWES_500]

    def test_a_balance_typed_since_reaches_further(self, paying):
        """One typed for day 2 is asked about by its own rule (ruling#7165)."""
        card = paying.card()
        paying.type_balance(card, _OWES_800, 2)
        paying.plan(card, 5, amount=_THREE_HUNDRED)

        asked = paying.question(3)

        assert asked.balance.anchor_id == cash_anchor_facts(card.id)[-1].anchor_id
        assert asked.holds_paid


class TestTheAccountThatPays:
    """Checking opened with $700.00, and $300.00 sent from it to a card opened long before."""

    @pytest.mark.parametrize("had_left, reads", [(True, "700.00"), (False, "400.00")])
    def test_it_is_asked_though_the_card_asks_nothing(self, paying, had_left, reads):
        """Already out of the $700.00: $700.00.  Not yet: 700 - 300 = $400.00."""
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.plan(card, from_account=checking, amount=_THREE_HUNDRED)
        assert paying.question(3) is None
        assert paying.asks(3) == {"The Checking": None}
        paying.refuses(OpeningUnanswered, paying.pay, 3)

        paying.pay(3, (checking, had_left))

        assert paying.reads(checking, 3, 9) == [Decimal(reads)] * 2

    def test_it_is_asked_though_he_says_no_of_the_card(self, paying):
        """The card had not got it, and checking's $700.00 had already let it go.

        It had left checking by the day both opened, so it comes off the $800.00 from that day:
        800 - 300 = $500.00 owed.
        """
        card, checking = paying.card(), paying.open("Checking", "700.00")
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)
        no = paying.says(3, False)
        paying.refuses(OpeningUnanswered, paying.pay, 3, balance_answer=no)

        paying.pay(3, (checking, True), balance_answer=no)

        assert paying.reads(checking, 0, 9) == [Decimal("700.00")] * 2
        assert paying.reads(card, 0, 9) == [_OWES_500, _OWES_500]

    def test_the_card_keeps_the_payments_own_date(self, paying):
        """Dated day -1, and out of checking by day 0: $500.00 owed from day -1 (ruling#4906)."""
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)

        paying.pay(3, (checking, True))

        assert paying.reads(card, -2, -1, 0, 3) == [_OWES_800] + [_OWES_500] * 3

    def test_a_card_payment_with_no_date_comes_off_when_checking_let_it_go(self, paying):
        """No date of its own: 800 - 300 = $500.00 owed from day 0, not from the press."""
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.transfer = create_transfer(
            paying.seed_user, checking, card, paying.paychecks[2], amount=_THREE_HUNDRED,
        )
        db.session.commit()
        assert paying.transfer.due_date is None

        paying.pay(3, (checking, True))

        assert paying.reads(card, -1, 0, 3) == [_OWES_800, _OWES_500, _OWES_500]

    def test_both_had_it(self, paying):
        """Sent before either opened, so neither side has a day: $700.00, and $800.00 owed."""
        card, checking = paying.card(), paying.open("Checking", "700.00")
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)

        paying.pay(3, (checking, True), balance_answer=paying.says(3, True))

        assert (paying.given(checking), paying.given(card)) == (None, None)
        assert paying.reads(checking, 0, 3, 9) == [Decimal("700.00")] * 3
        assert paying.reads(card, 0, 3, 9) == [_OWES_800] * 3

    def test_a_yes_sent_by_its_opening_says_to_change_the_date(self, paying):
        """Planned for day 40, in the card's balance of day 20, and sent the day before.

        Nobody is asked about checking of a payment planned after it opened, so its date is
        what to put right.  Sent on day 1, it left the $700.00 checking opened with.
        """
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.type_balance(card, _OWES_800, 20)
        paying.plan(card, 40, from_account=checking, amount=_THREE_HUNDRED)
        assert paying.asks(20) == EMPTY_DICT

        with pytest.raises(ValidationError, match="Change its date to .* or earlier, and you"):
            paying.pay(20, balance_answer=paying.says(20, True))
        db.session.rollback()
        paying.pay(20, balance_answer=paying.says(20, True, 1))

        assert paying.reads(checking, 0, 1) == [Decimal("700.00"), Decimal("400.00")]

    def test_what_he_said_of_a_later_balance_is_kept(self, paying):
        """He had said it was not out of day 2's $700.00, so it was not out of the first.

        A payment answered before the first was asked about.  Its popup posts that No on every
        save, and day 2's $700.00 is still the one it was not out of.
        """
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.type_balance(checking, Decimal("700.00"), 2)
        paying.plan(card, from_account=checking, amount=_THREE_HUNDRED)
        paying.pay(3, (checking, False))
        later = cash_anchor_facts(checking.id)[-1].anchor_id
        money_writer.not_in_balance(transfer_sides(paying.transfer)[0].record.id, later)
        db.session.commit()
        assert paying.asks(3) == {"The Checking": False}

        paying.save(3, (checking, False))

        assert paying.on(checking).after_balance_id == later

    def test_checking_opened_long_before_is_asked_as_it_was(self, paying):
        """Weeks on it is the last balance typed for checking that is asked about, answered too."""
        card, checking = paying.card(), paying.open("Checking", "700.00")
        paying.type_balance(checking, Decimal("700.00"), 40)
        paying.type_balance(card, _OWES_800, 40)
        paying.plan(card, 40, from_account=checking, amount=_THREE_HUNDRED)
        paying.pay(40, balance_answer=paying.says(40, False))
        assert paying.asks(40) == EMPTY_DICT

        paying.save(40, balance_answer=replace(
            paying.question(40).answer(True),
            paying=paying_question(paying.transfer).answer(False),
        ))

        assert (paying.asks(40), paying_question(paying.transfer).already_out) == ({}, False)

    def test_an_opening_that_names_no_balance_says_to_cancel(self, paying):
        """Nothing can be recorded of it, so a day by it is refused as it always was."""
        card, checking = paying.card(), paying.open("Checking", "700.00")
        restate_opening_equity(db.session, checking, Decimal("700.00"))
        db.session.commit()
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)

        said = paying.refuses(
            AnswerRefused, paying.pay, 3, balance_answer=paying.says(3, True),
        )

        assert said.endswith("Cancel this payment instead.")


class _Followed(_Paying):
    """Checking opened with $700.00 on day 0, and $700.00 typed for it for day 2 as well.

    The $300.00 is sent to the card the day before, and is in the $800.00 typed for the card.
    """

    def __init__(self, *args):
        """Type both of checking's balances and the card's."""
        super().__init__(*args)
        self.visa, self.payer = self.card(-20), self.open("Checking", "700.00")
        self.type_balance(self.payer, Decimal("700.00"), 2)
        self.type_balance(self.visa, _OWES_800, 2)
        self.plan(self.visa, -1, from_account=self.payer, amount=_THREE_HUNDRED)

    @property
    def last(self):
        """The id of the $700.00 typed for day 2."""
        return cash_anchor_facts(self.payer.id)[-1].anchor_id

    @property
    def first(self):
        """The id of the $700.00 it was opened with."""
        return account_opening_fact(self.payer.id).balance_id

    def in_the_card(self, last=None, sent=-1):
        """What the popup posts for Yes about the card, and for day 2's $700.00 where asked."""
        said = None if last is None else BalanceAnswer(self.last, last)
        return replace(self.says(3, True, sent), paying=said)

    def unexplained(self):
        """What day 2's $700.00 is above what checking's records come to by then."""
        return left_unexplained(self.payer, self.day(9))


@pytest.fixture(name="followed")
def _followed(seed_user, seed_periods):
    """The example with a balance typed for checking since."""
    return _Followed(seed_user, seed_periods)


_OF_DAY_2 = pytest.mark.parametrize("last_had_let_go, on_day_1, unexplained", [
    (True, "400.00", "300.00"), (False, "700.00", "0.00"),
])


class TestABalanceTypedForCheckingSince:
    """Not out of the first $700.00: was it out of day 2's?

    Already out: it had gone since the first, so checking holds 700 - 300 = $400.00 on day 1,
    and the $700.00 typed for day 2 has $300.00 unexplained.  Not yet: checking holds $700.00 on
    day 1, the money counts from the day of the balance it was still in (event_model.md 4.2),
    and nothing is unexplained.  Either way it holds $400.00 from then on.
    """

    @_OF_DAY_2
    def test_a_no_asks_about_it(self, followed, last_had_let_go, on_day_1, unexplained):
        """Unanswered, the save is refused, naming day 2."""
        assert followed.asks(3) == {"The Checking": None}
        no = (followed.payer, False)
        said = followed.refuses(
            AnswerRefused, followed.pay, 3, no, balance_answer=followed.in_the_card(),
        )
        assert said == (
            "Nothing was saved. Say whether this payment was already out of the balance you "
            f"typed for The Checking for {followed.day(2):%b} {followed.day(2).day}."
        )

        followed.pay(3, no, balance_answer=followed.in_the_card(last_had_let_go))

        assert followed.reads(followed.payer, 1, 2, 9) == [
            Decimal(on_day_1), Decimal("400.00"), Decimal("400.00"),
        ]
        assert followed.unexplained() == Decimal(unexplained)
        assert followed.reads(followed.visa, 2, 9) == [_OWES_800] * 2

    def test_a_yes_leaves_nothing_to_ask(self, followed):
        """Gone from the first, it was gone from day 2's too: $700.00 on every day."""
        followed.pay(3, (followed.payer, True), balance_answer=followed.in_the_card())

        assert followed.reads(followed.payer, 0, 2, 9) == [Decimal("700.00")] * 3
        assert followed.unexplained() == Decimal("0.00")
        assert paying_question(followed.transfer) is None

    def test_what_is_said_of_it_beside_a_yes_is_not_kept(self, followed):
        """A page that asked both at once says "not yet" of day 2's: the Yes answers it."""
        followed.pay(3, (followed.payer, True), balance_answer=followed.in_the_card(False))

        kept = followed.on(followed.payer)
        assert (kept.in_balance_id, kept.after_balance_id) == (followed.first, None)

    def test_nor_beside_a_yes_as_a_bank_line_is_matched(self, followed):
        """Checking's line of day 2, a page saying Yes of the first and "not yet" of day 2's."""
        line = SideDay(followed.payer.id, an_observed_day(followed.day(2)))
        with followed.held(3):
            asks = line_asks(
                followed.transfer, BalanceContext.build(followed.transfer.user_id), line,
            )
            said = replace(asks.about.answer(True), paying=asks.paying.answer(False))
            settle_as_said(
                asks, said, line, submitted=None,
                opening_answers=(BalanceAnswer(followed.first, True),),
            )
        db.session.commit()

        kept = followed.on(followed.payer)
        assert (kept.in_balance_id, kept.after_balance_id) == (followed.first, None)
        assert followed.reads(followed.payer, 0, 2, 9) == [Decimal("700.00")] * 3

    @pytest.mark.parametrize("sent", [-1, 0])
    def test_nobody_has_said_anything_of_the_first(self, followed, sent):
        """The first is what the refusal asks about: day 2's follows it."""
        said = followed.refuses(
            OpeningUnanswered, followed.pay, 3, balance_answer=followed.in_the_card(sent=sent),
        )

        assert "you opened The Checking with" in said

    @_OF_DAY_2
    def test_a_no_he_gave_before_it_was_paid(
        self, followed, last_had_let_go, on_day_1, unexplained,
    ):
        """Kept since day 1, so Paid says nothing of it and still asks about day 2's."""
        followed.save(1, (followed.payer, False))
        assert "typed for The Checking" in followed.refuses(
            AnswerRefused, followed.pay, 3, balance_answer=followed.in_the_card(),
        )

        followed.pay(3, balance_answer=followed.in_the_card(last_had_let_go))

        assert followed.reads(followed.payer, 1, 9) == [Decimal(on_day_1), Decimal("400.00")]
        assert followed.unexplained() == Decimal(unexplained)

    def test_a_no_about_the_card_asks_nothing_more(self, followed):
        """The question of day 2's comes with a Yes about the card alone (ruling#6763)."""
        followed.pay(
            3, (followed.payer, False), balance_answer=followed.says(3, False),
        )

        assert followed.reads(followed.payer, 2, 3) == [Decimal("700.00"), Decimal("400.00")]

    def test_he_may_change_it_and_back(self, followed):
        """His No about the first stands while what he says of day 2's changes."""
        followed.pay(3, (followed.payer, False), balance_answer=followed.in_the_card(True))
        no = (followed.payer, False)
        read = []
        for had_let_go in (False, True):
            assert followed.asks(3) == {"The Checking": False}
            assert paying_question(followed.transfer).already_out is not had_let_go
            followed.save(3, no, balance_answer=followed.in_the_card(had_let_go))
            kept = followed.on(followed.payer)
            read.append((kept.after_balance_id, *followed.reads(followed.payer, 1, 9)))

        assert read == [
            (followed.last, Decimal("700.00"), Decimal("400.00")),
            (followed.first, Decimal("400.00"), Decimal("400.00")),
        ]

    def test_an_answer_about_a_balance_typed_over_since(self, followed):
        """$650.00 typed for day 3 in another tab: what he said was about day 2's."""
        said = followed.in_the_card(True)
        followed.type_balance(followed.payer, Decimal("650.00"), 3)

        assert "no longer the last one typed for The Checking" in followed.refuses(
            PageOutOfDate, followed.pay, 3, (followed.payer, False), balance_answer=said,
        )

    def test_moved_by_the_same_save_to_the_day_checking_opened(self, followed):
        """Planned for day 1 it was asked about day 2's alone, and moved to day 0 about both."""
        followed.plan(followed.visa, 1, from_account=followed.payer, amount=_THREE_HUNDRED)
        assert followed.asks(3) == EMPTY_DICT
        assert paying_question(followed.transfer).after is None
        moved = {"due_date": followed.day(0), "balance_answer": followed.in_the_card(False)}
        followed.refuses(OpeningUnanswered, followed.pay, 3, **moved)

        followed.pay(3, (followed.payer, True), **moved)

        kept = followed.on(followed.payer)
        assert (kept.in_balance_id, kept.after_balance_id) == (followed.first, None)


class TestTheWindowACardsBalanceOpens:
    """$500.00 owed is typed for a card on day 2, and he says the $300.00 is in it."""

    @staticmethod
    def _asked_of(paying, card, yes):
        """The payment as the window asks about it after *yes*."""
        with pytest.raises(PaymentsUnanswered) as asked:
            paying.type_for(card, "500.00", 2, said=yes)
        db.session.rollback()
        (payment,) = asked.value.payments
        return payment.yes

    @pytest.fixture(name="asking")
    def _asking(self, paying):
        """The accounts, the card and his Yes about it, sent the day before checking opened.

        The card was opened long before, and checking with $700.00 on day 0, with $700.00 typed
        for it for day 1.
        """
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.type_balance(checking, Decimal("700.00"), 1)
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)
        return paying, card, PaymentAnswer(
            f"{paying.transfer.version_id}-300.00", True, sent_on=paying.day(-1),
        )

    @pytest.mark.parametrize("answers, reads, unexplained", [
        ((True, None), ["700.00", "700.00", "700.00"], "0.00"),
        ((False, True), ["400.00", "400.00", "400.00"], "300.00"),
        ((False, False), ["700.00", "400.00", "400.00"], "0.00"),
    ])
    def test_it_asks_what_checking_opened_with_then_what_was_typed_since(
        self, asking, answers, reads, unexplained,
    ):
        """Already out of the first is out of both; not yet asks of day 1's.

        Out of day 1's and not the first: 700 - 300 = $400.00 from day 0, $300.00 under what was
        typed.  Out of neither: from day 1, whose $700.00 still held it.
        """
        (paying, card, yes), (had_left, last_had_let_go) = asking, answers
        checking = paying.transfer.from_account
        first = paying.refuses(PaymentsUnanswered, paying.type_for, card, "500.00", 2, said=yes)
        assert first == (
            "Nothing was saved. Say whether this payment was already out of the $700.00 you "
            "opened The Checking with on Jan 30."
        )
        asks = self._asked_of(paying, card, yes)
        assert [
            (one.account_name, one.typed, one.balance.observed_on.civil)
            for one in (asks.opening, asks.paying)
        ] == [("The Checking", Decimal("700.00"), paying.day(on)) for on in (0, 1)]
        said = replace(yes, opening=asks.opening.answer(had_left))
        if last_had_let_go is not None:
            assert "typed for The Checking for Jan 31." in paying.refuses(
                PaymentsUnanswered, paying.type_for, card, "500.00", 2, said=said,
            )
            said = replace(said, paying=asks.paying.answer(last_had_let_go))

        assert paying.type_for(card, "500.00", 2, said=said) is AnchorTrueUpOutcome.COMMITTED

        assert paying.reads(checking, 0, 1, 9) == [Decimal(figure) for figure in reads]
        assert left_unexplained(checking, paying.day(9)) == Decimal(unexplained)
        assert paying.reads(card, 2, 9) == [_OWES_500] * 2
        assert paying.transfer.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert paying.type_for(card, "500.00", 2, said=said) is AnchorTrueUpOutcome.UNCHANGED

    def test_no_balance_typed_since_it_opened(self, paying):
        """Not out of the $700.00: 700 - 300 = $400.00, and the same save again changes nothing."""
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)
        yes = PaymentAnswer(
            f"{paying.transfer.version_id}-300.00", True, sent_on=paying.day(-1),
        )
        asks = self._asked_of(paying, card, yes)
        assert asks.paying is None
        said = {had: replace(yes, opening=asks.opening.answer(had)) for had in (True, False)}

        assert paying.type_for(card, "500.00", 2, said=said[False]) is (
            AnchorTrueUpOutcome.COMMITTED
        )

        assert paying.reads(checking, 9) == [Decimal("400.00")]
        assert paying.type_for(card, "500.00", 2, said=said[False]) is (
            AnchorTrueUpOutcome.UNCHANGED
        )
        assert "changed since" in paying.refuses(
            PaymentsUnanswered, paying.type_for, card, "500.00", 2, said=said[True],
        )

    def test_an_answer_about_what_it_was_opened_with_before(self, asking):
        """What checking was opened with has been typed again since the window asked."""
        paying, card, yes = asking
        before = self._asked_of(paying, card, yes).opening.answer(True)
        paying.retype(paying.transfer.from_account, "650.00")

        assert "What the account was opened with has changed since it asked." in paying.refuses(
            PaymentsUnanswered, paying.type_for, card, "500.00", 2,
            said=replace(yes, opening=before),
        )

    def test_the_same_save_again_saying_otherwise(self, asking):
        """Each of the three answers stored is told from the other two."""
        paying, card, yes = asking
        asks = self._asked_of(paying, card, yes)
        three = [
            replace(yes, opening=asks.opening.answer(had), paying=last) for had, last in (
                (True, None),
                (False, asks.paying.answer(True)),
                (False, asks.paying.answer(False)),
            )
        ]
        assert paying.type_for(card, "500.00", 2, said=three[1]) is AnchorTrueUpOutcome.COMMITTED

        for other in (three[0], three[2]):
            assert "changed since" in paying.refuses(
                PaymentsUnanswered, paying.type_for, card, "500.00", 2, said=other,
            )

    def test_sent_after_checking_opened_asks_of_the_last_alone(self, asking):
        """Sent on day 1, it was in the $700.00 of day 0: day 1's had not let it go."""
        paying, card, yes = asking
        checking = paying.transfer.from_account
        asks = self._asked_of(paying, card, yes)
        sent = replace(yes, sent_on=paying.day(1))
        assert "typed for The Checking for Jan 31." in paying.refuses(
            PaymentsUnanswered, paying.type_for, card, "500.00", 2, said=sent,
        )

        paying.type_for(card, "500.00", 2, said=replace(sent, paying=asks.paying.answer(False)))

        assert left_unexplained(checking, paying.day(9)) == Decimal("0.00")
        assert paying.reads(checking, 0, 9) == [Decimal("700.00"), Decimal("400.00")]
