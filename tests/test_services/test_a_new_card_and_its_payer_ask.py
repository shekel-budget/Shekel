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
from app.exceptions import ValidationError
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
from tests._events import HowKnown, event_of, side_on
from tests._test_helpers import (
    an_observed_day,
    create_transfer,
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
        assert paying.asks(20) == {}

        with pytest.raises(ValidationError, match="Change its date to .* or earlier, and you"):
            paying.pay(20, balance_answer=paying.says(20, True))
        db.session.rollback()
        paying.pay(20, balance_answer=paying.says(20, True, 1))

        assert paying.reads(checking, 0, 1) == [Decimal("700.00"), Decimal("400.00")]

    def test_one_question_for_one_account(self, paying):
        """A balance typed for checking since is not asked about beside the one it opened with."""
        card, checking = paying.card(), paying.open("Checking", "700.00")
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)
        paying.type_balance(checking, Decimal("700.00"), 2)

        assert paying.asks(3) == {"The Checking": None}
        assert paying_question(paying.transfer) is None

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
        assert paying.asks(40) == {}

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


class TestTheWindowACardsBalanceOpens:
    """$500.00 owed is typed for a card on day 2, and he says the $300.00 is in it."""

    @pytest.mark.parametrize("had_left, reads", [(True, "700.00"), (False, "400.00")])
    def test_its_one_question_is_about_what_checking_opened_with(
        self, paying, had_left, reads,
    ):
        """Sent the day before checking opened at $700.00: already out of it, or not yet.

        Not about the $700.00 typed for checking on day 1.
        """
        card, checking = paying.card(-20), paying.open("Checking", "700.00")
        paying.type_balance(checking, Decimal("700.00"), 1)
        paying.plan(card, -1, from_account=checking, amount=_THREE_HUNDRED)
        yes = PaymentAnswer(
            f"{paying.transfer.version_id}-300.00", True, sent_on=paying.day(-1),
        )

        refused = paying.refuses(PaymentsUnanswered, paying.type_for, card, "500.00", 2, said=yes)
        assert refused == (
            "Nothing was saved. Say whether this payment was already out of the balance you "
            "typed for The Checking for Jan 30."
        )
        with pytest.raises(PaymentsUnanswered) as asked:
            paying.type_for(card, "500.00", 2, said=yes)
        db.session.rollback()
        (payment,) = asked.value.payments
        assert (payment.yes.paying.account_name, payment.yes.paying.typed) == (
            "The Checking", Decimal("700.00"),
        )

        typed = paying.type_for(card, "500.00", 2, said=replace(
            yes, paying=payment.yes.paying.answer(had_left),
        ))

        assert typed is AnchorTrueUpOutcome.COMMITTED
        assert paying.reads(checking, 0, 9)[1] == Decimal(reads)
        assert paying.reads(card, 2, 9) == [_OWES_500] * 2
        assert paying.transfer.status_id == ref_cache.status_id(StatusEnum.DONE)
