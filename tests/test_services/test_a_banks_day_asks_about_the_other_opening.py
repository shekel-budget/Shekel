"""A bank's day asks what each of a transfer's accounts was opened with (step#7251).

**The example**, made up.  Savings is opened with $1,000.00, and $200.00 goes to it from checking,
whose bank shows it leaving the next day.  Already in the $1,000.00: savings reads $1,000.00.  Not
in it: 1,000 + 200 = $1,200.00.  Checking's bank cannot say which, nor can savings' own, whose line
can post, and whose list can first show it, days after the $1,000.00 had it.

**The failing control** is the tree before the piece.  A line of the next day matched to the
transfer, made one by the Transfer button, or ticked on checking's list was saved with nothing
asked, and savings read $1,200.00 whichever it was.  A line of the day savings opened was refused.

What Paid asks is graded in :mod:`tests.test_services.test_an_opening_asks`, and a payment into a
card in :mod:`tests.test_services.test_a_new_card_and_its_payer_ask`.
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger, reconcile_service
from app.services.balance_at import BalanceContext
from app.services.cash_anchor_service import apply_anchor_true_up
from app.services.cash_ledger import account_opening_fact
from app.services.money_writer import HandEdit
from app.services.pay_calendar import calendar_for
from app.services.statement_match import (
    CardPicks,
    Consent,
    MatchAsk,
    MatchReach,
    ReviewedBatch,
    ReviewScope,
    TransferCreation,
    accept_match,
    apply_reviewed,
    make_transfer_from_line,
    opened_match,
    reconcile_page,
    review_set,
    transfer_question,
)
from app.services.transfer_service import (
    BalanceAnswer,
    OpeningUnanswered,
    SideDay,
)
from app.utils.balance_predicates import is_projected
from tests._empty import EMPTY_DICT
from tests._events import (
    BankDay, HowKnown, event_of, match_on, matches, side_on, unmatched,
)
from tests._match_submission import a_submission
from tests._settle_days import as_paid_before_it_asked
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import an_entered_day
from tests.test_services.test_an_opening_asks import _Asked

_THOUSAND, _WITH_IT = Decimal("1000.00"), Decimal("1200.00")

#: What each answer leaves savings at: it had the money, or it came on top.
_ANSWERS = pytest.mark.parametrize("had_it, reads", [(True, _THOUSAND), (False, _WITH_IT)])


def _each(said):
    """What a page posts of a transfer: one answer, or one for each account it asked about."""
    return said if isinstance(said, tuple) else (said,)


class _AtTheBank(_Asked):
    """$200.00 from checking to savings, as checking's bank shows it."""

    def line(self, after, *, account=None, amount="-200.00", ordinal=0, sent=None):
        """A line of *account*'s statement, checking's if no other, posted that many days on.

        *sent* is the day the bank says the money was sent, where it says one.
        """
        line = a_bank_line(
            self.seed_user, an_import(self.seed_user, account), amount=amount,
            posted_on=self.day(after), description="ONLINE TRANSFER", sequence_in_group=ordinal,
            transaction_on=None if sent is None else self.day(sent),
        )
        db.session.commit()
        return line

    def scope(self, account=None):
        """The pass over *account*'s statement, checking's if no other, as it stands."""
        return ReviewScope.build(
            BalanceContext.build(self.seed_user["user"].id), (account or self.checking).id,
        )

    def card(self, after):
        """Open a card owing $1,000.00 that many days on."""
        opened_on, self.opened_on = self.opened_on, self.day(after)
        card = self.open("Credit Card", "-1000.00")
        self.opened_on = opened_on
        return card

    def said(self, account, had_it):
        """An answer about what *account* was opened with, or ``None`` where nothing is said."""
        if had_it is None:
            return None
        return BalanceAnswer(account_opening_fact(account.id).balance_id, had_it)

    def submitted(self, line, *, account=None, said=None, of_the_card=None):
        """What the page posts for *line* ticked against the transfer, with what he said."""
        return replace(
            a_submission(self.scope(account), line=line, transfers=(self.transfer,)),
            openings={} if said is None else {self.transfer.id: _each(said)},
            answers={} if of_the_card is None else {self.transfer.id: of_the_card},
        )

    def match(self, line, *, account=None, **said):
        """Match *line* to the transfer."""
        accept_match(
            self.submitted(line, account=account, **said), self.scope(account),
            filed_at_import=False,
        )
        db.session.commit()

    def pane(self, line, *, said=None):
        """His items *line* could be, the transfer ticked among them."""
        scope = self.scope()
        review = review_set(scope)
        return opened_match(scope, review, MatchAsk(
            subject=review.card_subject(line.id), submitted=self.submitted(line, said=said),
            query="", reach=MatchReach.EVERY_ROW, picks=CardPicks(),
        ))

    def has_a_yes(self, line):
        """Whether the page suggests the transfer for *line* with a Yes of one press."""
        [drawn] = [
            one for one in reconcile_page(self.scope(), None).waiting.lines
            if one.line.line_id == line.id
        ]
        return not drawn.suggested.asks

    def pressed(self, line, other, *, said=None):
        """Press Transfer on *line*, naming *other*."""
        scope = self.scope()
        made = make_transfer_from_line(
            TransferCreation(line.id, other.id, opening_answer=said), scope, review_set(scope),
        )
        db.session.commit()
        return made

    def types(self, after, account):
        """Type *account*'s balance for a day, which opens its list."""
        apply_anchor_true_up(
            account=account, new_balance=Decimal("500.00"), observed_on=self.day(after),
        )
        db.session.commit()

    def tick(self, *, account=None, said=None):
        """Tick the transfer on *account*'s list as it stands, checking's if no other."""
        reconcile_service.record_reconciliation(
            self.statement(account),
            reconcile_service.Ticks(
                entry_ids=set(), transaction_ids=set(), corrections={},
                transfer_ids={self.transfer.id}, transfer_corrections={}, shown={},
            ),
            opening_answers={} if said is None else {self.transfer.id: _each(said)},
        )
        db.session.commit()

    def statement(self, account=None):
        """*account*'s last typed balance, as its list is drawn from, checking's if no other."""
        account = account or self.checking
        return reconcile_service.Statement(
            calendar_for(self.seed_user["user"].id), account.id,
            cash_ledger.governing_anchor(account.id), self.seed_user["scenario"].id,
        )

    def asked_on_the_list(self, account=None):
        """The accounts *account*'s list asks about beside the transfer, ``None`` for no row."""
        offered = reconcile_service.outstanding_set(
            self.statement(account), BalanceContext.build(self.transfer.user_id),
        )
        return next((
            [question.account.name for question in group.settle.opening_questions]
            for group in offered.groups
            if group.settle is not None and group.settle.key[0] == self.transfer.id
        ), None)

    @property
    def is_unpaid(self):
        """Whether the transfer stands as it was planned, its records and match unwritten."""
        db.session.expire_all()
        return is_projected(self.transfer) and not matches()


@pytest.fixture(name="bank")
def _bank(seed_user, seed_periods):
    """An owner whose paychecks began before savings opens."""
    return _AtTheBank(seed_user, seed_periods)


class TestALineMatchedToTheTransfer:
    """Checking's line, and the transfer planned for the day savings opened."""

    @_ANSWERS
    @pytest.mark.parametrize("posted", [-1, 0, 1, 9])
    def test_what_he_says_is_what_savings_reads(self, bank, posted, had_it, reads):
        """By the day savings opened or after it: $1,000.00, or $200.00 more from then on."""
        savings = bank.open()
        bank.plan(savings)

        bank.match(bank.line(posted), said=bank.said(savings, had_it))

        assert bank.reads(savings, 9, 20) == [reads, reads]
        assert side_on(event_of(bank.transfer), bank.checking).bank_day.day == bank.day(posted)

    @pytest.mark.parametrize("posted", [0, 1])
    def test_unanswered_it_waits(self, bank, posted):
        """Savings read $1,200.00 with nothing asked, or the line was refused outright."""
        bank.plan(bank.open())
        line = bank.line(posted)

        with pytest.raises(ValidationError) as refused:
            bank.match(line)
        db.session.rollback()

        assert str(refused.value) == (
            "Say whether this money was already in the $1,000.00 you opened The Savings with on "
            f"{bank.day(0):%b} {bank.day(0).day}. Nothing was changed."
        )
        assert bank.is_unpaid

    def test_an_answer_about_what_it_no_longer_starts_from(self, bank):
        """The opening was typed again since the page was drawn."""
        savings = bank.open()
        bank.plan(savings)
        line, drawn = bank.line(1), bank.said(savings, True)
        bank.retype(savings, "900.00")

        with pytest.raises(ValidationError, match="what The Savings was opened with has changed"):
            bank.match(line, said=drawn)
        db.session.rollback()

        assert bank.is_unpaid

    @pytest.mark.parametrize("posted, refused", [(0, True), (1, False)])
    def test_one_planned_after_it_opened(self, bank, posted, refused):
        """Nobody is asked (ruling#7410): on top from day 1, and by day 0 its date is wrong."""
        savings = bank.open()
        bank.plan(savings, 1)
        line = bank.line(posted)

        if refused:
            with pytest.raises(ValidationError, match="Change its date to .* or earlier, and"):
                bank.match(line)
            db.session.rollback()
            assert bank.is_unpaid
        else:
            bank.match(line)
            assert bank.reads(savings, 0, 1) == [_THOUSAND, _WITH_IT]

    @_ANSWERS
    @pytest.mark.parametrize("posted", [1, 9])
    def test_savings_own_line_asks_too(self, bank, posted, had_it, reads):
        """However late it posts.  Not in the $1,000.00, it counts from the bank's own day."""
        savings = bank.open()
        bank.plan(savings)
        line = bank.line(posted, account=savings, amount="200.00")

        with pytest.raises(ValidationError, match="already in the .1,000.00 you opened The Sav"):
            bank.match(line, account=savings)
        db.session.rollback()
        assert bank.is_unpaid
        bank.match(line, account=savings, said=bank.said(savings, had_it))

        assert bank.reads(savings, posted - 1, posted, 20) == [_THOUSAND, reads, reads]
        assert side_on(event_of(bank.transfer), savings).bank_day.day == bank.day(posted)

    def test_planned_later_its_own_line_leaves_him_free_to_say_yes(self, bank):
        """Nobody is asked (ruling#7410); its page says it counts on top, for him to change."""
        savings = bank.open()
        bank.plan(savings, 1)
        bank.match(bank.line(2, account=savings, amount="200.00"), account=savings)
        assert bank.asks(3) == EMPTY_DICT
        assert bank.on_its_page(3, is_asked=False) == {"The Savings": None}
        assert bank.reads(savings, 1, 2) == [_THOUSAND, _WITH_IT]

        bank.save(3, (savings, True))

        assert bank.reads(savings, 1, 2) == [_THOUSAND, _THOUSAND]

    @pytest.mark.parametrize("left, holds", [(True, _THOUSAND), (False, Decimal("800.00"))])
    @_ANSWERS
    def test_two_accounts_opened_that_day(self, bank, left, holds, had_it, reads):
        """Each is asked about by the one line, and each answers for itself: 1,000 - 200."""
        savings, holiday = bank.open(), bank.open("Checking")
        bank.plan(savings, from_account=holiday)
        line = bank.line(2, account=holiday)
        about = bank.said(holiday, left), bank.said(savings, had_it)

        for one in about:
            with pytest.raises(ValidationError, match="Say whether this money was already"):
                bank.match(line, account=holiday, said=one)
            db.session.rollback()
        bank.match(line, account=holiday, said=about)

        assert (bank.reads(holiday, 9), bank.reads(savings, 9)) == ([holds], [reads])

    def test_the_account_it_leaves_is_asked_about_by_the_others_line(self, bank):
        """Savings opened with $1,000.00 after $200.00 had left it, or before.

        Checking names no balance it was opened with, so its own line asks nothing of it.
        """
        savings = bank.open()
        bank.plan(bank.checking, from_account=savings)
        line = bank.line(1, amount="200.00")

        with pytest.raises(ValidationError, match="already out of the .1,000.00 you opened The"):
            bank.match(line)
        db.session.rollback()
        bank.match(line, said=bank.said(savings, True))

        assert bank.reads(savings, 9) == [_THOUSAND]

    def test_of_two_lines_pressed_together_one_waits(self, bank):
        """The line that lacks an answer is refused alone; the other is recorded."""
        savings = bank.open()
        bank.plan(savings)
        first, waiting = bank.transfer, bank.line(1)
        bank.plan(savings, 28)
        other = bank.line(2, ordinal=1)
        scope = bank.scope()

        outcome = apply_reviewed(ReviewedBatch(
            matches=(
                a_submission(scope, line=waiting, transfers=(first,)),
                a_submission(scope, line=other, transfers=(bank.transfer,)),
            ),
            creations=(), incomes=(), transfers=(), skips=(), consent=Consent.TICKED,
        ), scope)
        db.session.commit()

        assert [len(outcome.applied), len(outcome.refused)] == [1, 1]
        assert (is_projected(first), is_projected(bank.transfer)) == (True, False)

    def test_the_page_draws_it_and_offers_no_yes_of_one_press(self, bank):
        """The same question the match waits for, chosen once it has been answered.

        An answer about what the account no longer starts from is none.
        """
        savings = bank.open()
        bank.plan(savings)
        line, old = bank.line(1), bank.said(savings, True)
        bank.retype(savings, "900.00")

        for said, chosen in ((None, None), (old, None), (bank.said(savings, False), False)):
            pane = bank.pane(line, said=said)
            assert [
                (ask.question.account.name, ask.chosen) for ask in pane.openings_asked
            ] == [("The Savings", chosen)]
            assert pane.owes_an_answer is (chosen is None)
        assert not bank.has_a_yes(line)

    def test_one_nothing_is_asked_of_keeps_its_yes(self, bank):
        """Planned for the day after savings opened, and matched to a line of that day."""
        bank.plan(bank.open(), 1)

        assert bank.has_a_yes(bank.line(1))


class TestTheCardsOwnLine:
    """$200.00 to a card from savings, opened with $1,000.00, as the card's bank shows it."""

    def test_it_asks_about_the_account_that_paid(self, bank):
        """Posted two days after savings opened, and sent the day it did."""
        savings = bank.open()
        card = bank.card(-5)
        bank.plan(card, from_account=savings)
        line = bank.line(2, account=card, amount="200.00", sent=0)

        with pytest.raises(ValidationError, match="already out of the .1,000.00 you opened The"):
            bank.match(line, account=card)
        db.session.rollback()
        bank.match(line, account=card, said=bank.said(savings, True))

        assert bank.reads(savings, 9) == [_THOUSAND]

    def test_planned_later_it_counts_from_the_day_it_posted(self, bank):
        """Nobody is asked, whatever day it was sent (ruling#7410): 1,000 - 200 from day 2."""
        savings = bank.open()
        card = bank.card(-5)
        bank.plan(card, 1, from_account=savings)

        bank.match(bank.line(2, account=card, amount="200.00", sent=0), account=card)

        assert bank.reads(savings, 1, 2) == [_THOUSAND, Decimal("800.00")]

    @pytest.mark.parametrize("already_out, left", [
        (True, _THOUSAND), (False, Decimal("800.00")),
    ])
    def test_a_yes_about_the_card_asks_nothing_more_of_savings(self, bank, already_out, left):
        """$800.00 typed for the card the day the payment was sent, which had it.

        Savings is asked about its opening, and then not about its last typed balance, which is
        that one.  Out of the $1,000.00 already it reads $1,000.00; not yet, 1,000 - 200 =
        $800.00; and the card owes the $800.00 typed either way.
        """
        savings = bank.open()
        card = bank.card(-5)
        with bank.held(1):
            apply_anchor_true_up(
                account=card, new_balance=Decimal("-800.00"), observed_on=bank.day(1),
            )
        bank.plan(card, from_account=savings)
        line = bank.line(3, account=card, amount="200.00", sent=1)

        bank.match(
            line, account=card, said=bank.said(savings, already_out),
            of_the_card=BalanceAnswer(cash_ledger.governing_anchor(card.id).anchor_id, True),
        )

        assert bank.reads(savings, 9) == [left]
        assert bank.reads(card, 9) == [Decimal("-800.00")]


class TestATransferAlreadyPaid:
    """Marked Paid before the app asked, or planned after savings opened."""

    @_ANSWERS
    def test_a_line_matched_to_it_asks(self, bank, had_it, reads):
        """Its savings side has no day of its own, so checking's line dates it."""
        savings = bank.open()
        bank.plan(savings)
        bank.pay(20, (savings, False), side_days=(
            SideDay(bank.checking.id, an_entered_day(bank.day(2))),
        ))
        as_paid_before_it_asked(bank.transfer, savings)
        db.session.commit()
        line = bank.line(1)

        with pytest.raises(ValidationError, match="Nothing was changed"):
            bank.match(line)
        db.session.rollback()
        assert not matches()
        bank.match(line, said=bank.said(savings, had_it))

        assert bank.reads(savings, 9) == [reads]

    def test_a_day_typed_for_checking_asks(self, bank):
        """Paid with nobody asked, then dated the day savings opened."""
        savings = bank.open()
        bank.plan(savings)
        bank.pay(20, (savings, False))
        as_paid_before_it_asked(bank.transfer, savings)
        db.session.commit()
        left = (SideDay(bank.checking.id, an_entered_day(bank.day(0))),)

        with pytest.raises(OpeningUnanswered) as refused:
            bank.save(21, side_days=left)
        db.session.rollback()

        assert refused.value.facts.startswith("Nothing was saved. Say whether this money was ")
        assert [one.account.name for one in refused.value.questions] == ["The Savings"]
        bank.save(21, (savings, True), side_days=left)
        assert bank.reads(savings, 20) == [_THOUSAND]

    def test_planned_later_it_is_undone_first(self, bank):
        """A paid transfer's date is text on its page, so Undo comes before the change."""
        savings = bank.open()
        bank.plan(savings, 1)
        bank.pay(20)

        with pytest.raises(ValidationError, match=r"\. Undo it, change its date to .* or ear"):
            bank.save(21, side_days=(
                SideDay(bank.checking.id, an_entered_day(bank.day(0))),
            ))
        db.session.rollback()

        assert bank.reads(savings, 19, 20) == [_THOUSAND, _WITH_IT]

    def test_a_save_that_gives_no_day_asks_nothing(self, bank):
        """A note is saved on one nobody has answered for."""
        savings = bank.open()
        bank.plan(savings)
        bank.pay(3, (savings, False))
        as_paid_before_it_asked(bank.transfer, savings)
        db.session.commit()

        bank.save(3, notes="moved for the car")

        assert bank.transfer.notes == "moved for the car"


class TestOneTheButtonMadeFromSavingsLine:
    """Savings' line of day 1 made a transfer dated day 1, which nobody is asked about."""

    @_ANSWERS
    def test_the_earlier_line_of_checking_moves_it_and_asks(self, bank, had_it, reads):
        """Dated day 0 by it (ruling#5260), as where checking's line was pressed first."""
        savings = bank.open()
        line = bank.line(1, account=savings, amount="200.00")
        scope = bank.scope(savings)
        made = make_transfer_from_line(
            TransferCreation(line.id, bank.checking.id), scope, review_set(scope),
        )
        db.session.commit()
        bank.transfer = db.session.get(Transfer, made.transfer_id)
        left = bank.line(0)
        assert [ask.chosen for ask in bank.pane(left).openings_asked] == [None]

        with pytest.raises(ValidationError, match="already in the .1,000.00 you opened The Sav"):
            bank.match(left)
        db.session.rollback()
        bank.match(left, said=bank.said(savings, had_it))

        assert bank.transfer.due_date == bank.day(0)
        assert bank.reads(savings, 9) == [reads]


class TestTheTransferButton:
    """Checking's line made the transfer the books lack."""

    @_ANSWERS
    @pytest.mark.parametrize("posted", [-1, 0])
    def test_what_he_says_is_what_savings_reads(self, bank, posted, had_it, reads):
        """A line of the day savings opened, or before it, was refused."""
        savings = bank.open()

        bank.pressed(bank.line(posted), savings, said=bank.said(savings, had_it))

        assert bank.reads(savings, 9) == [reads]

    @pytest.mark.parametrize("had_it", [True, False])
    def test_undone_it_goes_whatever_he_said(self, bank, had_it):
        """The press made the transfer and asked, so its undo takes both back (step#7253).

        Savings is the $1,000.00 it opened with, and checking what it was before the press.
        """
        savings, line = bank.open(), bank.line(0)
        before = bank.reads(bank.checking, 9)

        bank.pressed(line, savings, said=bank.said(savings, had_it))
        assert bank.reads(bank.checking, 9) == [before[0] - Decimal("200.00")]
        undone = unmatched(match_on(line.id))
        db.session.commit()

        assert [item.name for item in undone.removed] == ["Transfer to The Savings"]
        assert db.session.query(Transfer).count() == 0
        assert (bank.reads(savings, 9), bank.reads(bank.checking, 9)) == ([_THOUSAND], before)

    def test_kept_as_his_it_left_checking_on_the_day_shown(self, bank):
        """Checking's line of day 5; savings had it, he then says on its page; it is undone.

        The opening had the money by day 0, and that says nothing of when it left checking
        (step#7251): it left on day 5, on his word now that the line is gone.
        """
        savings, line = bank.open(), bank.line(5)
        bank.pressed(line, savings)
        (bank.transfer,) = db.session.query(Transfer).all()
        with HandEdit.before(bank.transfer):
            bank.save(5, (savings, True))
        before = bank.reads(bank.checking, 1, 4, 5, 9)
        assert before[1] - before[2] == Decimal("200.00")

        unmatched(match_on(line.id))
        db.session.commit()

        assert bank.reads(bank.checking, 1, 4, 5, 9) == before
        assert bank.reads(savings, 0, 9) == [_THOUSAND, _THOUSAND]
        assert side_on(event_of(bank.transfer), bank.checking).bank_day == BankDay(
            bank.day(5), HowKnown.OWNER,
        )

    @pytest.mark.parametrize("posted", [-1, 0])
    def test_unanswered_it_makes_nothing(self, bank, posted):
        """And the pane asks what the press waits for."""
        savings = bank.open()
        line, scope = bank.line(posted), bank.scope()
        review = review_set(scope)

        drawn = transfer_question(
            scope, review, review.card_subject(line.id).line, savings.id,
        )
        with pytest.raises(ValidationError, match="Say whether .* Nothing was changed"):
            bank.pressed(line, savings)
        db.session.rollback()

        assert (drawn.opening.account.name, drawn.opening_chosen) == ("The Savings", None)
        assert not matches()

    @pytest.mark.parametrize("retyped, chosen", [(False, True), (True, None)])
    def test_a_pane_that_came_back_has_his_answer_chosen(self, bank, retyped, chosen):
        """Pressed with something else wrong, unless savings starts from another figure since."""
        savings = bank.open()
        said = bank.said(savings, True)
        if retyped:
            bank.retype(savings, "900.00")
        line, scope = bank.line(0), bank.scope()
        review = review_set(scope)

        drawn = transfer_question(
            scope, review, review.card_subject(line.id).line, savings.id,
            TransferCreation(line.id, savings.id, opening_answer=said),
        )

        assert drawn.opening_chosen is chosen

    def test_a_line_of_the_next_day_asks_nothing(self, bank):
        """Its transfer is planned for that day, after savings opened, and counts on top."""
        savings = bank.open()

        bank.pressed(bank.line(1), savings)

        assert bank.reads(savings, 0, 1) == [_THOUSAND, _WITH_IT]

    @pytest.mark.parametrize("kind, figure", [
        ("Credit Card", "-800.00"), ("Auto Loan", "-5000.00"),
    ])
    def test_a_card_or_a_loan_by_its_opening_is_refused(self, bank, kind, figure):
        """Neither is asked about here, so its books must reach the line."""
        account = bank.open(kind, figure)

        with pytest.raises(ValidationError, match="is already inside what they open with"):
            bank.pressed(bank.line(0), account)


class TestATickOnTheListOfChecking:
    """The transfer ticked in a balance typed for checking two days after savings opened."""

    @_ANSWERS
    def test_what_he_says_is_what_savings_reads(self, bank, had_it, reads):
        """The list's day is checking's, so it cannot answer for savings."""
        savings = bank.open()
        bank.plan(savings)

        bank.types(2, bank.checking)

        bank.tick(said=bank.said(savings, had_it))

        assert bank.reads(savings, 9) == [reads]

    def test_unanswered_the_save_is_refused(self, bank):
        """Naming the payment, since every tick waits with it; the list draws the question."""
        bank.plan(bank.open())
        bank.types(2, bank.checking)

        with pytest.raises(ValidationError) as refused:
            bank.tick()
        db.session.rollback()

        assert str(refused.value).endswith(
            f"Nothing was saved. The payment is {bank.transfer.name}."
        )
        assert bank.is_unpaid

    def test_the_list_draws_it(self, bank):
        """On the transfer's own row."""
        bank.plan(bank.open())
        bank.types(2, bank.checking)

        assert bank.asked_on_the_list() == ["The Savings"]


class TestATickOnTheAccountsOwnList:
    """The transfer ticked in a balance typed for savings itself, three days after it opened.

    Before, nothing was asked: $1,200.00 whichever it was, or $800.00 for money that left.
    """

    @_ANSWERS
    def test_what_he_says_is_what_savings_reads(self, bank, had_it, reads):
        """The list says the bank had it by day 3, and only he knows whether by day 0 as well."""
        savings = bank.open()
        bank.plan(savings)
        bank.types(3, savings)
        assert bank.asked_on_the_list(savings) == ["The Savings"]

        with pytest.raises(ValidationError, match="already in the .1,000.00 you opened The Sav"):
            bank.tick(account=savings)
        db.session.rollback()
        assert bank.is_unpaid
        bank.tick(account=savings, said=bank.said(savings, had_it))

        assert bank.reads(savings, 0, 3, 20) == [_THOUSAND, reads, reads]

    @pytest.mark.parametrize("was_out, reads", [(True, _THOUSAND), (False, Decimal("800.00"))])
    def test_money_that_left_it(self, bank, was_out, reads):
        """1,000 - 200 = $800.00 where the $1,000.00 still held it."""
        savings = bank.open()
        bank.plan(bank.checking, from_account=savings)
        bank.types(3, savings)

        bank.tick(account=savings, said=bank.said(savings, was_out))

        assert bank.reads(savings, 0, 3) == [_THOUSAND, reads]

    @pytest.mark.parametrize("had_it", [True, False])
    def test_which_balance_it_names(self, bank, had_it):
        """In the $1,000.00, or after it and in the balance the list is of, on that list's day."""
        savings = bank.open()
        opened_with = account_opening_fact(savings.id).balance_id
        bank.plan(savings)
        bank.types(3, savings)

        bank.tick(account=savings, said=bank.said(savings, had_it))

        side = side_on(event_of(bank.transfer), savings)
        if had_it:
            assert (side.in_balance_id, side.after_balance_id) == (opened_with, None)
            assert side.bank_day.known is HowKnown.WORKED_OUT
        else:
            assert (side.in_balance_id, side.after_balance_id) == (
                cash_ledger.governing_anchor(savings.id).anchor_id, opened_with,
            )
            assert side.bank_day == BankDay(bank.day(3), HowKnown.BALANCE)

    def test_one_ticked_before_it_asked_is_asked_on_its_own_page(self, bank):
        """That day 3's balance had it says nothing of the $1,000.00."""
        savings = bank.open()
        bank.plan(savings)
        bank.types(3, savings)
        bank.tick(account=savings, said=bank.said(savings, False))
        as_paid_before_it_asked(bank.transfer, savings)
        db.session.commit()

        assert bank.asks(4) == {"The Savings": None}

    @_ANSWERS
    def test_on_the_list_of_what_it_was_opened_with(self, bank, had_it, reads):
        """No balance typed since.  The tick was offered and then refused, whatever he did."""
        savings = bank.open()
        bank.plan(savings)
        assert bank.asked_on_the_list(savings) == ["The Savings"]

        with bank.held(2):
            bank.tick(account=savings, said=bank.said(savings, had_it))

        assert bank.reads(savings, 0, 2) == [_THOUSAND, reads]

    @pytest.mark.parametrize("leaves", [True, False])
    def test_one_he_said_was_not_in_it_is_not_on_that_list(self, bank, leaves):
        """He said No before it was Paid, so the list of the $1,000.00 does not offer it."""
        savings = bank.open()
        bank.plan(*((bank.checking,) if leaves else (savings,)), **(
            {"from_account": savings} if leaves else {}
        ))
        bank.save(0, (savings, False))

        assert bank.asked_on_the_list(savings) is None

    def test_two_accounts_opened_that_day(self, bank):
        """Its own opening and the other's, the account the money leaves first."""
        savings, holiday = bank.open(), bank.open("Checking")
        bank.plan(savings, from_account=holiday)
        bank.types(3, savings)
        assert bank.asked_on_the_list(savings) == ["The Checking", "The Savings"]

        with bank.held(4):
            bank.tick(
                account=savings, said=(bank.said(holiday, False), bank.said(savings, True)),
            )

        assert bank.reads(holiday, 9) == [Decimal("800.00")]
        assert bank.reads(savings, 9) == [_THOUSAND]
