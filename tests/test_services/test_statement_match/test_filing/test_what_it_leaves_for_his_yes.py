"""Money an import once recorded against the wrong item, and now leaves for a Yes.

step#7760, two Decisions made after the card's review: a second payment of a bill in one paycheck
is not the next paycheck's, and an item known to be another store's is not this line's.  Each case
goes through the import's own door, one import at a time as the bank's files come, and checks the
money by figures worked by hand.  The stores and the figures are made up.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transfer import Transfer
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    Consent,
    ReviewScope,
    ReviewedBatch,
    apply_reviewed,
    file_new_swipes,
    proposed_submission,
    review_set,
)
from tests._cadences import EVERY_PERIOD
from tests._empty import EMPTY_TUPLE
from tests._events import events_of, match_on, matched
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._plans import day_of
from tests._recurring_items import every_row_of, recurring_item
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    create_transfer,
    generate_row_of,
    restate_account_opening,
    transfer_repriced_by_the_owner,
)

#: A paycheck's days.
_PAYCHECK = 14


@pytest.fixture(name="paychecks")
def _paychecks(seed_user):
    """Four paychecks of 14 days, from the first day of the seeded one to day 55."""
    first = seed_user["bootstrap_period"]
    later = [
        PayPeriod(
            user_id=seed_user["user"].id,
            start_date=first.start_date + timedelta(days=_PAYCHECK * after),
        ) for after in (1, 2, 3)
    ]
    db.session.add_all(later)
    db.session.commit()
    return [first, *later]


class _Statement:
    """The bank's files, each of one line and imported on that line's day."""

    def __init__(self, seed_user):
        """Of the seeded checking account."""
        self.seed_user = seed_user

    def brings(self, merchant, amount, after, *, account=None):
        """Import a file of one line, posted that many days on; the line."""
        account = account or self.seed_user["account"]
        statement = an_import(self.seed_user, account)
        line = a_bank_line(
            self.seed_user, statement, amount=amount, merchant=merchant,
            posted_on=day_of(self.seed_user, after), description=f"{merchant} {after}",
        )
        db.session.commit()
        file_new_swipes(
            ReviewScope.build(
                BalanceContext.build(
                    self.seed_user["user"].id, as_of=day_of(self.seed_user, after),
                ), account.id,
            ), statement.id,
        )
        db.session.commit()
        db.session.expire_all()
        return line

    def holds(self, after, *, as_of):
        """What checking holds at the end of a day, as the app says it on the day *as_of*."""
        return balance_at.balance_at(
            self.seed_user["account"],
            BalanceContext(
                user_id=self.seed_user["user"].id, scenario=self.seed_user["scenario"],
                as_of=day_of(self.seed_user, as_of),
            ),
            day_of(self.seed_user, after),
        )


@pytest.fixture(name="bank")
def _bank(seed_user):
    """His bank."""
    return _Statement(seed_user)


def _says_yes(seed_user, line):
    """Press Yes on the match the page suggests for *line*."""
    scope = a_scope(seed_user)
    applied = apply_reviewed(
        ReviewedBatch(
            matches=(proposed_submission(review_set(scope).card_subject(line.id)),),
            creations=(), incomes=(), transfers=(), skips=(), consent=Consent.TICKED,
        ), scope,
    )
    assert applied.applied_count == 1
    db.session.commit()


def _is(row, status):
    """Whether *row* is at *status*."""
    return row.status_id == ref_cache.status_id(status)


def _repeating(seed_user, paychecks, amount):
    """A transfer of *amount* to savings every paycheck: its four rows, in order."""
    definition = recurring_item(
        seed_user, "transfer", EVERY_PERIOD, paychecks[0].start_date, amount,
    )
    planned = sorted(every_row_of(definition).values(), key=lambda row: row.pay_period_id)
    restate_account_opening(db.session, planned[0].to_account, day_of(seed_user, 0))
    db.session.commit()
    return planned


def test_a_second_transfer_in_one_paycheck(seed_user, paychecks, bank):
    """$150.00 to savings each paycheck, and once more on day 9, which he says when it comes.

    Checking opens with $1,000.00.  Four paychecks' transfers leave 1,000 - 4 x 150 = $400.00 at
    the fourth's end, and the fifth 1,000 - 5 x 150 = $250.00.

    Matched to the next paycheck's plan, it would have moved each later line on by one paycheck,
    and the forecast would have read $400.00 with five sent.
    """
    planned = _repeating(seed_user, paychecks, "150.00")
    assert bank.holds(55, as_of=0) == Decimal("400.00")

    first, second = bank.brings("Savings", "-150.00", 2), bank.brings("Savings", "-150.00", 9)

    assert match_on(second.id) is None
    assert bank.holds(9, as_of=9) == Decimal("850.00"), "1,000 - 150"

    extra = create_transfer(
        seed_user, seed_user["account"], planned[0].to_account, paychecks[0],
        amount=Decimal("150.00"), due_date=day_of(seed_user, 9),
    )
    db.session.commit()
    _says_yes(seed_user, second)
    later = [bank.brings("Savings", "-150.00", after) for after in (16, 30, 44)]

    assert [match_on(line.id).transfer_ids for line in (first, second, *later)] == [
        frozenset({transfer.id})
        for transfer in (planned[0], extra, *planned[1:])
    ]
    assert bank.holds(55, as_of=44) == Decimal("250.00")


def test_a_second_transfer_he_says_nothing_of(seed_user, paychecks, bank):
    """Left waiting, it may keep later lines waiting, and no line goes to another paycheck's."""
    planned = _repeating(seed_user, paychecks, "150.00")
    paycheck_of = {
        transfer.id: one.start_date for transfer, one in zip(planned, paychecks, strict=True)
    }

    lines = [bank.brings("Savings", "-150.00", after) for after in (2, 9, 16, 30, 44)]

    made = {line.posted_on: match_on(line.id) for line in lines if match_on(line.id)}
    assert day_of(seed_user, 2) in made
    for posted_on, match in made.items():
        [transfer_id] = match.transfer_ids
        assert 0 <= (posted_on - paycheck_of[transfer_id]).days < _PAYCHECK


def test_a_purchase_whose_own_line_is_still_to_come(seed_user, bank):
    """$20.00 at Food Lion is written down, and the bank shows Shell's $20.00 first.

    Matched to Shell, Food Lion's own line would be filed by its rule as another: $40.00 in
    Groceries for one shop of $20.00, and nothing left waiting.
    """
    groceries = an_envelope(seed_user)
    a_rule(seed_user, "Food Lion", template_id=groceries.template_id)
    a_rule(seed_user, "Shell", template_id=an_envelope(seed_user, name="Gas").template_id)
    a_purchase(
        seed_user, groceries, amount="20.00", description="Food Lion",
        purchased_on=day_of(seed_user, 1),
    )

    shell = bank.brings("Shell", "-20.00", 2)
    food = bank.brings("Food Lion", "-20.00", 3)

    assert [one.amount for one in events_of(groceries)] == [Decimal("20.00")]
    assert match_on(shell.id) is None and match_on(food.id) is None

    [shop] = events_of(groceries)
    matched(food, shop)

    [shop] = events_of(groceries)
    assert match_on(food.id).event_refs == frozenset({shop.ref})
    assert shop.amount == Decimal("20.00")


def test_cash_at_the_amount_of_a_transfer(seed_user, paychecks, bank):
    """$100.00 to savings each paycheck, and $100.00 from the cash machine.

    The first was matched to the bank's own word for it, so cash is known not to be the second.
    """
    planned = _repeating(seed_user, paychecks, "100.00")
    bank.brings("Online transfer", "-100.00", 2)

    cash = bank.brings("Cash machine", "-100.00", 16)

    assert match_on(cash.id) is None
    assert _is(db.session.get(Transfer, planned[1].id), StatusEnum.PROJECTED)
    assert bank.holds(16, as_of=16) == Decimal("900.00"), "1,000 - 100"

    sent = bank.brings("Online transfer", "-100.00", 30)

    assert match_on(sent.id).transfer_ids == frozenset({planned[2].id})


def test_a_shop_at_the_amount_of_a_bill(seed_user, paychecks, bank):
    """$45.00 at Food Lion, and $45.00 for water, which went to the city last paycheck."""
    groceries = an_envelope(seed_user)
    a_rule(seed_user, "Food Lion", template_id=groceries.template_id)
    water = a_transaction(seed_user, name="Water", amount="45.00")
    following = generate_row_of(water.template, paychecks[1])
    db.session.commit()
    bank.brings("City", "-45.00", 2)

    food = bank.brings("Food Lion", "-45.00", 16)

    assert _is(water, StatusEnum.DONE)
    assert _is(following, StatusEnum.PROJECTED)
    assert match_on(food.id) is None
    assert events_of(groceries) == EMPTY_TUPLE


def test_the_other_accounts_statement_comes_after(seed_user, paychecks, bank):
    """Checking's file marks a transfer paid, and savings' own file then shows the same one."""
    planned = _repeating(seed_user, paychecks, "150.00")
    savings = planned[0].to_account

    lines = [
        bank.brings("Savings", "-150.00", 2),
        bank.brings("Checking", "150.00", 2, account=savings),
    ]

    assert [match_on(line.id).transfer_ids for line in lines] == [
        frozenset({planned[0].id}), frozenset({planned[0].id}),
    ]
    assert _is(db.session.get(Transfer, planned[1].id), StatusEnum.PROJECTED)


def test_the_other_accounts_statement_comes_in_the_next_paycheck(seed_user, paychecks, bank):
    """It left checking on day 13, and savings' bank shows it on day 15.

    The next paycheck has a transfer of its own, $160.00 this time.  Money already sent is still
    what a later line shows, whichever paycheck the line is in.
    """
    planned = _repeating(seed_user, paychecks, "150.00")
    transfer_repriced_by_the_owner(planned[1], "160.00")
    db.session.commit()

    bank.brings("Savings", "-150.00", 13)
    arrived = bank.brings("Checking", "150.00", 15, account=planned[0].to_account)

    assert match_on(arrived.id).transfer_ids == frozenset({planned[0].id})
