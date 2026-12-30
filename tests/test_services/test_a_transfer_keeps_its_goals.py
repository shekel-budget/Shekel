"""Which goals each transfer of a definition is for, through every act that writes one.

step#7072's task#7660, **ruling#7654**: he sends one amount for two goals.  The repeat is $250.00
on the 8th of each month from Jan 8 into Savings, $50.00 of it for Homeschool; paydays are every
second Friday from Nov 28, 2025, and today is Jan 10, so Jan 8's is overdue.
"""

from contextlib import suppress
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.models.transfer import Transfer
from app.services import one_time_transfer, transfer_recurrence, transfer_service
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import MoneyAccounts, accounts_of, moved
from app.services.definition_goals import GoalsChange, goals_of
from app.services.goal_splits import SideGoals
from app.services.pay_calendar import calendar_for
from app.services.recurrence import reauthor_rule, recurrence_spec
from app.utils.by_day import ByDay
from tests._goal_splits import a_named_goal, a_split
from tests._recurring_items import empty_savings, recurring_item, row_answering, schedule_of
from tests._test_helpers import freeze_today, rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY

_NOV_28 = date(2025, 11, 28)
_JAN_5, _JAN_8, _JAN_10 = date(2026, 1, 5), date(2026, 1, 8), date(2026, 1, 10)
_FEB_8, _MAR_8 = date(2026, 2, 8), date(2026, 3, 8)
_APR_1, _APR_8 = date(2026, 4, 1), date(2026, 4, 8)


class _Splits(NamedTuple):
    """Splits of Savings by what they say, and one of the house fund: each an id."""

    fifty: int
    hundred: int
    all_of_it: int
    houses: int


@pytest.fixture(autouse=True)
def _today(monkeypatch, seed_user):
    """Jan 10, with fourteen paychecks saved."""
    freeze_today(monkeypatch, _JAN_10)
    rebuild_calendar(seed_user["user"].id, _NOV_28, 14, 14)


@pytest.fixture(name="put_by")
def _put_by(seed_user):
    """The repeat, its transfers made and naming nothing yet."""
    return recurring_item(seed_user, "transfer", MONTHLY, _JAN_8, "250.00")


@pytest.fixture(name="house")
def _house(seed_user):
    """The account the money can be sent to instead."""
    return empty_savings(seed_user, "House fund")


@pytest.fixture(name="splits")
def _splits(put_by, house):
    """What a transfer can be for; the repeat puts $50.00 in Homeschool, on every day."""
    savings = put_by.newest_to_account
    homeschool = a_named_goal(savings, "Homeschool")
    made = _Splits(
        a_split(savings, (homeschool, "50.00")).id,
        a_split(savings, (homeschool, "100.00")).id,
        a_split(savings, (homeschool, None)).id,
        a_split(house, (a_named_goal(house, "Deck"), None)).id,
    )
    _save(put_by, made.fifty, since=_NOV_28)
    assert _named(put_by, _JAN_8, _FEB_8, _APR_8) == [made.fifty] * 3
    return made


def _save(definition, *names, since=_JAN_10, to=None, typed=None):
    """Save *definition* as its edit does: its goals and account, then the pass over its rows.

    *names* is the split the save names, if it says one; *since* is the first day due it is for;
    and *to* is the account the save sends the money to, from *typed* or for every transfer.
    """
    accounts = accounts_of(definition)
    if to is not None:
        accounts = moved(accounts, accounts.newest._replace(to_account_id=to.id), typed)
    transfer_service.write_definition_sides(
        definition, accounts, {"to_goal_split_id": GoalsChange(split, since) for split in names},
        of=accounts.newest,
    )
    db.session.flush()
    # The edit asks about a transfer held by hand where the pass would move or re-price it,
    # and otherwise leaves it: what it reports is for the page.
    with suppress(RecurrenceConflict):
        _pass_over(definition)
    db.session.commit()


def _pass_over(definition):
    """Bring its transfers into line, over every paycheck saved."""
    transfer_recurrence.regenerate_for_template(
        definition, schedule_of(definition.user_id),
        BalanceContext.build(definition.user_id).scenario_id,
    )


def _named(definition, *days):
    """What each of its transfers for *days* names, of the account it goes to."""
    db.session.expire_all()
    return [row_answering(definition, day).to_goal_split_id for day in days]


def _by_hand(xfer, **changes):
    """Change *xfer* as its popup does, which holds it."""
    transfer_service.update_transfer(xfer.id, xfer.user_id, is_override=True, **changes)
    db.session.commit()


def _answer(xfer, action):
    """Give *xfer* the page's answer: ``move`` or ``update``, which follows the template."""
    transfer_recurrence.resolve_conflicts(
        [xfer.id], action, BalanceContext.build(xfer.user_id),
    )
    db.session.commit()


class TestARepeatChanged:
    """$100.00 for Homeschool from Apr 1, beside a new amount."""

    def test_from_the_day_its_amount_changes(self, put_by, splits):
        """March's keeps $50.00 of $250.00, and Jan 8's, overdue, does."""
        _save(put_by, splits.hundred, since=_APR_1)

        assert _named(put_by, _JAN_8, _MAR_8, _APR_8) == [
            splits.fifty, splits.fifty, splits.hundred,
        ]

    def test_one_written_later_is_for_its_own_days(self, put_by, splits):
        """March's and April's made again, as added paychecks make them: each as it was."""
        _save(put_by, splits.hundred, since=_APR_1)
        for day in (_MAR_8, _APR_8):
            transfer_service.delete_transfer(row_answering(put_by, day).id, put_by.user_id)
        db.session.flush()

        _pass_over(put_by)

        assert _named(put_by, _MAR_8, _APR_8) == [splits.fifty, splits.hundred]

    def test_one_whose_amount_he_typed_follows(self, put_by, splits):
        """April's is $300.00 by hand and named the repeat's $50.00: it takes the $100.00."""
        april = row_answering(put_by, _APR_8)
        april.is_override = True
        state_own_amount(april, Decimal("300.00"))
        db.session.commit()

        _save(put_by, splits.hundred, since=_APR_1)

        assert _named(put_by, _APR_8) == [splits.hundred]
        april = row_answering(put_by, _APR_8)
        assert (april.is_override, april.amount) == (True, Decimal("300.00"))

    def test_one_whose_goal_he_picked_keeps_it(self, put_by, splits):
        """April's is all for Homeschool, and "Follow the template" gives the repeat's back."""
        _by_hand(row_answering(put_by, _APR_8), to_goal_split_id=splits.all_of_it)

        _save(put_by, splits.hundred, since=_APR_1)
        assert _named(put_by, _MAR_8, _APR_8) == [splits.fifty, splits.all_of_it]

        _answer(row_answering(put_by, _APR_8), "update")
        assert _named(put_by, _APR_8) == [splits.hundred]

    def test_one_he_picked_none_for_keeps_that(self, put_by, splits):
        """February's is the emergency fund's, which has the rest: that is a pick too."""
        _by_hand(row_answering(put_by, _FEB_8), to_goal_split_id=None)

        _save(put_by, splits.hundred, since=_JAN_5)

        assert _named(put_by, _JAN_8, _FEB_8) == [splits.hundred, None]

    def test_one_paid_keeps_what_it_was_paid_for(self, put_by, splits):
        """Jan 8's is paid; the change is typed from Jan 5, before it."""
        transfer_service.settle_transfer(row_answering(put_by, _JAN_8).id, put_by.user_id)

        _save(put_by, splits.hundred, since=_JAN_5)

        assert _named(put_by, _JAN_8, _FEB_8) == [splits.fifty, splits.hundred]


    @pytest.mark.parametrize("typed", [False, True], ids=["as made", "its amount typed"])
    def test_one_its_schedule_moves_past_the_change(self, put_by, splits, typed):
        """From Mar 15, then due on the 20th: March's was for before it, and is for after it now.

        February's moves from the 8th to the 20th too, on one side of the change all along.  And
        March's is no less the repeat's for being $300.00 by hand.
        """
        if typed:
            march = row_answering(put_by, _MAR_8)
            march.is_override = True
            state_own_amount(march, Decimal("300.00"))
        _save(put_by, splits.hundred, since=date(2026, 3, 15))
        assert _named(put_by, _FEB_8, _MAR_8, _APR_8) == [
            splits.fifty, splits.fifty, splits.hundred,
        ]
        rule = put_by.recurrence_rule
        reauthor_rule(
            rule, replace(
                recurrence_spec(rule), starts_on=date(2026, 1, 20),
                starts_at_place=row_answering(put_by, _JAN_8).place_in_line,
            ), calendar_for(put_by.user_id),
        )
        db.session.flush()

        with suppress(RecurrenceConflict):
            _pass_over(put_by)

        assert _named(put_by, date(2026, 2, 20), date(2026, 3, 20), date(2026, 4, 20)) == [
            splits.fifty, splits.hundred, splits.hundred,
        ]


class TestOnePlannedAgain:
    """Jan 8's leaves the plan, the repeat changes, and Jan 8's is planned again."""

    @pytest.fixture(name="january", params=[StatusEnum.DONE, StatusEnum.CANCELLED])
    def _january(self, request, put_by):
        """What takes it out of the plan: paid early, or cancelled."""
        xfer = row_answering(put_by, _JAN_8)

        def _leaves():
            if request.param is StatusEnum.DONE:
                transfer_service.settle_transfer(xfer.id, xfer.user_id)
            else:
                self._set(xfer, request.param)
            db.session.commit()
            return xfer

        return _leaves

    @staticmethod
    def _set(xfer, status):
        """Set *xfer* to *status*, as a press of its page does."""
        transfer_service.update_transfer(
            xfer.id, xfer.user_id, status_id=ref_cache.status_id(status),
        )
        db.session.commit()

    @pytest.mark.parametrize(("since", "expected"), [(_JAN_5, "hundred"), (_APR_1, "fifty")])
    def test_it_takes_its_repeats_for_its_day(self, put_by, splits, january, since, expected):
        """$100.00 for Homeschool from before it is for it too, and from Apr 1 is not."""
        xfer = january()
        _save(put_by, splits.hundred, since=since)
        assert _named(put_by, _JAN_8) == [splits.fifty]

        self._set(xfer, StatusEnum.PROJECTED)

        assert _named(put_by, _JAN_8) == [getattr(splits, expected)]

    @pytest.mark.parametrize("his", ["all_of_it", "fifty"])
    def test_one_he_changed_keeps_what_it_has(self, put_by, splits, january, his):
        """He picked its goal, or typed its amount and left its goals: nothing says which."""
        xfer = row_answering(put_by, _JAN_8)
        _by_hand(xfer, to_goal_split_id=getattr(splits, his))
        january()
        _save(put_by, splits.hundred, since=_JAN_5)

        self._set(xfer, StatusEnum.PROJECTED)

        assert _named(put_by, _JAN_8) == [getattr(splits, his)]

    def test_one_on_an_account_the_repeat_has_left(self, put_by, splits, house, january):
        """It is still into Savings, where the house fund's Deck is no goal."""
        xfer = january()
        _save(put_by, splits.houses, since=_JAN_5, to=house)

        self._set(xfer, StatusEnum.PROJECTED)

        assert xfer.to_account_id != house.id
        assert _named(put_by, _JAN_8) == [splits.fifty]


class TestSentToAnotherAccount:
    """The repeat goes to the house fund, whose goals are not Savings'."""

    @pytest.mark.parametrize("says", [True, False], ids=["for the deck", "naming none"])
    def test_every_unpaid_one_takes_what_is_named_there(self, put_by, splits, house, says):
        """Jan 8's too, due before the day a goal starts: Savings' goal is no longer it."""
        _save(put_by, *([splits.houses] if says else []), to=house)

        assert _named(put_by, _JAN_8, _FEB_8) == [splits.houses if says else None] * 2

    @pytest.mark.usefixtures("splits")
    def test_from_a_day(self, put_by, splits, house):
        """From Apr 1: March's is in Savings for Homeschool still."""
        _save(put_by, splits.houses, to=house, typed=_APR_1, since=_APR_1)

        assert _named(put_by, _MAR_8, _APR_8) == [splits.fifty, splits.houses]

    @pytest.mark.parametrize(("answer", "expected"), [
        ("move", "houses"), ("update", "all_of_it"),
    ])
    def test_one_he_changed_by_hand(self, put_by, splits, house, answer, expected):
        """February's, all for Homeschool, stays in Savings for it until he says "Move to".

        "Follow the template" is about its amount: it stays where he put it, and so does what
        it is for, since the house fund's goals are none of Savings'.
        """
        _by_hand(row_answering(put_by, _FEB_8), to_goal_split_id=splits.all_of_it)
        _save(put_by, splits.houses, to=house)
        assert _named(put_by, _FEB_8, _MAR_8) == [splits.all_of_it, splits.houses]

        _answer(row_answering(put_by, _FEB_8), answer)

        assert _named(put_by, _FEB_8) == [getattr(splits, expected)]

    def test_one_hidden_while_its_item_is_archived(self, put_by, splits, house):
        """February's comes back in the house fund for the deck, and March's was changed too."""
        february = row_answering(put_by, _FEB_8)
        transfer_service.hide_transfer(february.id, put_by.user_id)
        _save(put_by, splits.houses, to=house)

        transfer_recurrence.put_hidden_rows_on_their_accounts([february])
        transfer_service.restore_transfer(february.id, put_by.user_id)
        db.session.commit()

        assert _named(put_by, _FEB_8, _MAR_8) == [splits.houses] * 2

    def test_one_moved_alone_lets_its_goals_go(self, put_by, splits, house):
        """An act that names the account and not the goals leaves it for none of the old ones."""
        february = row_answering(put_by, _FEB_8)

        transfer_service.update_transfer(february.id, february.user_id, to_account_id=house.id)

        assert _named(put_by, _FEB_8, _MAR_8) == [None, splits.fifty]


def test_one_hidden_takes_a_change_of_goals_alone(put_by, splits):
    """Archived for a while: February's comes back for what the repeat says now."""
    february = row_answering(put_by, _FEB_8)
    transfer_service.hide_transfer(february.id, put_by.user_id)

    _save(put_by, splits.hundred, since=_JAN_10)
    transfer_service.restore_transfer(february.id, put_by.user_id)
    db.session.commit()

    assert _named(put_by, _FEB_8) == [splits.hundred]


class TestOneThatDoesNotRepeat:
    """The transfer and its definition are one item, so a goal picked on either is both's."""

    @pytest.fixture(name="once")
    def _once(self, seed_user, put_by, splits):
        """$250.00 into Savings on Feb 9, $50.00 of it for Homeschool."""
        paycheck = calendar_for(put_by.user_id).span_containing(_FEB_8)
        xfer = one_time_transfer.place_one_time_transfer(
            one_time_transfer.OneTimeTransferToPlace(
                user_id=put_by.user_id, from_account_id=seed_user["account"].id,
                to_account_id=put_by.newest_to_account_id, name="From the refund",
                amount=Decimal("250.00"), category_id=None,
                said=one_time_transfer.SaidOnItsForm(
                    goals=SideGoals(to_goal_split_id=splits.fifty),
                ),
            ), paycheck, scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()
        return xfer

    @staticmethod
    def _both(xfer):
        """What the transfer names, and what its definition does on every day."""
        db.session.expire_all()
        named = goals_of(xfer.template)
        assert named == ByDay(named.newest), "it has one answer for every day"
        return xfer.to_goal_split_id, named.newest.to_goal_split_id

    def test_it_is_made_for_them(self, once, splits):
        """Both are written with it."""
        assert self._both(once) == (splits.fifty, splits.fifty)

    @pytest.mark.parametrize("paid", [False, True], ids=["unpaid", "paid"])
    @pytest.mark.parametrize("where", ["the transfer", "its definition"])
    def test_changed(self, once, splits, paid, where):
        """In its popup or on its edit page, before it is paid or after."""
        if paid:
            transfer_service.settle_transfer(once.id, once.user_id)

        if where == "the transfer":
            transfer_service.update_transfer(
                once.id, once.user_id, to_goal_split_id=splits.hundred,
            )
        else:
            definition, on = once.template, accounts_of(once.template)
            transfer_service.write_definition_sides(
                definition, on, {"to_goal_split_id": GoalsChange(splits.hundred)}, of=on.newest,
            )
        db.session.commit()

        assert self._both(once) == (splits.hundred, splits.hundred)


class TestARepeatHeStopped:
    """Jan 8's is paid, and February's and March's are left, each held by hand."""

    @pytest.fixture(name="stopped")
    def _stopped(self, put_by, splits):
        """The repeat with no schedule, three transfers of it left."""
        transfer_service.settle_transfer(row_answering(put_by, _JAN_8).id, put_by.user_id)
        kept = [row_answering(put_by, day) for day in (_JAN_8, _FEB_8, _MAR_8)]
        for xfer in db.session.query(Transfer).filter(
            Transfer.transfer_template_id == put_by.id,
            Transfer.id.not_in([xfer.id for xfer in kept]),
        ).all():
            transfer_service.delete_transfer(xfer.id, put_by.user_id)
        transfer_service.take_the_places_away(put_by)
        put_by.recurrence_rule = None
        db.session.commit()
        assert not put_by.recurs
        assert _named(put_by, _JAN_8, _FEB_8, _MAR_8) == [splits.fifty] * 3
        return put_by

    def test_its_definition_reaches_the_unpaid_ones(self, stopped, splits):
        """What Jan 8's was paid for is what it was paid for."""
        on = accounts_of(stopped)
        transfer_service.write_definition_sides(
            stopped, on, {"to_goal_split_id": GoalsChange(splits.hundred)}, of=on.newest,
        )
        db.session.commit()

        assert _named(stopped, _JAN_8, _FEB_8, _MAR_8) == [
            splits.fifty, splits.hundred, splits.hundred,
        ]

    def test_one_unpaid_says_it_for_the_others_unpaid(self, stopped, splits):
        """February's changed in its popup: March's is the same item's, and Jan 8's is done."""
        february = row_answering(stopped, _FEB_8)
        transfer_service.update_transfer(
            february.id, february.user_id, to_goal_split_id=splits.hundred,
        )
        db.session.commit()

        assert _named(stopped, _JAN_8, _FEB_8, _MAR_8) == [
            splits.fifty, splits.hundred, splits.hundred,
        ]
        assert goals_of(stopped).newest.to_goal_split_id == splits.hundred

    def test_one_paid_says_it_of_itself(self, stopped, splits):
        """Jan 8's was for something else: that is not what the item is for."""
        january = row_answering(stopped, _JAN_8)
        transfer_service.update_transfer(
            january.id, january.user_id, to_goal_split_id=splits.all_of_it,
        )
        db.session.commit()

        assert _named(stopped, _JAN_8, _FEB_8, _MAR_8) == [
            splits.all_of_it, splits.fifty, splits.fifty,
        ]
        assert goals_of(stopped).newest.to_goal_split_id == splits.fifty

        transfer_service.undo_transfer(january.id, january.user_id)
        db.session.commit()

        assert _named(stopped, _JAN_8) == [splits.all_of_it]


def test_the_side_the_money_leaves(seed_user, put_by, splits):
    """Out of Savings for Homeschool: that side names it, and an account change lets it go."""
    checking, savings = seed_user["account"], put_by.newest_to_account
    back = one_time_transfer.place_one_time_transfer(
        one_time_transfer.OneTimeTransferToPlace(
            user_id=put_by.user_id, from_account_id=savings.id, to_account_id=checking.id,
            name="School books", amount=Decimal("80.00"), category_id=None,
            said=one_time_transfer.SaidOnItsForm(
                goals=SideGoals(from_goal_split_id=splits.all_of_it),
            ),
        ), calendar_for(put_by.user_id).span_containing(_FEB_8),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    assert SideGoals.of(back) == SideGoals(splits.all_of_it, None)

    definition = back.template
    accounts = moved(
        accounts_of(definition),
        MoneyAccounts(
            from_account_id=empty_savings(seed_user, "Reserve").id, to_account_id=checking.id,
        ), None,
    )
    transfer_service.write_definition_sides(
        definition, accounts, {}, of=accounts.newest,
    )
    db.session.flush()
    transfer_recurrence.propagate_to_unruled_template(definition, [back])
    db.session.commit()

    assert (SideGoals.of(back), SideGoals.of(definition)) == (SideGoals(), SideGoals())
