"""A bank line for one account asks what the transfer's other account was opened with (step#7251).

**The example** is the one the popup was agreed on, made up.  Savings is opened with $1,000.00 on
Jan 16 and $200.00 goes to it from checking, whose bank shows it leaving that day or the next.
Already in the $1,000.00: savings reads $1,000.00.  Not in it: 1,000 + 200 = $1,200.00.  Checking's
bank cannot say which, so the Reconcile page asks, in ruling#7408's words, under the transfer the
line is matched to and under the account a Transfer names.

**The failing control** is the page before the piece, which drew neither question: the service
refused every such Apply, with nothing on the page to answer it by.

Every press sends what the page drew, with each list of items put in it where htmx puts it.  What
each answer does to every figure is graded in
:mod:`tests.test_services.test_a_banks_day_asks_about_the_other_opening`.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.services import opening_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import BooksOpening
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import is_projected
from tests._empty import EMPTY_LIST
from tests._events import matches
from tests._held_clock import held_at
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_via_service, create_transfer
from tests._bank_page import BankPage
from tests.test_routes._reconcile_page import ReconcilePage

_JAN_16, _JAN_17, _JAN_19 = date(2026, 1, 16), date(2026, 1, 17), date(2026, 1, 19)

_INTO = "Is this transfer already in the $1,000.00 you opened Savings with on Jan 16?"
_OUT_OF = "Was it already out of the $1,000.00 you opened Savings with on Jan 16?"

#: What each answer leaves savings at: the $1,000.00 had it, or 1,000 + 200.
_ANSWERS = pytest.mark.parametrize("had_it, reads", [(True, "1000.00"), (False, "1200.00")])


@pytest.fixture(name="today", autouse=True)
def _on_jan_19():
    """Today is Jan 19, from before the client signs in."""
    with held_at(_JAN_19):
        yield


class _Bank:
    """Savings opened with $1,000.00 on Jan 16, and checking's bank showing $200.00 move."""

    def __init__(self, client, seed_user, paychecks):
        """Add savings as the app adds an account."""
        self.client, self.seed_user, self.paychecks = client, seed_user, paychecks
        self.checking = seed_user["account"]
        self.savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", Decimal("1000.00"), _JAN_16,
        )
        self.transfer = None
        db.session.commit()

    def plan(self, from_account, to_account):
        """Plan the $200.00 for the day savings opened."""
        self.transfer = create_transfer(
            self.seed_user, from_account, to_account, self.paychecks[1],
            amount=Decimal("200.00"), due_date=_JAN_16,
        )
        db.session.commit()

    def line(self, on, amount="-200.00", *, account=None):
        """The $200.00 on *account*'s statement, checking's if no other."""
        line = a_bank_line(
            self.seed_user, an_import(self.seed_user, account), amount=amount, posted_on=on,
            description="ONLINE TRANSFER",
        )
        db.session.commit()
        return line

    def posted(self, had_it, account=None):
        """What Yes or No posts about what *account* was opened with, savings if no other."""
        return BalanceAnswer(
            account_opening_fact((account or self.savings).id).balance_id, had_it,
        ).posted

    def retyped(self, figure):
        """Type what savings was opened with again."""
        opening_service.apply_opening_restatement(account=self.savings, opening=BooksOpening(
            opened_on=_JAN_16, equity=Decimal(figure), rewards=None,
        ))
        db.session.commit()

    @property
    def reads(self):
        """What savings holds today."""
        db.session.expire_all()
        return balance_at(
            self.savings, BalanceContext.build(self.seed_user["user"].id), _JAN_19,
        )

    def matching(self, line, amount="-200.00", *, account=None):
        """*account*'s Reconcile page, checking's if no other, the transfer ticked for *line*."""
        return ReconcilePage(self.client, account or self.checking).picks(line, amount)

    def asked_on(self, line, account=None):
        """The name a match's answer about *account* is sent under, savings' if no other."""
        opened_with = account_opening_fact((account or self.savings).id).balance_id
        return f"opening_answer-{line.id}-{self.transfer.id}-{opened_with}"

    def says(self, line, had_it, account=None):
        """Yes or No, as :meth:`ReconcilePage.matches` takes it."""
        return {self.asked_on(line, account): [self.posted(had_it, account)]}

    def naming_savings(self, line):
        """Checking's page, savings picked under *line*'s *Transfer*."""
        return BankPage.opened(self.client, self.checking).pick_account(line.id, self.savings.id)

    def pressed(self, page, line, **said):
        """What pressing *Transfer* on *line* naming savings, with *said* chosen, answers."""
        answer = page.press("Transfer", line.id, typed={
            f"other_account-{line.id}": self.savings.id, **said,
        })
        db.session.expire_all()
        return answer


@pytest.fixture(name="bank")
def _bank(auth_client, seed_user, seed_periods):
    """An owner with a savings account opened Jan 16."""
    return _Bank(auth_client, seed_user, seed_periods)


@pytest.fixture(name="planned")
def _planned(bank):
    """The $200.00 planned from checking to savings."""
    bank.plan(bank.checking, bank.savings)
    return bank


class TestALineMatchedToTheTransfer:
    """*On my grid already*, the transfer ticked."""

    @_ANSWERS
    @pytest.mark.parametrize("on", [_JAN_16, _JAN_17])
    def test_the_answer_is_what_savings_reads(self, planned, on, had_it, reads):
        """Asked under the transfer itself, and kept with the match."""
        line = planned.line(on)
        page = planned.matching(line)
        asked = page.says(line)

        page.matches(line, **planned.says(line, had_it))

        assert _INTO in asked
        assert "Yes, it is already in it" in asked and "No, not in it" in asked
        assert planned.reads == Decimal(reads)

    @pytest.mark.parametrize("had_it, reads", [(True, "1000.00"), (False, "800.00")])
    def test_money_that_left_savings(self, bank, had_it, reads):
        """Checking's bank shows $200.00 arriving: 1,000, or 1,000 - 200 = $800.00."""
        bank.plan(bank.savings, bank.checking)
        line = bank.line(_JAN_17, "200.00")
        page = bank.matching(line, "200.00")
        asked = page.says(line)

        page.matches(line, **bank.says(line, had_it))

        assert _OUT_OF in asked
        assert "Yes, it was already out" in asked and "No, not yet" in asked
        assert bank.reads == Decimal(reads)

    @_ANSWERS
    def test_savings_own_line_asks_of_both_accounts(self, bank, had_it, reads):
        """From one opened that day too: each question keeps its own answer through a redraw."""
        holiday = create_account_via_service(
            bank.seed_user, db.session, "Checking", "Holiday", Decimal("500.00"), _JAN_16,
        )
        bank.plan(holiday, bank.savings)
        line = bank.line(_JAN_17, "200.00", account=bank.savings)
        page = bank.matching(line, "200.00", account=bank.savings)
        said = {**bank.says(line, had_it), **bank.says(line, not had_it, holiday)}
        page.redraws(line, **said)
        kept = page.posts(line)

        assert _INTO in page.says(line)
        assert "Was it already out of the $500.00 you opened Holiday with on Jan 16?" in (
            page.says(line)
        )
        assert kept[bank.asked_on(line)] == bank.posted(had_it)
        assert kept[bank.asked_on(line, holiday)] == bank.posted(not had_it, holiday)
        page.matches(line)
        assert bank.reads == Decimal(reads)

    def test_neither_is_chosen_for_him(self, planned):
        """Both are offered, about that opening, and nothing is sent until he picks."""
        line = planned.line(_JAN_17)
        page = planned.matching(line).page
        name = planned.asked_on(line)

        assert page.boxes(line.id, name) == [planned.posted(True), planned.posted(False)]
        assert page.ticked(line.id, name) == EMPTY_LIST

    def test_only_the_one_ticked_asks(self, planned):
        """Another transfer to savings, listed beside it and not ticked, asks nothing."""
        create_transfer(
            planned.seed_user, planned.checking, planned.savings, planned.paychecks[1],
            amount=Decimal("30.00"), due_date=_JAN_16,
        )
        line = planned.line(_JAN_17)

        asked = planned.matching(line).says(line)

        assert "$30.00" in asked and asked.count(_INTO) == 1

    def test_unanswered_it_comes_back_asking(self, planned):
        """The transfer stays unpaid, its question on the line."""
        line = planned.line(_JAN_17)
        page = planned.matching(line)

        page.is_refused(line)

        assert _INTO in page.says(line)
        assert is_projected(planned.transfer) and not matches()

    def test_a_redraw_keeps_what_he_chose(self, planned):
        """Another tick draws the list again, with his answer still picked."""
        line = planned.line(_JAN_17)
        page = planned.matching(line)

        page.redraws(line, **planned.says(line, False))

        assert page.posts(line)[planned.asked_on(line)] == planned.posted(False)

    def test_an_answer_about_what_it_no_longer_starts_from(self, planned):
        """$900.00 typed for the opening since the page was drawn: refused, and asked of it."""
        line = planned.line(_JAN_17)
        page = planned.matching(line)
        answer = planned.says(line, True)
        planned.retyped("900.00")

        page.is_refused(line, **answer)

        assert _INTO.replace("$1,000.00", "$900.00") in page.says(line)
        assert planned.asked_on(line) not in page.posts(line)
        assert not matches()

    def test_one_planned_after_it_opened_is_asked_nothing(self, bank):
        """Planned for Jan 19, its line Jan 19: it counts on top (ruling#7410)."""
        bank.transfer = create_transfer(
            bank.seed_user, bank.checking, bank.savings, bank.paychecks[1],
            amount=Decimal("200.00"), due_date=_JAN_19,
        )
        line = bank.line(_JAN_19)
        page = ReconcilePage(bank.client, bank.checking)

        assert "you opened Savings with" not in page.says(line)
        page.agrees_to(line)
        assert bank.reads == Decimal("1200.00")


class TestTheTransferButton:
    """*Transfer*, savings picked under it."""

    @_ANSWERS
    def test_the_answer_is_what_savings_reads(self, bank, had_it, reads):
        """Asked as savings is picked, and kept with the transfer the press makes."""
        line = bank.line(_JAN_16)
        page = bank.naming_savings(line)
        name = f"transfer_opening_answer-{line.id}"
        assert _INTO in page.says(line.id)
        assert page.boxes(line.id, name) == [bank.posted(True), bank.posted(False)]
        assert page.ticked(line.id, name) == EMPTY_LIST

        answer = bank.pressed(page, line, **{name: [bank.posted(had_it)]})

        assert answer.ids("done") == [line.id]
        assert bank.reads == Decimal(reads)

    def test_unanswered_it_comes_back_asking(self, bank):
        """Nothing is made, and the line draws the question under savings."""
        line = bank.line(_JAN_16)

        answer = bank.pressed(bank.naming_savings(line), line)

        assert len(answer.refusals(line.id)) == 1
        assert _INTO in answer.says(line.id)
        assert db.session.query(Transfer).count() == 0

    def test_refused_for_something_else_it_keeps_what_he_chose(self, planned):
        """The planned $200.00 may be this $190.00, which the press left unsaid."""
        line = planned.line(_JAN_16, "-190.00")
        name = f"transfer_opening_answer-{line.id}"

        answer = planned.pressed(
            planned.naming_savings(line), line, **{name: [planned.posted(False)]},
        )

        assert len(answer.refusals(line.id)) == 1
        assert answer.ticked(line.id, name) == [planned.posted(False)]
        assert is_projected(planned.transfer)

    def test_a_line_of_the_next_day_is_asked_nothing(self, bank):
        """Its transfer is planned for Jan 17, after savings opened."""
        line = bank.line(_JAN_17)

        assert "you opened Savings with" not in bank.naming_savings(line).says(line.id)
