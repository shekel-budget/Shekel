"""What a transfer's form shows of which goals it is for, and what a save of it states.

step#7072's task#7661, **ruling#7655**: :mod:`app.services.goal_box`.  Savings is Emergency
Fund's, which has everything the other goals do not, beside Homeschool and Roof.
"""

import re
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.savings_goal import SavingsGoal
from app.models.ended_accounts import TransferEndedAccounts
from app.services.goal_box import (
    SideSaid,
    box_of,
    goal_boxes,
    goals_stated,
    in_words,
    refuse_goals_over_its_price,
)
from app.services.goal_splits import PartWanted, parts_named
from app.services.template_amount_service import set_amount
from tests._cards import add_card
from tests._empty import EMPTY_DICT
from tests._goal_splits import a_goal, a_named_goal, a_split
from tests._recurring_items import recurring_item
from tests._test_helpers import (
    create_loan_account,
    create_savings_account,
    freeze_today,
    make_loan_payment_template,
    rebuild_calendar,
)
from tests.oracles.recurrence_baseline import MONTHLY

_JAN_8, _JAN_10 = date(2026, 1, 8), date(2026, 1, 10)
_MAY_31, _JUN_1 = date(2026, 5, 31), date(2026, 6, 1)


class _Savings(NamedTuple):
    """The account and its goals."""

    account: Account
    emergency: SavingsGoal
    homeschool: SavingsGoal
    roof: SavingsGoal


@pytest.fixture(name="savings")
def _savings(seed_user):
    """Savings, and what it is saved for."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("900.00"))
    return _Savings(
        account, a_goal(account, "Emergency Fund"), a_named_goal(account, "Homeschool"),
        a_named_goal(account, "Roof"),
    )


def _part(goal, amount=None):
    """*goal*'s part: *amount*, or what is left."""
    return PartWanted(goal.id, None if amount is None else Decimal(amount))


class TestTheBox:
    """What it shows for what a transfer names."""

    def test_one_naming_nothing_shows_the_goal_with_everything_else(self, savings):
        """It is Emergency Fund's, by ruling#7655's 4A."""
        box = box_of(savings[1:], ())

        assert box.all_to == box.left_to == savings.emergency
        assert not box.is_split
        assert box.parts == (_part(savings.emergency),)

    def test_one_for_a_goal_shows_it(self, savings):
        """What a split would leave is still Emergency Fund's, if he splits it now."""
        box = box_of(savings[1:], [_part(savings.homeschool)])

        assert (box.all_to, box.left_to) == (savings.homeschool, savings.emergency)
        assert box.parts == (_part(savings.homeschool),)

    @pytest.mark.parametrize("last", ["emergency", "roof"])
    def test_one_split(self, savings, last):
        """$50.00 for Homeschool, and what is left for the goal it says."""
        named = [_part(savings.homeschool, "50.00"), _part(getattr(savings, last))]

        box = box_of(savings[1:], named)

        assert box.is_split and box.all_to is None
        assert box.amounts == {savings.homeschool.id: Decimal("50.00")}
        assert box.left_to == getattr(savings, last)
        assert set(box.parts) == set(named)

    def test_one_split_with_nothing_said_of_the_rest(self, savings):
        """What $50.00 leaves is nobody's by name, so Emergency Fund's."""
        box = box_of(savings[1:], [_part(savings.homeschool, "50.00")])

        assert box.left_to == savings.emergency

    def test_one_whose_goal_was_given_everything_else_since(self, savings):
        """$50.00 for Homeschool and the rest Homeschool's too: all of it is Homeschool's."""
        savings.emergency.takes_the_rest = False
        savings.homeschool.takes_the_rest = True

        box = box_of(savings[1:], [_part(savings.homeschool, "50.00")])

        assert box.all_to == savings.homeschool and not box.is_split
        assert box.parts == (_part(savings.homeschool),)

    def test_a_deleted_goal_is_not_on_it(self, savings):
        """Roof is deleted, and its part with it: all of it is Emergency Fund's again."""
        box = box_of(savings[1:3], [_part(savings.roof, "50.00")])

        assert box.all_to == savings.emergency and not box.is_split

    def test_where_no_goal_has_everything_else(self, savings):
        """A transfer naming nothing is no goal's, and neither is what a split leaves."""
        box = box_of(savings[2:], ())
        split = box_of(savings[2:], [_part(savings.roof, "50.00")])

        assert box.all_to is None and not box.parts
        assert split.left_to is None and split.parts == (_part(savings.roof, "50.00"),)


class TestInWords:
    """What the form's list of planned changes says of each."""

    def test_one_goals(self, savings):
        """All of it, whether the split says so or it is Emergency Fund's by naming nothing."""
        assert in_words(box_of(savings[1:], ())) == "all of it for Emergency Fund"
        assert in_words(box_of(savings[1:], [_part(savings.roof)])) == "all of it for Roof"

    def test_split(self, savings):
        """Each amount by its goal's name, in the order the form lists them, then the rest.

        Not the order the goals were made in, which is the other way round here.
        """
        named = [
            _part(savings.roof, "1250.00"), _part(savings.homeschool, "50.5"),
            _part(savings.emergency),
        ]

        assert in_words(box_of(savings[:0:-1], named)) == (
            "$50.50 for Homeschool, $1,250.00 for Roof and what is left for Emergency Fund"
        )

    def test_where_no_goal_has_everything_else(self, savings):
        """All of it, or what a split leaves, is no goal's."""
        split = box_of(savings[2:], [_part(savings.roof, "50.00")])

        assert in_words(box_of(savings[2:], ())) == "no goal"
        assert in_words(split) == "$50.00 for Roof and what is left for no goal"


class TestWhichAccountsHaveOne:
    """**ruling#7655**: only where the account has more than one goal."""

    def test_more_than_one_goal(self, seed_user, savings):
        """The house fund has one goal, Checking none, and a card's goals hold no money."""
        house = create_savings_account(seed_user, db.session, "House fund", Decimal("5.00"))
        a_goal(house, "Deck")
        card = add_card(seed_user, "Capital One")
        for name in ("Pay it off", "Pay half"):
            a_named_goal(card, name)

        boxes = goal_boxes([savings.account, house, card, seed_user["account"]], {})

        assert boxes.keys() == {savings.account.id}
        assert set(boxes[savings.account.id].goals) == set(savings[1:])

    def test_a_deleted_goal_is_not_counted(self, savings):
        """One left of the three."""
        savings.homeschool.is_active = savings.roof.is_active = False

        assert goal_boxes([savings.account], {}) == EMPTY_DICT

    def test_each_shows_what_is_named_there(self, savings):
        """What the transfer names, by the account's id."""
        named = {savings.account.id: [_part(savings.roof)]}

        assert goal_boxes([savings.account], named)[savings.account.id].all_to == savings.roof


class TestASave:
    """What it states of the side the money goes to."""

    @staticmethod
    def _stated(savings, parts, held=None):
        """The parts it states there; ``"-"`` where it says nothing of the side.

        *held* is the split the transfer names before it, for one that is on Savings already.
        """
        stated = goals_stated(
            {"to_goal_split_id": SideSaid(savings.account, parts)},
            {} if held is None else {"to_goal_split_id": (savings.account.id, *held)},
        )
        return set(parts_named(stated["to_goal_split_id"])) if stated else "-"

    def test_a_new_one_names_the_goal_shown(self, savings):
        """Emergency Fund by name, though naming nothing would be its too (a Decision)."""
        shown = _part(savings.emergency)

        assert self._stated(savings, (shown,)) == {shown}

    def test_a_page_that_did_not_ask(self, savings):
        """Nothing is said, whatever it names."""
        assert self._stated(savings, None) == self._stated(savings, None, (None,)) == "-"

    def test_one_naming_nothing_saved_as_drawn(self, savings):
        """Its box shows Emergency Fund, and it goes on naming nothing."""
        assert self._stated(savings, (_part(savings.emergency),), (None,)) == "-"

    @pytest.mark.parametrize("amount", [None, "50.00"])
    def test_one_for_a_goal_saved_as_drawn(self, savings, amount):
        """All of it, or $50.00 with nothing said of the rest, which the box shows as said."""
        held = a_split(savings.account, (savings.homeschool, amount)).id
        shown = box_of(savings[1:], parts_named(held)).parts

        assert self._stated(savings, shown, (held,)) == "-"

    def test_changed(self, savings):
        """From Homeschool's to $50.00 of it and the rest Emergency Fund's."""
        held = a_split(savings.account, (savings.homeschool, None)).id
        typed = (_part(savings.homeschool, "50.00"), _part(savings.emergency))

        assert self._stated(savings, typed, (held,)) == set(typed)

    def test_back_to_the_goal_with_everything_else(self, savings):
        """It names Emergency Fund then, which its box shows."""
        held = a_split(savings.account, (savings.homeschool, None)).id

        assert self._stated(savings, (_part(savings.emergency),), (held,)) == {
            _part(savings.emergency),
        }

    def test_no_goal_where_none_has_everything_else(self, savings):
        """Emergency Fund is deleted: Homeschool's is no goal's now, which is said by None."""
        savings.emergency.is_active = False
        held = a_split(savings.account, (savings.homeschool, None)).id

        assert goals_stated(
            {"to_goal_split_id": SideSaid(savings.account, ())},
            {"to_goal_split_id": (savings.account.id, held)},
        ) == {"to_goal_split_id": None}

    def test_sent_from_another_account_the_goal_shown_is_named(self, seed_user, savings):
        """It is new to Savings, so its box is a new transfer's."""
        shown = _part(savings.emergency)

        stated = goals_stated(
            {"to_goal_split_id": SideSaid(savings.account, (shown,))},
            {"to_goal_split_id": (seed_user["account"].id, None)},
        )

        assert set(parts_named(stated["to_goal_split_id"])) == {shown}

    def test_a_goal_deleted_while_the_page_was_open(self, savings):
        """Its box still lists Roof: the save is refused, naming the goal's row."""
        savings.roof.is_active = False
        db.session.flush()

        with pytest.raises(NotFoundError, match=f"No savings goal {savings.roof.id} "):
            self._stated(savings, (_part(savings.roof),))


class TestPartsOverWhatItMoves:
    """$250.00 on the 8th of each month from Jan 8, $50.00 of it for Homeschool; today is Jan 10.
    """

    @pytest.fixture(name="put_by")
    def _put_by(self, monkeypatch, seed_user):
        """The repeat."""
        freeze_today(monkeypatch, _JAN_10)
        rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)
        repeat = recurring_item(seed_user, "transfer", MONTHLY, _JAN_8, "250.00")
        savings = repeat.newest_to_account
        repeat.to_goal_split_id = a_split(
            savings, (a_named_goal(savings, "Homeschool"), "50.00"),
        ).id
        return repeat

    @pytest.mark.parametrize("since", [_JAN_10, _JUN_1, date(2027, 1, 1)])
    def test_no_more_than_it(self, put_by, since):
        """$50.00 from Jun 1 is all of it."""
        set_amount(put_by, Decimal("50.00"), effective_on=_JUN_1)

        assert refuse_goals_over_its_price(put_by, since) is None

    def test_a_price_later_than_the_save(self, put_by):
        """$40.00 from Jun 1: the refusal says the day, since the page shows $250.00."""
        set_amount(put_by, Decimal("40.00"), effective_on=_JUN_1)

        with pytest.raises(ValidationError, match=re.escape(
            "The goals' parts come to $50.00, more than the transfer's $40.00 from Jun 1, 2026."
        )):
            refuse_goals_over_its_price(put_by, _JAN_10)

    def test_the_price_on_the_day_of_the_save(self, put_by):
        """The amount he typed is the one on the page: no day is said."""
        set_amount(put_by, Decimal("40.00"), effective_on=_JUN_1)

        with pytest.raises(ValidationError, match=re.escape("the transfer's $40.00. Lower")):
            refuse_goals_over_its_price(put_by, _JUN_1)

    def test_a_price_there_was_until_then(self, put_by):
        """$40.00 until May 31 is no part of a save from Jun 1."""
        set_amount(put_by, Decimal("40.00"), effective_on=_JAN_10)
        set_amount(put_by, Decimal("60.00"), effective_on=_JUN_1)

        assert refuse_goals_over_its_price(put_by, _JUN_1) is None

    def test_goals_that_change_later_than_the_save(self, put_by):
        """None are named until May 31, when $250.00 is too little for the $300.00 named after."""
        savings = put_by.newest_to_account
        put_by.to_goal_split_id = a_split(
            savings, (a_named_goal(savings, "Roof"), "300.00"),
        ).id
        put_by.ended_accounts.append(TransferEndedAccounts(
            until_day=_MAY_31, from_account_id=put_by.newest_from_account_id,
            to_account_id=put_by.newest_to_account_id,
        ))

        with pytest.raises(ValidationError, match=re.escape(
            "come to $300.00, more than the transfer's $250.00 from Jun 1, 2026."
        )):
            refuse_goals_over_its_price(put_by, _JAN_10)

    def test_one_whose_amount_is_worked_out(self, seed_user, put_by):
        """Out of Savings into a loan, which works out what is due: nothing is asked of it.

        It was $40.00 a month before the loan did, and holds that price still.
        """
        loan = create_loan_account(seed_user, db.session)
        payment = make_loan_payment_template(db.session, seed_user, loan, amount="40.00")
        savings = put_by.newest_to_account
        payment.newest_from_account_id = savings.id
        payment.from_goal_split_id = put_by.to_goal_split_id

        assert refuse_goals_over_its_price(payment, _JAN_10) is None
