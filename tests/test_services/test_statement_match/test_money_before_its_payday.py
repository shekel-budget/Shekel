"""Money that reaches the bank before the paycheck it was planned in.

step#5198, ruling#7803 and that card's Decision.  $2,473.38 is planned for the
paycheck that starts on payday, and the bank posts $2,400.00 up to fourteen
days before it.  Until then a plan was asked about only where the statement's
own lines reached a day of its paycheck, so the deposit, as the file's newest
line, was recorded beside its plan with no question: $4,873.38 counted for one
paycheck.  A $9.00 coffee dated on payday changed the answer.

The seeded paycheck starts January 5, 2024.  Payday here is the next one,
January 19, and the one after it is February 2.  The figures are made up.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    DAY_WINDOW,
    Consent,
    IncomeCreation,
    MatchCandidates,
    ReviewedBatch,
    apply_reviewed,
    file_new_swipes,
    review_set,
)
from tests._empty import EMPTY_TUPLE
from tests._events import all_events
from tests._filed_lines import answered
from tests._ledger_rows import a_transaction
from tests._made_transfers import (
    a_card,
    a_savings,
    a_transfer_line,
    make_transfer,
    transfers_of,
)
from tests._match_submission import a_submission
from tests._review_pass import a_scope, as_shown
from tests._statement_rows import a_rule, an_import
from tests._test_helpers import a_later_period, a_payday_on, create_transfer

from ._on_two_accounts import a_line, held_as, press, refusal_of

PAYDAY = date(2024, 1, 19)
NEXT_PAYDAY = date(2024, 2, 2)

#: The last day of the paycheck that starts on payday, before the next pay.
ITS_LAST_DAY = NEXT_PAYDAY - timedelta(days=1)

#: What the owner planned to be paid, and what the bank showed.
PLANNED = "2473.38"
ARRIVED = "2400.00"


@pytest.fixture(name="payday")
def _payday(seed_user):
    """The paycheck that starts on payday."""
    period = a_later_period(seed_user)
    assert period.start_date == PAYDAY
    return period


@pytest.fixture(name="next_payday")
def _next_payday(seed_user):
    """The paycheck after that one."""
    return a_payday_on(seed_user, NEXT_PAYDAY)


@pytest.fixture(name="pay")
def _pay(seed_user, payday):
    """$2,473.38 planned for the paycheck that starts on payday."""
    return a_transaction(
        seed_user, name="Salary", amount=PLANNED, income=True, period=payday,
        category=seed_user["categories"]["Salary"],
    )


def _deposit(seed_user, *, before_payday=1, account=None, amount=ARRIVED):
    """Stage $2,400.00 arriving *before_payday* days early, as the only line there is."""
    line = a_line(
        seed_user, account or seed_user["account"], amount=amount,
        merchant="Acme Payroll",
        posted_on=PAYDAY - timedelta(days=before_payday),
    )
    db.session.commit()
    return line


def _coffee_on_payday(seed_user):
    """Stage a $9.00 coffee dated on payday, so the file reaches the paycheck."""
    a_line(
        seed_user, seed_user["account"], amount="-9.00", merchant="Beans",
        posted_on=PAYDAY,
    )
    db.session.commit()


def _held_rows(seed_user, line, account=None):
    """Return the ids of the rows *line* could already be, by its card."""
    held = held_as(seed_user, account or seed_user["account"], line)
    return [] if held is None else [row.row_id for row in held.rows]


def _listed(seed_user, line):
    """Return the ids of the rows *line*'s match list can reach."""
    scope = a_scope(seed_user)
    review = review_set(scope)
    subject = review.card_subject(line.id)
    return [
        row.row_id
        for row in MatchCandidates.of(scope, review, subject.line).every
    ]


def _checking_on(seed_user, day):
    """Return what the books say Checking holds at the close of *day*, plans and all."""
    return balance_at.balance_at(
        seed_user["account"],
        BalanceContext(
            user_id=seed_user["user"].id, scenario=seed_user["scenario"],
            as_of=PAYDAY - timedelta(days=1),
        ),
        day,
    )


class TestPayThatLandsEarly:
    """A deposit against the paycheck planned for it."""

    @pytest.mark.parametrize("coffee", [False, True], ids=["alone", "coffee"])
    @pytest.mark.parametrize("before_payday", [1, 7, DAY_WINDOW])
    def test_it_is_asked_about_wherever_the_file_ends(
        self, seed_user, pay, before_payday, coffee,
    ):
        """One day early to fourteen, and the coffee on payday changes nothing."""
        line = _deposit(seed_user, before_payday=before_payday)
        if coffee:
            _coffee_on_payday(seed_user)

        held = held_as(seed_user, seed_user["account"], line)

        assert [row.row_id for row in held.rows] == [pay.id]
        assert held.total == Decimal(PLANNED)

    def test_fifteen_days_early_it_is_neither_asked_about_nor_listed(
        self, seed_user, pay, next_payday,
    ):
        """January 18 is one day before one payday and fifteen before the next.

        Pay planned for February 2 is no candidate for it, and MATCH lists only
        the paychecks the line is near.
        """
        far = a_transaction(
            seed_user, name="Second salary", amount="2480.00", income=True,
            period=next_payday,
        )
        line = _deposit(seed_user)
        assert (NEXT_PAYDAY - line.posted_on).days == DAY_WINDOW + 1

        assert _held_rows(seed_user, line) == [pay.id]
        assert pay.id in _listed(seed_user, line)
        assert far.id not in _listed(seed_user, line)

    def test_on_payday_the_next_paychecks_pay_is_named_too(self, seed_user, pay, next_payday):
        """January 19 is inside one paycheck and fourteen days before the next."""
        after = a_transaction(
            seed_user, name="Second salary", amount="2480.00", income=True,
            period=next_payday,
        )
        line = _deposit(seed_user, before_payday=0)

        assert _held_rows(seed_user, line) == [pay.id, after.id]

    @pytest.mark.usefixtures("pay")
    def test_adding_it_is_refused_until_it_is_answered_for(self, seed_user):
        """Nothing is written by the press that answered nothing."""
        line = _deposit(seed_user)

        reason = refusal_of(press(
            seed_user, seed_user["account"],
            incomes=(IncomeCreation(
                line_id=line.id, reviewed_line=as_shown(line),
            ),),
        ))

        assert "it could be the $2,473.38 item you already have" in reason
        assert not all_events()

    @pytest.mark.usefixtures("pay")
    def test_said_to_be_separate_both_count(self, seed_user):
        """What the question protects: 1,000.00 + 2,400.00 + 2,473.38 = 5,873.38."""
        line = _deposit(seed_user)
        scope = a_scope(seed_user)

        outcome = apply_reviewed(
            ReviewedBatch(
                transfers=(), skips=(), consent=Consent.TICKED, matches=(),
                creations=(),
                incomes=answered(scope, IncomeCreation(line_id=line.id)),
            ),
            scope,
        )
        db.session.commit()

        assert outcome.refused == EMPTY_TUPLE
        assert _checking_on(seed_user, ITS_LAST_DAY) == Decimal("5873.38")

    def test_matched_to_its_plan_the_paycheck_counts_once(self, seed_user, pay):
        """1,000.00 opened + 2,400.00 received = 3,400.00, that day and to the paycheck's end.

        The bank's figure replaces the plan's, $73.38 under it.
        """
        line = _deposit(seed_user)
        assert pay.id in _listed(seed_user, line)
        scope = a_scope(seed_user)

        statement_match.accept_match(
            a_submission(
                scope, line=line, transactions=[pay], residual="-73.38",
            ),
            scope, filed_at_import=False,
        )
        db.session.commit()

        assert _checking_on(seed_user, line.posted_on) == Decimal("3400.00")
        assert _checking_on(seed_user, ITS_LAST_DAY) == Decimal("3400.00")

    @pytest.mark.usefixtures("pay")
    def test_a_rule_files_nothing_at_import(self, seed_user):
        """The payer has an income rule, and nobody is there to notice."""
        a_rule(
            seed_user, "Acme Payroll",
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        line = a_line(
            seed_user, seed_user["account"], amount=ARRIVED,
            merchant="Acme Payroll", posted_on=PAYDAY - timedelta(days=1),
            statement=(statement := an_import(seed_user)),
        )
        db.session.commit()

        filing = file_new_swipes(a_scope(seed_user), statement.id)
        db.session.commit()

        assert filing.filed_count == 0
        (withheld,) = filing.withheld
        assert withheld.line.line_id == line.id
        assert "your records already hold $2,473.38 arriving" in withheld.reason
        assert not all_events()


class TestATransferPlannedForTheNextPaycheck:
    """The same question, whichever button is pressed (ruling#5461)."""

    def test_adding_a_deposit_names_the_transfer_it_could_be(self, seed_user, payday):
        """$1,000.00 planned from Rainy Day, and $950.00 arriving three days early."""
        transfer = create_transfer(
            seed_user, a_savings(seed_user), seed_user["account"], payday,
            amount=Decimal("1000.00"), due_date=PAYDAY,
        )
        line = _deposit(seed_user, before_payday=3, amount="950.00")

        held = held_as(seed_user, seed_user["account"], line)

        assert [row.transfer_id for row in held.rows] == [transfer.id]
        assert held.total == Decimal("1000.00")

    def test_transfer_is_refused_until_it_is_answered_for(self, seed_user, payday):
        """$450.00 planned to the card, and the bank's $500.00 leaves the day before.

        Unasked, a second transfer was made and $950.00 left Checking.
        """
        card = a_card(seed_user)
        transfer = create_transfer(
            seed_user, seed_user["account"], card, payday,
            amount=Decimal("450.00"), due_date=PAYDAY,
        )
        line = a_transfer_line(
            seed_user, posted_on=PAYDAY - timedelta(days=1),
        )
        db.session.commit()

        with pytest.raises(
            ValidationError, match=r"it could be the \$450\.00 item you already have",
        ):
            make_transfer(seed_user, line, card)
        db.session.rollback()

        assert transfers_of(seed_user) == [transfer]


class TestABillPlannedForTheNextPaycheck:
    """ruling#7803: asked about where its name holds the store's."""

    @pytest.mark.parametrize("on_the_other_account", [False, True], ids=["own", "other"])
    def test_named_for_the_store_it_is_asked_about(
        self, seed_user, payday, on_the_other_account,
    ):
        """$70.00 planned, and $50.00 taken the day before: not $120.00 for one bill.

        Planned on this account or on another of the owner's: the account
        written on a bill can be the thing that is wrong (step#5197).
        """
        checking = seed_user["account"]
        planned_on = a_savings(seed_user) if on_the_other_account else checking
        bill = a_transaction(
            seed_user, name="Acme Fiber internet", amount="70.00",
            period=payday, account=planned_on,
        )
        line = self._charge(seed_user, checking)

        held = held_as(seed_user, checking, line)

        assert [row.row_id for row in held.rows] == [bill.id]
        assert held.total == Decimal("-70.00")

    def test_named_for_nothing_the_bank_says_it_is_not(self, seed_user, payday):
        """The same bill called only "Internet": nothing says the charge is it."""
        a_transaction(
            seed_user, name="Internet", amount="70.00", period=payday,
        )
        line = self._charge(seed_user, seed_user["account"])

        assert held_as(seed_user, seed_user["account"], line) is None

    @staticmethod
    def _charge(seed_user, account):
        """Stage $50.00 taken by Acme Fiber the day before payday."""
        line = a_line(
            seed_user, account, amount="-50.00", merchant="Acme Fiber",
            posted_on=PAYDAY - timedelta(days=1),
        )
        db.session.commit()
        return line
