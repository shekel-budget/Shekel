"""Which goal a transfer is for, as each of its pages asks and saves it.

step#7072's task#7661, **ruling#7654**, **ruling#7655** and **ruling#7676**.  Savings is
Emergency Fund's, which has everything the other goals do not, beside Homeschool and Roof.  The
repeat is $250.00 on the 8th of each month from Jan 8 into it; paydays are every second Friday
from Nov 28, 2025, and today is Jan 10, so Jan 8's is overdue.
"""

import re
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.models.savings_goal import SavingsGoal
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services.definition_goals import goals_of
from app.services.template_amount_service import set_amount
from app.utils.by_day import ByDay
from tests._definition_edits import as_flashed, edit_door, post_edit, save_edit
from tests._dropdowns import read_dropdowns
from tests._empty import EMPTY_LIST
from tests._form_controls import enabled_form_controls, press
from tests._goal_splits import a_goal, a_named_goal, a_split, goal_fields, parts_by_name
from tests._held_clock import signed_in_on
from tests._other_user_fixtures import add_other_owner
from tests._recurring_items import (
    empty_savings,
    price_read_at,
    recurring_item,
    row_answering,
)
from tests._settle_days import undo_payment
from tests._test_helpers import (
    create_loan_account,
    create_savings_account,
    make_loan_payment_template,
    rebuild_calendar,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._row_cards import one_time_transfer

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

    def test_from_a_day_gone_by(self, auth_client, world):
        """$50.00 from today, then $70.00 from Jan 1: January's too, and every later one's."""
        save_edit(auth_client, world.repeat, **_split(world, "50.00"))

        save_edit(
            auth_client, world.repeat, effective_from="2026-01-01", **_split(world, "70.00"),
        )

        assert _named_by_day(world, _JAN_8, _FEB_8, _APR_8) == [
            {"Homeschool": Decimal("70.00"), "Emergency Fund": None},
        ] * 3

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


class TestAPlannedChange:
    """A change of the repeat's goals that waits for its day (a Decision on the card)."""

    @pytest.fixture(name="planned", autouse=True)
    def _planned(self, auth_client, world):
        """$250.00 with $50.00 for Homeschool now, and $300.00 with $100.00 from Mar 1."""
        save_edit(auth_client, world.repeat, **_split(world, "50.00"))
        save_edit(
            auth_client, world.repeat, amount="300.00", effective_from="2026-03-01",
            **_split(world, "100.00"),
        )

    @staticmethod
    def _starts(world, day):
        """The goals' own day, typed."""
        return {f"to_goal_starts-{world.savings.id}": day}

    @staticmethod
    def _homeschools(world):
        """What Homeschool gets of February's, March's and May's."""
        return [
            str(for_it["Homeschool"])
            for for_it in _named_by_day(world, _FEB_8, date(2026, 3, 8), date(2026, 5, 8))
        ]

    def test_the_form_shows_todays_and_lists_it(self, auth_client, world):
        """As its Amount box opens on today's $250.00, and its history lists the $300.00."""
        page = auth_client.get(f"{edit_door(world.repeat)}/edit").get_data(as_text=True)

        drawn = enabled_form_controls(page, edit_door(world.repeat))
        prefix = f"to_goal_amount-{world.savings.id}"
        assert drawn[f"{prefix}-{world.homeschool.id}"] == ["50.00"]
        assert drawn["amount"] == ["250.00"]
        assert (
            "<strong>Planned from Mar 1, 2026:</strong> $100.00 for Homeschool and what is left "
            "for Emergency Fund.</li>"
        ) in page
        assert drawn[f"to_goal_starts-{world.savings.id}"] == [""]

    @pytest.mark.parametrize(("typed", "expected"), [
        ({"name": "Put by"}, ["50.00", "100.00", "100.00"]),
        # Brought forward, with the raise.
        ({"amount": "300.00", "effective_from": "2026-02-01", "split": "100.00"},
         ["100.00", "100.00", "100.00"]),
        # Other goals for now.
        ({"split": "60.00"}, ["60.00", "100.00", "100.00"]),
        # Another raise, the box left alone.
        ({"amount": "320.00", "effective_from": "2026-03-01"}, ["50.00", "100.00", "100.00"]),
        # Taken back, and back again from May 1.
        ({"starts": "2026-03-01"}, ["50.00", "50.00", "50.00"]),
        ({"starts": "2026-05-01"}, ["50.00", "100.00", "50.00"]),
        # Today's since Jan 1: the day they changed on is gone, and was none it listed.
        ({"starts": "2026-01-01"}, ["50.00", "100.00", "100.00"]),
        # Their own day is theirs, whatever day the amount beside them has.
        ({"amount": "320.00", "effective_from": "2026-02-01", "split": "70.00",
          "starts": "2026-05-01"}, ["50.00", "100.00", "70.00"]),
    ])
    def test_what_a_save_leaves(self, auth_client, world, typed, expected):
        """The Decision's table."""
        fields = {name: value for name, value in typed.items() if name not in ("split", "starts")}
        if "split" in typed:
            fields |= _split(world, typed["split"])
        if "starts" in typed:
            fields |= self._starts(world, typed["starts"])

        page = save_edit(auth_client, world.repeat, **fields)

        assert "updated." in page
        assert self._homeschools(world) == expected
        # Brought forward, and gone from its own day: the one of these saves that says so.
        assert ("no longer lists" in page) is (expected[0] == "100.00")

    def test_a_change_left_with_nothing_to_change_is_named(self, auth_client, world):
        """$50.00 again from May 1, then March's taken back: May's goes too, and it says so."""
        save_edit(auth_client, world.repeat, **self._starts(world, "2026-05-01"))

        page = save_edit(auth_client, world.repeat, **self._starts(world, "2026-03-01"))

        said = as_flashed(
            "'Rent' no longer lists $50.00 for Homeschool and what is left for Emergency Fund "
            "from May 1, 2026, because that is so by then already."
        ).decode()
        assert said in page
        assert "no longer lists $100.00 for Homeschool" not in page
        assert self._homeschools(world) == ["50.00"] * 3

    def test_too_much_of_a_planned_price(self, auth_client, world):
        """$260.00 for Homeschool is less than March's $300.00 and more than today's $250.00.

        From Mar 1 it is asked of the $300.00 alone; for now, of the $250.00.
        """
        saved = save_edit(
            auth_client, world.repeat, **_split(world, "260.00"),
            **self._starts(world, "2026-03-01"),
        )
        assert "updated." in saved

        page = post_edit(
            auth_client, world.repeat, **_split(world, "260.00"),
        ).get_data(as_text=True)

        assert "come to $260.00, more than the transfer&#39;s $250.00." in page
        assert self._homeschools(world) == ["50.00", "260.00", "260.00"]

    def test_too_much_before_the_amount_beside_it_starts(self, auth_client, world):
        """$310.00 from Mar 1, with $320.00 a month typed from May 1: March's is $300.00."""
        page = post_edit(
            auth_client, world.repeat, amount="320.00", effective_from="2026-05-01",
            **_split(world, "310.00"), **self._starts(world, "2026-03-01"),
        ).get_data(as_text=True)

        assert "come to $310.00, more than the transfer&#39;s $300.00." in page
        assert self._homeschools(world) == ["50.00", "100.00", "100.00"]

    def test_a_start_that_is_no_day(self, auth_client, world):
        """A browser stops one; nothing is saved."""
        page = post_edit(
            auth_client, world.repeat, name="Put by", **self._starts(world, "soon"),
        ).get_data(as_text=True)

        assert "Type the day these goals start as a date, or leave it blank." in page
        assert _is_called(world, "Rent")

    def test_none_planned_has_no_day_of_its_own(self, auth_client, world):
        """Once Mar 1 has come its goals are today's, and there is nothing to list."""
        with signed_in_on(auth_client, date(2026, 3, 1)):
            page = auth_client.get(f"{edit_door(world.repeat)}/edit").get_data(as_text=True)

        assert "Planned from" not in page
        assert "Goals start on" not in page


def test_a_one_time_transfers_form(auth_client, seed_user, world):
    """Due Dec 26, and its goals picked on Jan 10: it has one day, so they are its own.

    A page open since before it stopped repeating can still post a day for them to start.
    """
    paycheck = db.session.query(PayPeriod).filter_by(start_date=date(2025, 12, 26)).one()
    once = one_time_transfer(auth_client, seed_user, world.savings, paycheck)

    save_edit(
        auth_client, once.template,
        **_for_homeschool(world), **{f"to_goal_starts-{world.savings.id}": "2026-03-01"},
    )

    assert _for(once) == {"Homeschool": None}
    assert not goals_of(once.template).ended


def test_a_new_schedules_goals_start_with_its_amount(auth_client, seed_user, world):
    """A one-time $250.00 due Dec 26 made to repeat on Jan 10, at $140.00 a month from Jan 9.

    Jan 9's is the new schedule's first, though it is a day gone by: $140.00, $50.00 of it for
    Homeschool.  Dec 26's is the $250.00 it was, and names no goal.
    """
    paycheck = db.session.query(PayPeriod).filter_by(start_date=date(2025, 12, 26)).one()
    once = one_time_transfer(
        auth_client, seed_user, world.savings, paycheck, amount="250.00",
    ).template

    save_edit(
        auth_client, once, amount="140.00", **_split(world, "50.00"),
        recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH)),
        starts_on="2026-01-09",
    )

    assert [
        (price_read_at(row, date(2026, 1, 10)), _for(row))
        for row in (row_answering(once, day) for day in (date(2025, 12, 26), date(2026, 1, 9)))
    ] == [
        (Decimal("250.00"), None),
        (Decimal("140.00"), {"Homeschool": Decimal("50.00"), "Emergency Fund": None}),
    ]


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

    def test_an_undo_alone_gives_it_its_repeats(self, auth_client, world, february):
        """Paid early naming none; the repeat is Homeschool's since, and February's is undone.

        Its page posts the box as it is drawn with it, which picks nothing.
        """
        _pay(february)
        save_edit(auth_client, world.repeat, **_for_homeschool(world))
        assert _for(february) is None

        assert _press(auth_client, february, act="undo", **_drawn(world)).status_code == 200

        assert _for(february) == {"Homeschool": None}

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


def _boxes(html):
    """Each goal box *html* draws: the words of its lines and the one it opens on, by its name."""
    return {
        dropdown.name: (dropdown.words, dropdown.opens_on)
        for dropdown in read_dropdowns(html).dropdowns if "_goal-" in (dropdown.name or "")
    }


def _in_view(page):
    """The accounts whose boxes the form draws in view, each as (its list's id, its own id)."""
    return [
        (names, int(account_id)) for shown, names, account_id in re.findall(
            r'<fieldset class="([^"]*)" data-goal-box data-only-for="(\w+)" '
            r'data-account-id="(\d+)">', page,
        ) if "d-none" not in shown.split()
    ]


_SPLIT_IT = "Split it between goals"
_LINES = ["Emergency Fund (everything else)", "Homeschool", "Roof", _SPLIT_IT]


class TestWhatTheFormDraws:
    """The box on the form, and what the form posts of it untouched."""

    @staticmethod
    def _page(client, url):
        """The page at *url*."""
        response = client.get(url)
        assert response.status_code == 200
        return response.get_data(as_text=True)

    def test_a_goal_cards_button_opens_it_on_the_goal(self, auth_client, seed_user, world):
        """Homeschool's button on the Accounts page, and the form it opens saved as it is drawn."""
        link = f"/transfers/new?to_account={world.savings.id}&to_goal={world.homeschool.id}"
        assert link.replace("&", "&amp;") in self._page(auth_client, "/savings")

        page = self._page(auth_client, link)

        name = f"to_goal-{world.savings.id}"
        assert _boxes(page)[name] == (_LINES, "Homeschool")
        assert _in_view(page) == [("to_account_id", world.savings.id)]
        assert "Which goal is it for?" in page
        auth_client.post("/transfers", data=enabled_form_controls(page, "/transfers") | {
            "name": "To Savings", "amount": "250.00", "recurrence_unit": "",
            "category_id": seed_user["categories"]["Rent"].id,
        })
        made = db.session.query(TransferTemplate).filter_by(name="To Savings").one()
        assert _for(made) == {"Homeschool": None}

    def test_which_accounts_have_one(self, auth_client, seed_user, world):
        """Savings on either side; the house fund has one goal, so none (ruling#7655)."""
        a_goal(empty_savings(seed_user, "House fund"), "Deck")
        db.session.commit()

        page = self._page(auth_client, "/transfers/new")

        assert _boxes(page) == {
            f"{side}_goal-{world.savings.id}": (_LINES, _LINES[0]) for side in ("from", "to")
        }
        assert not _in_view(page)

    def test_where_no_goal_has_everything_else(self, auth_client, world):
        """A transfer may be no goal's then, and is until he picks one."""
        world.emergency.takes_the_rest = False
        db.session.commit()

        boxes = _boxes(self._page(auth_client, "/transfers/new"))

        assert boxes[f"to_goal-{world.savings.id}"] == (
            ["No goal", "Emergency Fund", "Homeschool", "Roof", _SPLIT_IT], "No goal",
        )

    def test_a_split_repeat_saved_as_drawn(self, auth_client, world):
        """$50.00 and $25.00 in their boxes, Emergency Fund's what is left: a rename keeps it."""
        split = a_split(
            world.savings, (world.homeschool, "50.00"), (world.roof, "25.00"),
            (world.emergency, None),
        ).id
        world.repeat.to_goal_split_id = split
        db.session.commit()
        door = edit_door(world.repeat)

        page = self._page(auth_client, f"{door}/edit")
        save_edit(auth_client, world.repeat, name="Put by")

        assert _boxes(page)[f"to_goal-{world.savings.id}"] == (_LINES, _SPLIT_IT)
        drawn = enabled_form_controls(page, door)
        assert {
            name: value for name, (value,) in drawn.items() if name.startswith("to_goal_")
        } == {
            f"to_goal_amount-{world.savings.id}-{world.homeschool.id}": "50.00",
            f"to_goal_amount-{world.savings.id}-{world.roof.id}": "25.00",
            f"to_goal_left-{world.savings.id}": str(world.emergency.id),
        }
        assert _is_called(world, "Put by") and world.repeat.to_goal_split_id == split

    def test_one_that_comes_out_of_a_goal(self, auth_client, seed_user, world):
        """The repeat turned round, out of Roof: From's box says so, and a rename keeps it."""
        world.repeat.newest_from_account_id, world.repeat.newest_to_account_id = (
            world.savings.id, seed_user["account"].id,
        )
        split = a_split(world.savings, (world.roof, None)).id
        world.repeat.from_goal_split_id = split
        db.session.commit()

        page = self._page(auth_client, f"{edit_door(world.repeat)}/edit")
        save_edit(auth_client, world.repeat, name="Put by")

        assert _boxes(page) == {
            f"from_goal-{world.savings.id}": (_LINES, "Roof"),
            f"to_goal-{world.savings.id}": (_LINES, _LINES[0]),
        }
        assert _in_view(page) == [("from_account_id", world.savings.id)]
        assert _is_called(world, "Put by") and world.repeat.from_goal_split_id == split

    def test_it_says_when_a_change_starts(self, auth_client, seed_user, world):
        """With the repeat's amount; from today where a loan works that out; never for one time."""
        payment = make_loan_payment_template(
            db.session, seed_user, create_loan_account(seed_user, db.session), amount="500.00",
        )
        payment.newest_from_account_id = world.savings.id
        db.session.commit()
        auth_client.post("/transfers", data={
            "name": "Refund", "amount": "250.00", "recurrence_unit": "",
            "from_account_id": seed_user["account"].id, "to_account_id": world.savings.id,
            "category_id": seed_user["categories"]["Rent"].id,
            "start_period_id": row_answering(world.repeat, _FEB_8).pay_period_id,
        })
        once = db.session.query(TransferTemplate).filter_by(name="Refund").one()

        said = {
            row.id: [
                line.strip() for line in self._page(
                    auth_client, f"{edit_door(row)}/edit",
                ).splitlines() if "A change here is for transfers due" in line
            ] for row in (world.repeat, payment, once)
        }

        assert "from the &#34;Amount effective from&#34; date on, or" in said[world.repeat.id][0]
        assert "due from today on. Earlier ones keep their goals." in said[payment.id][0]
        assert [len(said[row.id]) for row in (world.repeat, payment, once)] == [1, 1, 0]

    def test_the_page_that_asks_about_a_row_keeps_it(self, auth_client, world):
        """February's amount was typed over, so $300.00 asks of it first; its Save says the goal.
        """
        february = row_answering(world.repeat, _FEB_8)
        _press(auth_client, february, amount="275.00", amount_as_rendered="250.00")
        door = edit_door(world.repeat)

        asked = post_edit(
            auth_client, world.repeat, amount="300.00", **_for_homeschool(world),
        ).get_data(as_text=True)
        assert _for(world.repeat) is None
        auth_client.post(door, data=enabled_form_controls(asked, door))

        assert _named_by_day(world, _FEB_8, _APR_8) == [{"Homeschool": None}] * 2


class TestWhatThePopupDraws:
    """The box in a transfer's popup, pressed as a browser presses it."""

    @staticmethod
    def _popup(client, xfer):
        """*xfer*'s popup."""
        response = client.get(f"/transfers/{xfer.id}/full-edit")
        assert response.status_code == 200
        return response.get_data(as_text=True)

    @pytest.mark.parametrize(("is_paid", "asks"), [
        (False, "Which goal is it for?"), (True, "Which goal was it for?"),
    ])
    def test_it_is_picked_and_split(self, auth_client, world, is_paid, asks):
        """Homeschool, and then $50.00 of it for Roof with the rest left to Emergency Fund."""
        february = row_answering(world.repeat, _FEB_8)
        if is_paid:
            _pay(february)
        name = f"to_goal-{world.savings.id}"

        page = self._popup(auth_client, february)
        assert _boxes(page) == {name: (_LINES, _LINES[0])} and asks in page
        press(page, "Save", **{name: str(world.homeschool.id)}).send(auth_client)
        assert _for(february) == {"Homeschool": None}

        page = self._popup(auth_client, february)
        assert _boxes(page) == {name: (_LINES, "Homeschool")}
        press(page, "Save", **{
            name: "split", f"to_goal_amount-{world.savings.id}-{world.roof.id}": "50.00",
        }).send(auth_client)
        assert _for(february) == {"Roof": Decimal("50.00"), "Emergency Fund": None}
        assert _boxes(self._popup(auth_client, february)) == {name: (_LINES, _SPLIT_IT)}

    def test_paid_is_pressed_with_a_goal_picked(self, auth_client, world):
        """One press pays it and says which goal it was for."""
        february = row_answering(world.repeat, _FEB_8)

        press(self._popup(auth_client, february), "Mark paid", **{
            f"to_goal-{world.savings.id}": str(world.homeschool.id),
        }).send(auth_client)

        assert _for(february) == {"Homeschool": None}
        assert "Which goal was it for?" in self._popup(auth_client, february)

    def test_saved_as_drawn_it_changes_nothing(self, auth_client, world):
        """A note alone: it names nothing still, and follows its repeat still."""
        february = row_answering(world.repeat, _FEB_8)

        press(self._popup(auth_client, february), "Save", notes="tax").send(auth_client)

        assert _for(february) is None and february.notes == "tax"
        assert not february.is_override

    @pytest.mark.usefixtures("world")
    def test_each_account_has_its_own(self, auth_client, seed_user):
        """Between two savings accounts of two goals each, and none for one with one goal."""
        house, trips = (
            create_savings_account(seed_user, db.session, name, Decimal("900.00"))
            for name in ("House fund", "Trips")
        )
        a_goal(house, "Repairs")
        deck = a_named_goal(house, "Deck")
        a_goal(trips, "Maine")
        db.session.commit()
        auth_client.post("/transfers", data={
            "name": "Refund", "amount": "250.00", "recurrence_unit": "",
            "from_account_id": house.id, "to_account_id": trips.id,
            "category_id": seed_user["categories"]["Rent"].id,
            "start_period_id": db.session.query(Transfer).first().pay_period_id,
        })
        once = db.session.query(Transfer).filter_by(name="Refund").one()

        page = self._popup(auth_client, once)
        name = f"from_goal-{house.id}"
        assert _boxes(page) == {
            name: (["Deck", "Repairs (everything else)", _SPLIT_IT], "Repairs (everything else)"),
        }
        assert "Which goal does it come out of?" in page
        press(page, "Save", **{name: str(deck.id)}).send(auth_client)

        db.session.expire_all()
        assert parts_by_name(once.from_goal_split_id) == {"Deck": None}
