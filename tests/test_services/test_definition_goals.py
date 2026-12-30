"""Which goals a definition's transfers are for on each day, and what a save leaves them for.

step#7072's task#7660: :mod:`app.services.definition_goals`.  The accounts and the splits are
made up and stored nowhere: account 2's splits are 20 and up, account 3's 30 and up.
"""

from datetime import date

import pytest

from app.models.ended_accounts import TransferEndedAccounts
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import MoneyAccounts, accounts_of, moved
from app.services.definition_goals import (
    DefinitionSays,
    goals_followed,
    goals_left_by,
    goals_of,
)
from app.services.goal_splits import SideGoals
from app.utils.by_day import ByDay

_FEB_9, _FEB_10 = date(2026, 2, 9), date(2026, 2, 10)
_FEB_28, _MAR_1 = date(2026, 2, 28), date(2026, 3, 1)
_MAR_14, _MAR_15 = date(2026, 3, 14), date(2026, 3, 15)

#: The account money leaves, and the two it goes to.
_CHECKING, _SAVINGS, _HOUSE = 1, 2, 3


def _to(account_id):
    """The accounts of a transfer from checking to *account_id*."""
    return MoneyAccounts(from_account_id=_CHECKING, to_account_id=account_id)


def _put_by(account_id, split_id, *ended):
    """A definition into *account_id* for *split_id*, and each earlier (day, account, split)."""
    return TransferTemplate(
        newest_from_account_id=_CHECKING, newest_to_account_id=account_id,
        to_goal_split_id=split_id,
        ended_accounts=[
            TransferEndedAccounts(
                until_day=until_day, from_account_id=_CHECKING, to_account_id=its_account,
                to_goal_split_id=its_split,
            )
            for until_day, its_account, its_split in ended
        ],
    )


def _by_day(newest, *ended):
    """The split of the side money goes to, by day, as :func:`goals_of` answers it."""
    return ByDay(
        SideGoals(to_goal_split_id=newest),
        tuple((day, SideGoals(to_goal_split_id=split)) for day, split in ended),
    )


def _left(definition, stated, *, starts, to=None, typed=None):
    """The goals a save of *stated* leaves, which may send the money *to* another account."""
    before = accounts_of(definition)
    accounts = before if to is None else moved(before, _to(to), typed)
    return goals_left_by(
        definition, accounts, stated, of=accounts.newest, starts=starts,
    )


def _names(split_id):
    """A form's answer for the side the money goes to."""
    return {"to_goal_split_id": split_id}


def test_what_a_definition_names_on_each_day():
    """21 since Mar 1 and 20 until then, whatever order its earlier sets are held in."""
    definition = _put_by(
        _SAVINGS, 21, (_FEB_28, _SAVINGS, 20), (_FEB_9, _SAVINGS, None),
    )

    assert goals_of(definition) == _by_day(21, (_FEB_9, None), (_FEB_28, 20))


def test_a_change_of_goals_alone_is_no_change_of_account():
    """The two sets name one account, so who asks for its accounts sees one stretch."""
    definition = _put_by(_SAVINGS, 21, (_FEB_28, _SAVINGS, 20))

    assert accounts_of(definition) == ByDay(_to(_SAVINGS))


class TestTheSameAccount:
    """A save that leaves the money going where it went."""

    def test_from_a_day(self):
        """20 until Feb 28, and 21 from Mar 1."""
        assert _left(_put_by(_SAVINGS, 20), _names(21), starts=_MAR_1) == _by_day(
            21, (_FEB_28, 20),
        )

    def test_on_every_day(self):
        """A transfer that does not repeat has no days: what is kept of the 20 is nothing."""
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _SAVINGS, 22))

        assert _left(definition, _names(21), starts=None) == _by_day(21)

    def test_none_named_any_more(self):
        """The box emptied from Mar 1: the money is then the goal's with the rest."""
        assert _left(_put_by(_SAVINGS, 20), _names(None), starts=_MAR_1) == _by_day(
            None, (_FEB_28, 20),
        )

    @pytest.mark.parametrize("stated", [{}, _names(21)], ids=["unsaid", "as drawn"])
    def test_a_change_still_to_come_stands(self, stated):
        """21 waits for Mar 1.  A rename on Feb 10 posts nothing of it, or the 21 it was drawn."""
        definition = _put_by(_SAVINGS, 21, (_FEB_28, _SAVINGS, 20))

        assert _left(definition, stated, starts=_FEB_10) == _by_day(21, (_FEB_28, 20))

    def test_a_change_before_one_still_to_come(self):
        """21 waited for Mar 1, and 22 from Feb 10 is in its place too."""
        definition = _put_by(_SAVINGS, 21, (_FEB_28, _SAVINGS, 20))

        assert _left(definition, _names(22), starts=_FEB_10) == _by_day(22, (_FEB_9, 20))

    def test_a_day_on_another_account_keeps_its_own(self):
        """Into the house fund for its 30 until Feb 28: savings' 21 is no split of it."""
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

        assert _left(definition, _names(21), starts=None) == _by_day(21, (_FEB_28, 30))


class TestAnotherAccount:
    """A save that sends the money elsewhere."""

    @pytest.mark.parametrize(("stated", "since"), [({}, None), (_names(30), 30)])
    def test_from_a_day(self, stated, since):
        """To the house fund from Mar 1: savings' 20 until then, and what is named there since."""
        left = _left(
            _put_by(_SAVINGS, 20), stated, to=_HOUSE, typed=_MAR_1, starts=_MAR_1,
        )

        assert left == _by_day(since, (_FEB_28, 20))

    @pytest.mark.parametrize(("stated", "since"), [({}, None), (_names(30), 30)])
    def test_with_no_day_typed(self, stated, since):
        """Every unpaid transfer moves, so each takes what is named there: the 20 is savings'."""
        left = _left(_put_by(_SAVINGS, 20), stated, to=_HOUSE, starts=_MAR_15)

        assert left == _by_day(since)

    def test_back_to_the_one_it_left(self):
        """It was on the house fund for 30 until Feb 28, so that stretch does not move.

        Sent back on Mar 15 with no day typed, for 31: savings' days since move and take it.
        """
        definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

        assert _left(definition, _names(31), to=_HOUSE, starts=_MAR_15) == _by_day(
            31, (_FEB_28, 30),
        )

    def test_the_side_not_changed_keeps_its_goals(self):
        """Out of savings for its 20 and into the house fund for 30, then out of checking."""
        definition = TransferTemplate(
            newest_from_account_id=_SAVINGS, newest_to_account_id=_HOUSE,
            from_goal_split_id=20, to_goal_split_id=30,
        )
        accounts = moved(accounts_of(definition), _to(_HOUSE), None)

        assert goals_left_by(
            definition, accounts, {}, of=accounts.newest, starts=_MAR_1,
        ) == ByDay(SideGoals(None, 30))


def test_goals_of_an_account_it_was_on_before():
    """Named on one transfer due by Feb 28, they are that account's: savings' 20 stands."""
    definition = _put_by(_SAVINGS, 20, (_FEB_28, _HOUSE, 30))

    assert goals_left_by(
        definition, accounts_of(definition), _names(31), of=_to(_HOUSE), starts=None,
    ) == _by_day(20, (_FEB_28, 31))


@pytest.mark.parametrize(("holds", "left_on", "expected"), [
    # It named what its definition did, so it takes what that names now.
    ((_SAVINGS, 20), _SAVINGS, 21),
    # Its owner picked these.
    ((_SAVINGS, 25), _SAVINGS, "its own"),
    # He picked none, where the definition named some.
    ((_SAVINGS, None), _SAVINGS, "its own"),
    # It goes to the definition's account, and what it named was another's.
    ((_HOUSE, 30), _SAVINGS, 21),
    # It stays where he put it, whatever it names there.
    ((_HOUSE, 30), _HOUSE, "its own"),
    ((_HOUSE, None), _HOUSE, "its own"),
])
def test_which_transfers_follow(holds, left_on, expected):
    """Its definition named 20 of savings' goals and names 21 now."""
    account_id, split_id = holds
    xfer = Transfer(
        from_account_id=_CHECKING, to_account_id=account_id, to_goal_split_id=split_id,
    )

    taken = goals_followed(
        xfer, _to(left_on), SideGoals(to_goal_split_id=20),
        DefinitionSays(_to(_SAVINGS), SideGoals(to_goal_split_id=21)),
    )

    assert taken.get("to_goal_split_id", "its own") == expected
    assert taken["from_goal_split_id"] is None
