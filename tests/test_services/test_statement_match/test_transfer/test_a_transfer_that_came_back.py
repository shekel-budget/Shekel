"""A TRANSFER the last press refused, drawn again as its owner left it.

task#5524 of step#5047, ruling **bank_import:R-BI3**.  The pane draws its
question only once an account is picked, through htmx, so with scripting off
a refused press came back with nothing picked and nothing asked.  These cases
grade the page's answer between the presses: which cards come back, on what
account, and with what the question says the owner answered.  What a browser
then submits is ``test_statement_reconcile/test_a_refused_transfer.py``.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import statement_match
from app.services.statement_match import (
    Consent,
    FormEcho,
    LoanMonthAnswer,
    ReviewedBatch,
    Tab,
    TransferCreation,
    Verb,
    apply_reviewed,
    as_reviewed,
    reconcile_page,
    refused_transfers,
)
from tests._empty import EMPTY_LIST
from tests._made_transfers import (
    a_card,
    a_savings,
    a_savings_opening_after,
    a_transfer_line,
    other_books_refusal,
    transfers_of,
)
from tests._plans import day_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    LoanSpec,
)


#: What the owner planned for the movement the bank shows at $500.00.
PLANNED = Decimal("450.00")

#: What a SECU statement files a payment to a credit card under.
CARD_PAYMENT = "Financial Services/Credit Card Payment"

#: The loan case's dates (``test_into_a_loan``'s worked figures): January
#: paid, $400.00 leaving Checking on February 19, three days before
#: February's due day, so extra toward principal is offered too.
JANUARY = date(2026, 1, 22)
FEBRUARY = date(2026, 2, 22)
BANK_DAY = date(2026, 2, 19)


def _press(seed_user, line, other, *, account=None, **answers):
    """Press TRANSFER on *line* naming *other* through the batch, and echo the refusal.

    Args:
        seed_user: The seeded user bundle.
        line: The bank line.
        other: The account named as the other end.
        account: Whose statement the line is on; Checking by default.
        **answers: ``separate_from`` and ``loan_month``, as the press
            submits them.

    Returns:
        The :class:`~app.services.statement_match.FormEcho` the page that
        answers is drawn with.
    """
    batch = ReviewedBatch(
        matches=(), creations=(), incomes=(), skips=(),
        transfers=(
            TransferCreation(
                line_id=line.id, other_account_id=other.id, **answers,
            ),
        ),
        consent=Consent.TICKED,
    )
    outcome = apply_reviewed(batch, a_scope(seed_user, account))
    db.session.commit()
    assert outcome.refused_count == 1, "each case presses a refused TRANSFER"
    return FormEcho(refused_transfers=refused_transfers(batch, outcome))


def _card(seed_user, line, echo, *, account=None, tab=Tab.TO_EXPLAIN):
    """Return the card the page draws for *line* after the press *echo* carries."""
    page = reconcile_page(a_scope(seed_user, account), None, tab, echo=echo)
    [card] = [
        card for section in page.sections for card in section.cards
        if card.line.line_id == line.id
    ]
    return card


def _planned(seed_user, destination, amount=PLANNED, period=None, due=None):
    """Return a planned transfer from Checking to *destination* near the line's day."""
    transfer = create_transfer(
        seed_user, seed_user["account"], destination,
        period or seed_user["bootstrap_period"], amount=amount,
        due_date=due or day_of(seed_user, 5),
    )
    db.session.commit()
    return transfer


def _shown(seed_user, transfer):
    """Return *transfer*'s Checking side as the page lists it among the held rows."""
    review = statement_match.review_set(a_scope(seed_user))
    (held,) = [
        held for held in review.held_rows.rows
        if held.row.transfer_id == transfer.id
    ]
    return as_reviewed(held.row)


class TestTheCardComesBackAsItWasLeft:
    """Open on TRANSFER, the account picked, what it asks drawn and answered."""

    def test_unanswered_it_opens_on_the_account_with_the_rows_listed(self, seed_user):
        """$450.00 planned to Savings, $500.00 shown: the press asked nothing.

        Drawn fresh the same line picks no account and asks nothing, so what
        the card carries below is the refusal's doing.
        """
        savings = a_savings(seed_user)
        planned = _planned(seed_user, savings)
        line = a_transfer_line(seed_user)
        db.session.commit()
        fresh = _card(seed_user, line, FormEcho())
        assert not fresh.came_back
        assert fresh.panel.transfer.chosen is None
        assert fresh.panel.transfer.question is None

        card = _card(seed_user, line, _press(seed_user, line, savings))

        assert card.came_back
        assert card.opens_on is Verb.TRANSFER
        assert not card.offers_ok
        transfer = card.panel.transfer
        assert (transfer.chosen.account_id, transfer.chosen.name) == (
            savings.id, savings.name,
        )
        question = transfer.question
        assert [row.transfer_id for row in question.held.rows] == [planned.id]
        assert question.separate_from == frozenset()
        assert not question.held.is_answered_by(question.separate_from)
        assert question.loan_month is None
        assert question.month_chosen is None

    def test_a_card_payment_on_the_transfers_tab_comes_back_there(self, seed_user):
        """Checking's line the bank files as paying the card, $450.00 planned to it.

        A different builder draws it (``parked_card``), and it is handed its
        line's TRANSFER as the inbox's cards are.
        """
        card_account = a_card(seed_user)
        planned = _planned(seed_user, card_account)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-500.00",
            posted_on=day_of(seed_user, 5), description="CAPITAL ONE ONLINE PMT",
            merchant="Capital One Credit Card", source_category=CARD_PAYMENT,
        )
        db.session.commit()

        card = _card(
            seed_user, line, _press(seed_user, line, card_account),
            tab=Tab.TRANSFERS,
        )

        assert card.came_back
        assert card.opens_on is Verb.TRANSFER
        assert card.panel.transfer.chosen.account_id == card_account.id
        assert [
            row.transfer_id
            for row in card.panel.transfer.question.held.rows
        ] == [planned.id]


class TestALoansMonth:
    """Into a loan, the month comes back as answered, and the box as ticked."""

    @staticmethod
    def _a_loan_and_a_planned_payment(seed_user, seed_periods):
        """Return the car loan, January paid, a $300.00 payment planned, and the line.

        The plan is a transfer from Checking to the loan due February 20 that
        the line could be, so the press is asked about it; at $300.00 against
        the bank's $400.00 no tier proposes it, so TRANSFER stays open.

        Returns:
            ``(loan, planned, line)``.
        """
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Car Loan", principal=Decimal("20300.00"), rate=Decimal("0.06000"), term=60,
                origination_date=date(2025, 12, 22), payment_day=22,
            ),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], loan, seed_periods[1],
            amount=Decimal("401.50"), settled_on=JANUARY, due_date=JANUARY,
        )
        planned = _planned(
            seed_user, loan, amount=Decimal("300.00"),
            period=seed_periods[3], due=date(2026, 2, 20),
        )
        line = a_transfer_line(seed_user, amount="-400.00", posted_on=BANK_DAY)
        db.session.commit()
        return loan, planned, line

    def test_answered_for_the_row_and_not_the_month_the_box_stays_ticked(
        self, seed_user, seed_periods,
    ):
        """Refused for its month: the box is ticked, and February arrives chosen.

        The owner never saw the month asked (with scripting off it is drawn
        only on a card that came back), so it is drawn as a fresh pane draws
        it, the unpaid month chosen (ruling#5265).
        """
        loan, planned, line = self._a_loan_and_a_planned_payment(
            seed_user, seed_periods,
        )

        question = _card(seed_user, line, _press(
            seed_user, line, loan,
            separate_from=frozenset({_shown(seed_user, planned)}),
        )).panel.transfer.question

        assert question.held.is_answered_by(question.separate_from)
        assert question.month_chosen == LoanMonthAnswer(installment=FEBRUARY)

    @pytest.mark.parametrize("answered,chosen", (
        (LoanMonthAnswer(installment=None), LoanMonthAnswer(installment=None)),
        (LoanMonthAnswer(installment=FEBRUARY),
         LoanMonthAnswer(installment=FEBRUARY)),
        # January is paid: offered no longer, so nothing is chosen and the
        # owner answers again rather than having it re-aimed at February.
        (LoanMonthAnswer(installment=JANUARY), None),
    ))
    def test_the_month_its_owner_answered_is_chosen_while_offered(
        self, seed_user, seed_periods, answered, chosen,
    ):
        """Refused for the row it could be, each answer comes back as it stood."""
        loan, _, line = self._a_loan_and_a_planned_payment(
            seed_user, seed_periods,
        )

        question = _card(seed_user, line, _press(
            seed_user, line, loan, loan_month=answered,
        )).panel.transfer.question

        assert question.month_chosen == chosen
        assert not question.held.is_answered_by(question.separate_from)


class TestWhatComesBackWithNothingPicked:
    """A press that can no longer stand as it was left."""

    def test_an_account_archived_since_opens_on_transfer_and_on_none(self, seed_user):
        """The picker offers Savings no longer, so it opens on no account."""
        savings = a_savings(seed_user)
        a_savings(seed_user, name="House Fund")
        _planned(seed_user, savings)
        line = a_transfer_line(seed_user)
        db.session.commit()
        echo = _press(seed_user, line, savings)
        savings.is_active = False
        db.session.commit()

        card = _card(seed_user, line, echo)

        assert card.came_back
        assert card.opens_on is Verb.TRANSFER
        assert card.panel.transfer.chosen is None
        assert card.panel.transfer.question is None
        assert savings.id not in {
            end.account_id for end in card.panel.transfer.accounts
        }

    def test_a_line_whose_transfer_is_shut_is_drawn_as_a_fresh_page_draws_it(self, seed_user):
        """$50.00 leaving the card is a purchase on it: no transfer may leave a card.

        The press is crafted, since the pane offers no TRANSFER there.  Asked
        again, what Checking asks would be the door's own refusal, so the card
        comes back as nothing was pressed.
        """
        card_account = a_card(seed_user)
        line = a_transfer_line(seed_user, account=card_account, amount="-50.00")
        db.session.commit()

        card = _card(
            seed_user, line,
            _press(
                seed_user, line, seed_user["account"], account=card_account,
            ),
            account=card_account,
        )

        assert not card.came_back
        assert card.panel.transfer is None
        assert not card.panel.offer_for(Verb.TRANSFER).is_open
        assert transfers_of(seed_user) == EMPTY_LIST


class TestTheDoorsRefusalOfTheAccountComesBack:
    """An account the door refuses comes back refused, where its question would be."""

    def test_an_account_whose_books_start_after_the_line_comes_back_refused(self, seed_user):
        """Rainy Day's books open the day after the line, and the press named it.

        task#5698: the pane offers Rainy Day, since nothing about the line
        says which account the owner meant, and asks its books once it is
        picked.  A press made before that answer came back is refused at
        Apply, and the page drawn after it asks the same question of the
        same account, so it draws the same refusal rather than raising.
        """
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        savings, opened = a_savings_opening_after(seed_user, day)
        db.session.commit()

        card = _card(seed_user, line, _press(seed_user, line, savings))

        assert card.came_back
        assert card.opens_on is Verb.TRANSFER
        transfer = card.panel.transfer
        assert transfer.chosen.account_id == savings.id
        assert transfer.question is None
        assert transfer.refusal == other_books_refusal(day, opened)
        assert transfers_of(seed_user) == EMPTY_LIST
