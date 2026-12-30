"""Which goal a transfer is for, as each of its pages asks and saves it.

step#7072's task#7661, **ruling#7654** and **ruling#7655**.  Savings is Emergency Fund's, which
has everything the other goals do not, beside Homeschool and Roof.  The repeat is $250.00 on the
8th of each month from Jan 8 into it; paydays are every second Friday from Nov 28, 2025, and today
is Jan 10, so Jan 8's is overdue.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.account import Account
from app.models.savings_goal import SavingsGoal
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services.definition_goals import goals_of
from app.services.template_amount_service import set_amount
from app.utils.by_day import ByDay
from tests._definition_edits import as_flashed, post_edit, save_edit
from tests._empty import EMPTY_LIST
from tests._goal_splits import a_goal, a_named_goal, a_split, goal_fields, parts_by_name
from tests._held_clock import signed_in_on
from tests._other_user_fixtures import add_other_owner
from tests._recurring_items import empty_savings, recurring_item, row_answering
from tests._settle_days import undo_payment
from tests._test_helpers import create_savings_account, rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY

_JAN_8, _FEB_8, _APR_8 = date(2026, 1, 8), date(2026, 2, 8), date(2026, 4, 8)
_GONE = as_flashed("A goal picked here no longer exists, so nothing was saved.").decode()
_OVER = "The goals' parts come to $300.00, more than the transfer's $250.00."


class _World(NamedTuple):
    """The repeat, the account it goes to, and that account's goals."""

    repeat: TransferTemplate
    savings: Account
    emergency: SavingsGoal
    homeschool: SavingsGoal
    roof: SavingsGoal


@pytest.fixture(name="world")
def _world(auth_client, seed_user):
    """All of it, naming no goal yet, on Jan 10."""
    rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)
    repeat = recurring_item(seed_user, "transfer", MONTHLY, _JAN_8, "250.00")
    savings = repeat.newest_to_account
    world = _World(
        repeat, savings, a_goal(savings, "Emergency Fund"),
        a_named_goal(savings, "Homeschool"), a_named_goal(savings, "Roof"),
    )
    db.session.commit()
    with signed_in_on(auth_client, date(2026, 1, 10)):
        yield world


def _for_homeschool(world):
    """The page's box, on Homeschool."""
    return goal_fields("to", world.savings, world.homeschool, left_to=world.emergency)


def _split(world, homeschool, roof=""):
    """The box split: what is typed for Homeschool and Roof, and the rest Emergency Fund's."""
    return goal_fields(
        "to", world.savings, "split", (world.homeschool, homeschool), (world.roof, roof),
        left_to=world.emergency,
    )


def _drawn(world):
    """The box as it is drawn for a transfer that names nothing."""
    return goal_fields("to", world.savings, world.emergency, left_to=world.emergency)


def _for(row):
    """What *row*, a transfer or a definition, is for of the account its money goes to."""
    db.session.expire_all()
    return parts_by_name(row.to_goal_split_id)


def _is_called(world, name):
    """Whether the repeat is stored under *name*."""
    return db.session.query(TransferTemplate).filter_by(
        id=world.repeat.id, name=name,
    ).count() == 1


def _named_by_day(world, *days):
    """What the repeat's transfer for each of *days* is for."""
    return [_for(row_answering(world.repeat, day)) for day in days]


class TestANewTransfer:
    """The form it is typed in."""

    @staticmethod
    def _made(client, seed_user, world, *, unit="", **typed):
        """Post it, and answer (the page, the definition made or None, its transfers)."""
        page = client.post("/transfers", data={
            "name": "To Savings", "amount": "250.00",
            "from_account_id": seed_user["account"].id, "to_account_id": world.savings.id,
            "category_id": seed_user["categories"]["Rent"].id,
            "recurrence_unit": unit,
            "start_period_id": db.session.query(Transfer).first().pay_period_id,
        } | typed, follow_redirects=True).get_data(as_text=True)
        made = db.session.query(TransferTemplate).filter_by(name="To Savings").one_or_none()
        return page, made, EMPTY_LIST if made is None else db.session.query(
            Transfer).filter_by(transfer_template_id=made.id).all()

    @pytest.mark.parametrize("says", ["one goal", "a split", "the goal it opens on"])
    def test_one_that_does_not_repeat(self, auth_client, seed_user, world, says):
        """It and its definition name what the box says, Emergency Fund too (a Decision)."""
        fields, expected = {
            "one goal": (_for_homeschool(world), {"Homeschool": None}),
            "a split": (_split(world, "50.00"), {
                "Homeschool": Decimal("50.00"), "Emergency Fund": None,
            }),
            "the goal it opens on": (_drawn(world), {"Emergency Fund": None}),
        }[says]

        _page, made, (xfer,) = self._made(auth_client, seed_user, world, **fields)

        assert _for(made) == _for(xfer) == expected

    def test_out_of_one_and_into_another(self, auth_client, seed_user, world):
        """$250.00 from the house fund's Deck to Homeschool: each account's box is its own."""
        house = create_savings_account(seed_user, db.session, "House fund", Decimal("900.00"))
        a_goal(house, "Repairs")
        deck = a_named_goal(house, "Deck")
        db.session.commit()

        _page, made, (xfer,) = self._made(
            auth_client, seed_user, world, from_account_id=house.id,
            **goal_fields("from", house, deck), **_for_homeschool(world),
        )

        for row in (made, xfer):
            assert _for(row) == {"Homeschool": None}
            assert parts_by_name(row.from_goal_split_id) == {"Deck": None}

    def test_the_box_of_an_account_he_did_not_choose(self, auth_client, seed_user, world):
        """The page holds one for Savings while To is the house fund, with one goal."""
        house = empty_savings(seed_user, "House fund")

        _page, made, (xfer,) = self._made(
            auth_client, seed_user, world, to_account_id=house.id, **_for_homeschool(world),
        )

        assert _for(made) is _for(xfer) is None

    @pytest.mark.parametrize("says", ["more than it moves", "no amount", "a deleted goal",
                                      "a goal of somebody else's"])
    def test_one_it_refuses(self, auth_client, seed_user, world, says):
        """The page says why, and nothing is made."""
        if says == "a deleted goal":
            world.homeschool.is_active = False
        their_goal = a_goal(empty_savings({"user": add_other_owner()}, "Theirs"), "Trip")
        db.session.commit()
        fields, answer = {
            "more than it moves": (_split(world, "200.00", "100.00"), as_flashed(_OVER).decode()),
            "no amount": (_split(world, "fifty"), "part as an amount, like 50.00."),
            "a deleted goal": (_for_homeschool(world), _GONE),
            "a goal of somebody else's": (goal_fields("to", world.savings, their_goal), _GONE),
        }[says]

        page, made, _rows = self._made(auth_client, seed_user, world, **fields)

        assert answer in page
        assert made is None


class TestTheRepeatsEdit:
    """Its form, whose goals change from the day its amount does."""

    @pytest.mark.parametrize(("effective_from", "expected"), [
        ("", [None, {"Homeschool": None}, {"Homeschool": None}]),
        ("2026-03-01", [None, None, {"Homeschool": None}]),
    ])
    def test_from_a_day(self, auth_client, world, effective_from, expected):
        """From today where no day is typed, as its amount would be; so January's is as it was."""
        save_edit(
            auth_client, world.repeat, effective_from=effective_from, **_for_homeschool(world),
        )

        assert _named_by_day(world, _JAN_8, _FEB_8, _APR_8) == expected
        assert _for(world.repeat) == {"Homeschool": None}

    def test_a_rename_with_the_box_as_drawn(self, auth_client, world):
        """It named nothing, and goes on naming nothing."""
        save_edit(auth_client, world.repeat, name="Put by", **_drawn(world))

        assert _is_called(world, "Put by")
        assert _for(world.repeat) is None

    def _put_by(self, world, amount):
        """Have the repeat put *amount* in Homeschool since Nov 28, and its transfers too."""
        split = a_split(world.savings, (world.homeschool, amount), (world.emergency, None))
        world.repeat.to_goal_split_id = split.id
        for day in (_JAN_8, _FEB_8, _APR_8):
            row_answering(world.repeat, day).to_goal_split_id = split.id
        db.session.commit()

    def test_an_amount_below_the_parts(self, auth_client, world):
        """$40.00 a month is less than Homeschool's $50.00: nothing is saved."""
        self._put_by(world, "50.00")

        page = post_edit(
            auth_client, world.repeat, name="Put by", amount="40.00", **_split(world, "50.00"),
        ).get_data(as_text=True)

        assert as_flashed(
            "The goals' parts come to $50.00, more than the transfer's $40.00. Lower a part, or "
            "raise the amount."
        ).decode() in page
        assert _is_called(world, "Rent")

    def test_an_amount_below_the_parts_from_later(self, auth_client, world):
        """It is $40.00 from Jun 1 already: $50.00 for Homeschool from today is refused then."""
        set_amount(world.repeat, Decimal("40.00"), effective_on=date(2026, 6, 1))
        db.session.commit()

        page = post_edit(
            auth_client, world.repeat, **_split(world, "50.00"),
        ).get_data(as_text=True)

        assert "$40.00 from Jun 1, 2026." in page
        assert _for(world.repeat) is None

    def test_a_rename_is_not_answered_with_it(self, auth_client, world):
        """The parts were too much before the save, which says nothing of either."""
        self._put_by(world, "300.00")

        save_edit(auth_client, world.repeat, name="Put by", **_split(world, "300.00"))

        assert _is_called(world, "Put by")

    def test_a_goal_deleted_while_the_page_was_open(self, auth_client, world):
        """Its page listed Homeschool: nothing is saved, and it is sent back to look again."""
        world.homeschool.is_active = False
        db.session.commit()

        page = post_edit(
            auth_client, world.repeat, name="Put by", **_for_homeschool(world),
        ).get_data(as_text=True)

        assert _GONE in page
        assert _is_called(world, "Rent")


def _press(client, xfer, **typed):
    """Save *xfer*'s popup with its version, and *typed*."""
    return client.patch(
        f"/transfers/instance/{xfer.id}", data={"version_id": xfer.version_id} | typed,
    )


def _pay(xfer):
    """Mark it Paid."""
    transfer_service.settle_transfer(xfer.id, xfer.user_id)
    db.session.commit()


class TestTheTransfersPopup:
    """One transfer's own, planned or paid."""

    @pytest.fixture(name="february")
    def _february(self, world):
        """February's of the repeat."""
        return row_answering(world.repeat, _FEB_8)

    def test_it_keeps_his_pick(self, auth_client, world, february):
        """February's is Homeschool's, and stays so when the repeat is made Roof's after."""
        assert _press(auth_client, february, **_for_homeschool(world)).status_code == 200
        assert february.is_override
        assert _named_by_day(world, _JAN_8, _FEB_8, _APR_8) == [None, {"Homeschool": None}, None]

        save_edit(auth_client, world.repeat, **goal_fields("to", world.savings, world.roof))

        assert _named_by_day(world, _FEB_8, _APR_8) == [{"Homeschool": None}, {"Roof": None}]

    def test_a_note_with_the_box_as_drawn(self, auth_client, world, february):
        """It names nothing still, and follows its repeat still."""
        assert _press(auth_client, february, notes="tax", **_drawn(world)).status_code == 200

        assert _for(february) is None and february.notes == "tax"
        assert not february.is_override

    def test_a_paid_one(self, auth_client, world, february):
        """Which goal it was for is open once it is paid, and its payment undone leaves it."""
        _pay(february)

        assert _press(
            auth_client, february, **_split(world, "50.00", "25.00"),
        ).status_code == 200
        expected = {
            "Homeschool": Decimal("50.00"), "Roof": Decimal("25.00"), "Emergency Fund": None,
        }
        assert _for(february) == expected

        undo_payment(february)
        save_edit(auth_client, world.repeat, name="Put by", **_for_homeschool(world))
        assert _for(february) == expected

    def test_one_that_does_not_repeat_says_it_for_its_definition(
        self, auth_client, seed_user, world,
    ):
        """They are one item, and it follows no repeat."""
        auth_client.post("/transfers", data={
            "name": "Refund", "amount": "250.00", "recurrence_unit": "",
            "from_account_id": seed_user["account"].id, "to_account_id": world.savings.id,
            "category_id": seed_user["categories"]["Rent"].id,
            "start_period_id": row_answering(world.repeat, _FEB_8).pay_period_id,
        } | _drawn(world))
        once = db.session.query(Transfer).filter_by(name="Refund").one()

        assert _press(auth_client, once, **_for_homeschool(world)).status_code == 200

        assert _for(once) == _for(once.template) == {"Homeschool": None}
        assert goals_of(once.template) == ByDay(goals_of(once.template).newest)
        assert not once.is_override

    @pytest.mark.parametrize("says", ["more than it moves", "an amount below them",
                                      "a deleted goal", "no amount"])
    def test_one_it_refuses(self, auth_client, world, february, says):
        """It says why on the transfer's own cell, and nothing is saved."""
        named = a_split(world.savings, (world.homeschool, "50.00"), (world.emergency, None)).id
        february.to_goal_split_id = named
        if says == "a deleted goal":
            world.roof.is_active = False
        db.session.commit()
        fields, answer = {
            "more than it moves": (_split(world, "200.00", "100.00"), as_flashed(_OVER)),
            "an amount below them": (
                {"amount": "40.00", "amount_as_rendered": "250.00"},
                as_flashed("The goals' parts come to $50.00, more than the transfer's $40.00."),
            ),
            "a deleted goal": (
                goal_fields("to", world.savings, world.roof), b"A goal picked here no longer",
            ),
            "no amount": (_split(world, "fifty"), b"part as an amount, like 50.00."),
        }[says]

        response = _press(auth_client, february, notes="tax", **fields)

        assert response.status_code == 400 and answer in response.data
        db.session.expire_all()
        assert (february.to_goal_split_id, february.notes) == (named, None)

    def test_what_the_bank_moved_is_not_asked_about(self, auth_client, world, february):
        """It took $40.00 of the $250.00: Homeschool's $50.00 stands, -$10.00 is the rest's."""
        february.to_goal_split_id = a_split(world.savings, (world.homeschool, "50.00")).id
        db.session.commit()
        _pay(february)

        response = _press(auth_client, february, settled_amount="40.00")

        assert response.status_code == 200, response.data
        assert _for(february) == {"Homeschool": Decimal("50.00")}

    @pytest.mark.parametrize(("settled", "status"), [("250.00", 400), ("300.00", 200)])
    def test_parts_of_a_paid_one_are_held_to_what_moved(
        self, auth_client, world, february, settled, status,
    ):
        """$300.00 of parts typed beside the bank's own figure for it."""
        _pay(february)

        response = _press(
            auth_client, february, settled_amount=settled, **_split(world, "200.00", "100.00"),
        )

        assert response.status_code == status
        assert (_for(february) is None) == (status == 400)

    def test_an_undo_with_goals_picked_is_held_to_the_plan(self, auth_client, world, february):
        """Paid at $40.00 and undone in the save that splits it: $50.00 of $250.00 is allowed."""
        _pay(february)
        assert _press(auth_client, february, settled_amount="40.00").status_code == 200

        response = _press(
            auth_client, february, act="undo", **_split(world, "50.00"),
        )

        assert response.status_code == 200, response.data
        assert _for(february) == {"Homeschool": Decimal("50.00"), "Emergency Fund": None}

    def test_a_page_another_save_has_overtaken(self, auth_client, world, february):
        """It holds the version before, so its goal is not saved."""
        before = february.version_id
        assert _press(auth_client, february, notes="tax").status_code == 200

        response = auth_client.patch(
            f"/transfers/instance/{february.id}",
            data={"version_id": before} | _for_homeschool(world),
        )

        assert response.status_code == 409
        assert _for(february) is None
