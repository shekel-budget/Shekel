"""An opening is the balance its owner typed, and names it (step#7251).

**The rule, in one sentence.**  Adding an account, or typing its opening again, states what it
held at the close of a day, which is what a typed balance is: the opening names that balance and
holds no day and no figure of its own, and the account's typed balances are read from it on.

* :class:`TestWhatAnOpeningNames` -- which balance each act leaves the opening naming, and how
  many balances it types.
* :class:`TestTheBalancesAreReadFromIt` -- what the account's list of typed balances holds once
  its opening has moved, or been typed again.
* :class:`TestADayBeforeTheBooksOpen` -- a balance typed for one is refused (finding#1444),
  where the opening names a balance.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.account_opening import AccountOpening
from app.services import anchor_service, cash_anchor_service, pay_period_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import (
    account_opening_fact,
    cash_anchor_facts,
    earliest_assertion_day,
)
from app.services.opening_service import (
    BooksOpening,
    OpeningRestatementOutcome,
    apply_opening_restatement,
)
from app.utils.dates import display_today
from tests._test_helpers import (
    append_balance_assertion,
    create_account_via_service,
    restate_opening_equity,
    settle_instant_on,
)

from ._helpers import _ONE_DAY, _OPENED_ON_IN_SQL


@pytest.fixture(name="opened_on")
def _opened_on(seed_periods):
    """The third paycheck's first day: after the calendar begins, long before today."""
    return seed_periods[2].start_date


@pytest.fixture(name="card")
def _card(seed_user, opened_on):
    """A card added as the app adds one, owing $250.00 on *opened_on*."""
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", Decimal("-250.00"), opened_on,
    )
    db.session.commit()
    return card


def _typed(account):
    """Every balance stored for *account*, oldest typed first, as (day, figure)."""
    return [
        (row.observed_on, row.anchor_balance)
        for row in db.session.query(AccountAnchorHistory)
        .filter_by(account_id=account.id).order_by(AccountAnchorHistory.id)
    ]


def _listed(account):
    """The balances *account* is read from, in order, as (day, figure)."""
    return [
        (fact.observed_on.civil, fact.anchor_balance)
        for fact in cash_anchor_facts(account.id)
    ]


def _restated(account, day, figure, rewards=None):
    """Type *account*'s opening again through the door."""
    outcome = apply_opening_restatement(
        account=account, opening=BooksOpening(day, Decimal(figure), rewards=rewards),
    )
    db.session.commit()
    return outcome


class TestWhatAnOpeningNames:
    """One balance per statement, and the opening names it."""

    def test_adding_an_account_types_one_balance_and_names_it(self, card, opened_on):
        """$250.00 owed: one balance, and an opening holding nothing but its name."""
        balance = db.session.query(AccountAnchorHistory).filter_by(
            account_id=card.id,
        ).one()
        row = db.session.query(AccountOpening).filter_by(account_id=card.id).one()

        assert (row.balance_id, row.opened_on, row.opening_equity) == (balance.id, None, None)
        opening = account_opening_fact(card.id)
        assert (opening.balance_id, opening.opened_on, opening.opening_equity) == (
            balance.id, opened_on, Decimal("-250.00"),
        )

    def test_the_database_reads_the_same_day(self, card, opened_on):
        """The boundary's own function answers the named balance's day, moved or not."""
        in_sql = db.session.execute(sa.text(_OPENED_ON_IN_SQL), {"a": card.id}).scalar()
        assert in_sql == opened_on == account_opening_fact(card.id).opened_on

        _restated(card, opened_on - _ONE_DAY, "-250.00")

        in_sql = db.session.execute(sa.text(_OPENED_ON_IN_SQL), {"a": card.id}).scalar()
        assert in_sql == opened_on - _ONE_DAY == account_opening_fact(card.id).opened_on

    def test_the_cash_back_alone_leaves_the_balance_named(self, card, opened_on):
        """$6.37 of cash back stated on what stands: a new row, naming the same balance.

        Whatever was said of a payment against that balance still answers.
        """
        before = account_opening_fact(card.id)

        assert _restated(card, opened_on, "-250.00", Decimal("6.37")) is (
            OpeningRestatementOutcome.RESTATED
        )

        after = account_opening_fact(card.id)
        assert (after.balance_id, after.opening_rewards) == (
            before.balance_id, Decimal("6.37"),
        )
        assert after.opening_id != before.opening_id
        assert _typed(card) == [(opened_on, Decimal("-250.00"))]

    def test_a_balance_he_typed_already_is_named_and_not_copied(self, card, opened_on):
        """Typed as a balance for ten days on, then stated as the opening: one balance of it."""
        later = opened_on + timedelta(days=10)
        balance = append_balance_assertion(
            db.session, card, Decimal("-90.00"), settle_instant_on(later),
        )
        db.session.commit()

        _restated(card, later, "-90.00")

        assert account_opening_fact(card.id).balance_id == balance.id
        assert _typed(card) == [(opened_on, Decimal("-250.00")), (later, Decimal("-90.00"))]


class TestTheBalancesAreReadFromIt:
    """The list starts at the opening's own balance."""

    def test_an_opening_moves_later_past_its_own_balance(self, card, opened_on):
        """Owing $250.00 on one day, then: no, it opened five days later owing $300.00.

        The $250.00 is what the first opening said, so it stands in no one's way and is read no
        more: the card owes $300.00 at the close of its opening day, and every day before.
        """
        later = opened_on + timedelta(days=5)
        assert earliest_assertion_day(card.id) is None

        assert _restated(card, later, "-300.00") is OpeningRestatementOutcome.RESTATED

        assert _listed(card) == [(later, Decimal("-300.00"))]
        ctx = BalanceContext.build(card.user_id, as_of=display_today())
        assert cash_balance_at(card, ctx, later) == Decimal("-300.00")
        assert cash_balance_at(card, ctx, opened_on) == Decimal("-300.00")

    def test_an_opening_moved_earlier_keeps_the_balance_it_had(self, card, opened_on):
        """Owing $250.00 on one day, and $100.00 ten days before it: both are balances he read.

        $100.00 owed from the earlier day, and the later balance sets the card to $250.00.
        """
        earlier = opened_on - timedelta(days=10)

        _restated(card, earlier, "-100.00")

        assert _listed(card) == [
            (earlier, Decimal("-100.00")), (opened_on, Decimal("-250.00")),
        ]
        ctx = BalanceContext.build(card.user_id, as_of=display_today())
        assert cash_balance_at(card, ctx, opened_on - _ONE_DAY) == Decimal("-100.00")
        assert cash_balance_at(card, ctx, opened_on) == Decimal("-250.00")

    def test_a_figure_typed_again_for_the_same_day_replaces_the_first(self, card, opened_on):
        """$250.00, then $240.00 for the same day: the first is stored, and read no more."""
        _restated(card, opened_on, "-240.00")

        assert _typed(card) == [
            (opened_on, Decimal("-250.00")), (opened_on, Decimal("-240.00")),
        ]
        assert _listed(card) == [(opened_on, Decimal("-240.00"))]
        assert account_opening_fact(card.id).opening_equity == Decimal("-240.00")

    def test_a_balance_typed_after_it_still_bounds_the_opening(self, card, opened_on):
        """One he typed ten days on is no opening's: the books may not open past it."""
        checked = opened_on + timedelta(days=10)
        append_balance_assertion(
            db.session, card, Decimal("-90.00"), settle_instant_on(checked),
        )
        db.session.commit()

        assert earliest_assertion_day(card.id) == checked
        with pytest.raises(ValidationError, match="already recorded a balance"):
            _restated(card, checked + _ONE_DAY, "-80.00")


class TestADayBeforeTheBooksOpen:
    """A balance typed for a day the account was not open yet is refused, and says what to do."""

    def test_it_is_refused_and_nothing_is_typed(self, card, opened_on):
        """One day before: refused by both days, with the way to say it."""
        with pytest.raises(ValidationError) as refused:
            cash_anchor_service.apply_anchor_true_up(
                account=card, new_balance=Decimal("-10.00"),
                observed_on=opened_on - _ONE_DAY,
            )

        assert str(refused.value) == (
            f"You cannot enter a balance for {(opened_on - _ONE_DAY).isoformat()}: this "
            f"account's books open on {opened_on.isoformat()}.  To say what it held before "
            "that, change when its books opened, on the account's Edit page."
        )
        assert _typed(card) == [(opened_on, Decimal("-250.00"))]

    def test_the_day_the_books_opened_is_taken(self, card, opened_on):
        """The bound from its other side, and the first day the form offers."""
        assert anchor_service.earliest_observable_day(card) == opened_on
        assert anchor_service.observation_day_for(card, opened_on).civil_day == opened_on

    def test_where_nobody_typed_the_opening_it_is_taken_and_read(self, card, opened_on):
        """An opening the app worked out names no balance, and leaves out none (step#7251).

        $10.00 owed is typed for the day before: listed with the $250.00, and what the card
        reads that day.  The form offers the day, back to the first paycheck's.
        """
        earlier = opened_on - _ONE_DAY
        restate_opening_equity(db.session, card, Decimal("-250.00"))
        db.session.commit()
        assert account_opening_fact(card.id).balance_id is None

        cash_anchor_service.apply_anchor_true_up(
            account=card, new_balance=Decimal("-10.00"), observed_on=earlier,
        )

        assert _listed(card) == [
            (earlier, Decimal("-10.00")), (opened_on, Decimal("-250.00")),
        ]
        ctx = BalanceContext.build(card.user_id, as_of=display_today())
        assert cash_balance_at(card, ctx, earlier) == Decimal("-10.00")
        assert cash_balance_at(card, ctx, opened_on) == Decimal("-250.00")
        assert anchor_service.earliest_observable_day(card) == (
            pay_period_service.earliest_recordable_day(card.user_id)
        ) < opened_on

    def test_the_calendars_own_first_day_still_bounds_it(self, card, seed_periods):
        """Books opened before his first paycheck: the paycheck is the later day, and bounds."""
        first = seed_periods[0].start_date
        _restated(card, first - timedelta(days=30), "-20.00")

        assert anchor_service.earliest_observable_day(card) == first
        with pytest.raises(ValidationError):
            anchor_service.observation_day_for(card, first - _ONE_DAY)
