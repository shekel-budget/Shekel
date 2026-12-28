"""A card's books open holding its cash back, on the opening record (step#1038, task#5574).

**The rule, in one sentence** (ruling#5567).  The cash back a credit card held
at the close of its books' opening day is the second quantity of the one fact
an opening states, so it is appended, compared and restated with the day and
the capital, and no account but a card may state one.

* :class:`TestTheFigureIsPartOfTheOpening` -- the one writer's
  did-this-change compare reads the figure: a new figure on the same day and
  capital appends, the same one again changes nothing, and clearing it
  appends "not stated" while the stated row survives.
* :class:`TestOnlyACardStatesOne` -- the door refuses a stated figure on an
  account that is not revolving, at both events that reach it (a restatement
  and an origination), before anything is staged; an unstated figure passes
  on any account.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app import ref_cache
from app.enums import AcctTypeEnum
from app.exceptions import ValidationError
from app.extensions import db as _db
from app.services import account_service
from app.services.cash_ledger import account_opening_fact
from app.services.opening_service import (
    BooksOpening,
    OpeningRestatementOutcome,
    apply_opening_restatement,
)
from tests._test_helpers import create_account_of_type

from ._helpers import _cash_account, _opening_count

#: The refusal the door gives a stated figure off a card, $6.37 entered.
_OFF_A_CARD = (
    "Only a credit card holds cash back, and this account is not one: "
    "leave its cash back blank ($6.37 was entered)."
)


def _card(seed_user, db, name="Visa"):
    """Return a fresh Credit Card owing $250.00, its books opened unstated."""
    return create_account_of_type(
        seed_user, db.session, "Credit Card", name,
        anchor_balance=Decimal("-250.00"),
    )


def _stated_figures(db, account):
    """Return every opening row's cash back for *account*, oldest recorded first."""
    return list(db.session.execute(sa.text(
        "SELECT opening_rewards FROM budget.account_openings "
        "WHERE account_id = :a ORDER BY id"
    ), {"a": account.id}).scalars())


def _restating(account, figure, *, day_shift=0):
    """Restate *account*'s books on its governing day (shifted) and capital, stating *figure*.

    Committed, as the route does.
    """
    standing = account_opening_fact(account.id)
    outcome = apply_opening_restatement(
        account=account,
        opening=BooksOpening(
            standing.opened_on + timedelta(days=day_shift),
            standing.opening_equity,
            rewards=figure,
        ),
    )
    _db.session.commit()
    return outcome


class TestTheFigureIsPartOfTheOpening:
    """The compare, the append and the restatement history all carry the figure."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_new_figure_on_the_same_day_and_capital_appends(
        self, app, db, seed_user,
    ):
        """$6.37 stated on the standing day and capital: one row appended, governing.

        The day and the capital are what they were, so before the figure was
        part of the compare this restatement was answered "nothing changed"
        and the figure was lost.
        """
        with app.app_context():
            card = _card(seed_user, db)
            before = account_opening_fact(card.id)
            rows = _opening_count(card)

            assert _restating(card, Decimal("6.37")) is OpeningRestatementOutcome.RESTATED

            after = account_opening_fact(card.id)
            assert _opening_count(card) == rows + 1
            assert (after.opened_on, after.opening_equity, after.opening_rewards) == (
                before.opened_on, before.opening_equity, Decimal("6.37"),
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_the_same_figure_again_changes_nothing(
        self, app, db, seed_user,
    ):
        """$6.37 stated twice: the second is the opening that stands, and appends nothing."""
        with app.app_context():
            card = _card(seed_user, db)
            assert _restating(card, Decimal("6.37")) is OpeningRestatementOutcome.RESTATED
            rows = _opening_count(card)

            assert _restating(card, Decimal("6.37")) is OpeningRestatementOutcome.UNCHANGED
            assert _opening_count(card) == rows

    @pytest.mark.usefixtures("seed_periods")
    def test_clearing_the_figure_appends_not_stated_and_the_stated_row_survives(
        self, app, db, seed_user,
    ):
        """$6.37, then cleared: the governing figure is None and the $6.37 row is still there."""
        with app.app_context():
            card = _card(seed_user, db)
            assert _restating(card, Decimal("6.37")) is OpeningRestatementOutcome.RESTATED

            assert _restating(card, None) is OpeningRestatementOutcome.RESTATED

            assert account_opening_fact(card.id).opening_rewards is None
            assert _stated_figures(db, card)[-2:] == [Decimal("6.37"), None]

    @pytest.mark.usefixtures("seed_periods")
    def test_restating_the_day_carries_the_figure_it_is_given(
        self, app, db, seed_user,
    ):
        """$6.37 stated, then the day moved a day earlier with $6.37: both move together.

        One row holds the day and the figure, so the governing opening is the
        new day holding the same capital and the same cash back.
        """
        with app.app_context():
            card = _card(seed_user, db)
            standing = account_opening_fact(card.id)
            assert _restating(card, Decimal("6.37")) is OpeningRestatementOutcome.RESTATED

            assert (
                _restating(card, Decimal("6.37"), day_shift=-1)
                is OpeningRestatementOutcome.RESTATED
            )

            after = account_opening_fact(card.id)
            assert (after.opened_on, after.opening_equity, after.opening_rewards) == (
                standing.opened_on - timedelta(days=1),
                standing.opening_equity,
                Decimal("6.37"),
            )


class TestOnlyACardStatesOne:
    """The one writer refuses a stated figure off a card, at both events."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_restatement_of_checking_stating_cash_back_is_refused(
        self, app, db, seed_user,
    ):
        """Checking, $6.37 of cash back: refused by name, nothing appended or staged."""
        with app.app_context():
            checking = _cash_account(seed_user, "Refused")
            rows = _opening_count(checking)

            with pytest.raises(ValidationError) as refused:
                _restating(checking, Decimal("6.37"))

            assert str(refused.value) == _OFF_A_CARD
            assert not db.session.new
            assert _opening_count(checking) == rows

    @pytest.mark.usefixtures("db", "seed_periods")
    def test_checking_unstated_passes_the_door(
        self, app, seed_user,
    ):
        """Checking, cash back unstated, on its standing opening: what already stands."""
        with app.app_context():
            checking = _cash_account(seed_user, "Unstated")
            # The factory's own row names no balance, so the first is the owner's word.
            assert _restating(checking, None) is OpeningRestatementOutcome.RESTATED
            assert _restating(checking, None) is OpeningRestatementOutcome.UNCHANGED

    @pytest.mark.usefixtures("seed_periods_today")
    def test_creating_a_card_states_its_figure_on_its_opening_day(
        self, app, db, seed_user,
    ):
        """A card created owing $100.00 with $6.37 of cash back: its books open holding both."""
        with app.app_context():
            card = account_service.create_account(account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=ref_cache.acct_type_id(AcctTypeEnum.CREDIT_CARD),
                name="New Visa",
                anchor_balance=Decimal("-100.00"),
                opening_rewards=Decimal("6.37"),
            ))
            db.session.commit()

            opening = account_opening_fact(card.id)
            assert (opening.opening_equity, opening.opening_rewards) == (
                Decimal("-100.00"), Decimal("6.37"),
            )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_creating_checking_with_cash_back_is_refused(
        self, app, db, seed_user,
    ):
        """Checking created with $6.37 of cash back: refused by name, its opening never staged."""
        with app.app_context():
            with pytest.raises(ValidationError) as refused:
                account_service.create_account(account_service.AccountSpec(
                    user_id=seed_user["user"].id,
                    account_type_id=ref_cache.acct_type_id(AcctTypeEnum.CHECKING),
                    name="Second Checking",
                    anchor_balance=Decimal("100.00"),
                    opening_rewards=Decimal("6.37"),
                ))

            assert str(refused.value) == _OFF_A_CARD
            db.session.rollback()
