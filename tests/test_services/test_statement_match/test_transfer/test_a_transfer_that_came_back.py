"""A TRANSFER the last press refused, drawn again as its owner left it.

task#5524 of step#5047, ruling **bank_import:R-BI3**.  What an account asks is
drawn only once it is picked, through htmx, so with scripting off a refused
press came back with nothing picked and nothing asked.  These cases grade the
page's answer between the presses: which lines come back, on what account, and
with what the question says the owner answered.  What a browser then submits is
``test_the_reconcile_page/test_what_a_transfer_asks.py``.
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
    TransferCreation,
    apply_reviewed,
    as_reviewed,
    refusal_reasons,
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
from tests._statement_rows import CARD_PAYMENT, a_bank_line, an_import
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    LoanSpec,
)

from .._the_page import only_line, waiting

#: What the owner planned for the movement the bank shows at $500.00.
PLANNED = Decimal("450.00")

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
    return FormEcho(
        refused_transfers=refused_transfers(batch, outcome), reasons=refusal_reasons(outcome),
    )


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


class TestTheLineComesBackAsItWasLeft:
    """Open, the account picked, what it asks drawn and answered."""

    def test_unanswered_it_opens_on_the_account_with_the_rows_listed(self, seed_user):
        """$450.00 planned to Savings, $500.00 shown: the press asked nothing.

        Drawn fresh the same line picks no account and asks nothing, so what
        the line carries below is the refusal's doing.
        """
        savings = a_savings(seed_user)
        planned = _planned(seed_user, savings)
        line = a_transfer_line(seed_user)
        db.session.commit()
        fresh = only_line(seed_user).choices.transfer
        assert (fresh.came_back, fresh.chosen, fresh.question) == (None, None, None)

        drawn = only_line(seed_user, echo=_press(seed_user, line, savings))

        assert drawn.is_open
        transfer = drawn.choices.transfer
        assert (transfer.chosen.account_id, transfer.chosen.name) == (
            savings.id, savings.name,
        )
        question = transfer.question
        assert [row.transfer_id for row in question.held.rows] == [planned.id]
        assert question.separate_from == frozenset()
        assert not question.held.is_answered_by(question.separate_from)
        assert question.loan_month is None
        assert question.month_chosen is None

    def test_a_payment_to_another_account_comes_back_in_its_own_list(self, seed_user):
        """Checking's line the bank files as paying the card, $450.00 planned to it."""
        card_account = a_card(seed_user)
        planned = _planned(seed_user, card_account)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-500.00",
            posted_on=day_of(seed_user, 5), description="CAPITAL ONE ONLINE PMT",
            merchant="Capital One Credit Card", source_category=CARD_PAYMENT,
        )
        db.session.commit()

        (drawn,) = waiting(
            seed_user, echo=_press(seed_user, line, card_account),
        ).pays_another

        transfer = drawn.choices.transfer
        assert transfer.chosen.account_id == card_account.id
        assert [row.transfer_id for row in transfer.question.held.rows] == [planned.id]


class TestALoansMonth:
    """Into a loan, the month comes back as answered, and the box as ticked."""

    @staticmethod
    def _a_loan_and_a_planned_payment(seed_user, seed_periods):
        """Return the car loan, January paid, a $300.00 payment planned, and the line.

        The plan is a transfer from Checking to the loan due February 20 that
        the line could be, so the press is asked about it; at $300.00 against
        the bank's $400.00 no tier proposes it.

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
        only on a line that came back), so it is drawn as it is when the loan is
        first picked, the unpaid month chosen (ruling#5265).
        """
        loan, planned, line = self._a_loan_and_a_planned_payment(
            seed_user, seed_periods,
        )

        question = only_line(seed_user, echo=_press(
            seed_user, line, loan,
            separate_from=frozenset({_shown(seed_user, planned)}),
        )).choices.transfer.question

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

        question = only_line(seed_user, echo=_press(
            seed_user, line, loan, loan_month=answered,
        )).choices.transfer.question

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

        transfer = only_line(seed_user, echo=echo).choices.transfer

        assert transfer.came_back is not None
        assert (transfer.chosen, transfer.question) == (None, None)
        assert savings.id not in {end.account_id for end in transfer.accounts}

    def test_a_line_that_may_be_no_transfer_comes_back_with_none(self, seed_user):
        """$50.00 leaving the card is a purchase on it: no transfer may leave a card.

        The press is crafted, since the page offers no Transfer there.  The line
        says why it was refused and offers no more than it did.
        """
        card_account = a_card(seed_user)
        line = a_transfer_line(seed_user, account=card_account, amount="-50.00")
        db.session.commit()

        drawn = only_line(seed_user, card_account, _press(
            seed_user, line, seed_user["account"], account=card_account,
        ))

        assert "Cannot transfer money out of a credit card" in drawn.refusal
        assert drawn.choices.transfer is None
        assert transfers_of(seed_user) == EMPTY_LIST


class TestTheDoorsRefusalOfTheAccountComesBack:
    """An account the door refuses comes back refused, where its question would be."""

    def test_an_account_whose_books_start_after_the_line_comes_back_refused(self, seed_user):
        """Rainy Day's books open the day after the line, and the press named it.

        task#5698: the page offers Rainy Day, since nothing about the line
        says which account the owner meant, and asks its books once it is
        picked.  A press made before that answer came back is refused, and the
        line drawn after it asks the same question of the same account, so it
        draws the same refusal rather than raising.
        """
        day = day_of(seed_user, 5)
        line = a_transfer_line(seed_user, posted_on=day)
        savings, opened = a_savings_opening_after(seed_user, day)
        db.session.commit()

        transfer = only_line(
            seed_user, echo=_press(seed_user, line, savings),
        ).choices.transfer

        assert transfer.chosen.account_id == savings.id
        assert transfer.question is None
        assert transfer.refusal == other_books_refusal(day, opened)
        assert transfers_of(seed_user) == EMPTY_LIST
