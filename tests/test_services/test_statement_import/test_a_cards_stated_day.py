"""A card's balance goes on the day its file states, and is kept where it disagrees.

**ruling#5117** (Josh 2026-12-21).  Capital One's file says which day its balance
is for, so nothing is worked out: the balance is placed on that day when the file
covers it and nowhere otherwise, whatever else is recorded and in whatever order
the files come in.  Every case goes through the import door with a file in the
bank's shape, and every figure is made up.

Two sets of files, one card each.

**August**, each file downloaded on its own last day.  The card owes 40.00, then
63.70, then nothing, then 8.00::

    08-01  -40.00    -40.00
    08-03  -23.70    -63.70
    08-14  +63.70      0.00
    08-20   -8.00     -8.00

``aug04`` states 63.71 owed, a cent more than its charges come to.

**January to March**, every file downloaded on March 20, when 175.00 is owed::

    01-10 -100.00   -100.00
    02-12  -50.00   -150.00
    03-05  -25.00   -175.00
"""

from datetime import date
from decimal import Decimal
from itertools import permutations

import pytest

from app.enums import StatementBalanceEvidenceEnum, StatementSourceEnum
from app.extensions import db
from app.services.statement_import import (
    DayFinding,
    bank_record,
    delete_import,
    import_history,
    record_statement,
)
from tests._test_helpers import create_account_of_type

from . import _ofx_builder as ofx

_CORROBORATED = StatementBalanceEvidenceEnum.CORROBORATED
_UNCORROBORATED = StatementBalanceEvidenceEnum.UNCORROBORATED


def _aug(day):
    """Return a day of August 2026."""
    return date(2026, 8, day)


#: The last day the January to March files' balance could be for.
_MAR_20 = date(2026, 3, 20)

_FOOD = ofx.line(_aug(1), "-40.00", "FOOD LION")
_SHELL = ofx.line(_aug(3), "-23.70", "SHELL")
_PAID = ofx.line(_aug(14), "63.70", "CAPITAL ONE MOBILE PYMT")
_ACE = ofx.line(_aug(20), "-8.00", "ACE")

_JAN_10 = ofx.line(date(2026, 1, 10), "-100.00", "FOOD LION")
_FEB_12 = ofx.line(date(2026, 2, 12), "-50.00", "SHELL")
_MAR_05 = ofx.line(date(2026, 3, 5), "-25.00", "ACE")


def _file(lines, start, end, balance, stated_on=None):
    """Return a file over *start* to *end* stating *balance* as of *stated_on*.

    The balance's moment is noon in New York on that day, *end* when not given:
    a download made on the last day it covers.
    """
    return ofx.build(
        lines, start=start, end=end, balance=balance,
        as_of=f"{stated_on or end:%Y%m%d}160000.000",
    )


_AUGUST = {
    "aug04": _file([_SHELL, _FOOD], _aug(1), _aug(4), "-63.71"),
    "aug16": _file([_PAID, _SHELL], _aug(2), _aug(16), "0.00"),
    "aug21": _file([_ACE, _PAID], _aug(10), _aug(21), "-8.00"),
}

_MONTHS = {
    "jan": _file(
        [_JAN_10], date(2026, 1, 1), date(2026, 1, 31), "-175.00", _MAR_20,
    ),
    "feb": _file(
        [_FEB_12], date(2026, 2, 1), date(2026, 2, 28), "-175.00", _MAR_20,
    ),
    "mar": _file([_MAR_05], date(2026, 3, 1), _MAR_20, "-175.00"),
}


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's credit card, beside the seeded Checking account."""
    account = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("0.00"),
    )
    db.session.commit()
    return account


def _import(card, name, payload):
    """Record one file on the card through the import door."""
    return record_statement(
        account_id=card.id, user_id=card.user_id,
        source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        file_name=name, payload=payload,
    )


def _import_all(card, files, order):
    """Record *files* in *order* and return ``{name: outcome}``."""
    return {name: _import(card, name, files[name]) for name in order}


def _held(card):
    """Return ``{file name: (its day, how firmly)}`` as the statements page has it."""
    return {
        record.file_name: (record.balance.effective_on, record.balance.evidence)
        for record in import_history(
            card.user_id, card.id, bank_record(card.id),
        ).records
    }


def _bank_says(card, *days):
    """Return what the bank's side reads at the end of each of *days*."""
    balances = bank_record(card.id).sampled_at(days).balances
    return [balances.get(day) for day in days]


def _money(*figures):
    """Return each figure as money, ``None`` staying ``None``."""
    return [None if figure is None else Decimal(figure) for figure in figures]


class TestTheOrderTheFilesComeInDoesNotMatter:
    """One set of files, one answer."""

    @pytest.mark.parametrize("order", list(permutations(_AUGUST)), ids=",".join)
    def test_a_balance_a_CENT_OUT_holds_no_right_one_back(self, app, card, order):
        """08-16 and 08-21 agree across the 8.00 between them, so they confirm
        each other and the days are walked from them; 08-04 stays, a cent off."""
        _import_all(card, _AUGUST, order)

        assert _held(card) == {
            "aug04": (_aug(4), _UNCORROBORATED),
            "aug16": (_aug(16), _CORROBORATED),
            "aug21": (_aug(21), _CORROBORATED),
        }
        assert _bank_says(card, _aug(4), _aug(16), _aug(21)) == _money(
            "-63.70", "0.00", "-8.00",
        )
        (run,) = bank_record(card.id).runs
        assert run.anchor.file_name == "aug21"
        # -63.70 walked, less the -63.71 stated.
        assert [
            (point.file_name, point.difference) for point in run.checkpoints
        ] == [("aug04", Decimal("0.01")), ("aug16", Decimal("0.00"))]

    @pytest.mark.parametrize("order", list(permutations(_MONTHS)), ids=",".join)
    def test_only_the_file_that_REACHES_the_balances_day_places_it(
        self, app, card, order,
    ):
        """Three months downloaded together all state March 20's 175.00.  It was
        placed on January 31 and February 28 too when those came first."""
        outcomes = _import_all(card, _MONTHS, order)

        assert _held(card) == {
            "jan": (None, None), "feb": (None, None),
            "mar": (_MAR_20, _UNCORROBORATED),
        }
        assert [
            outcomes[name].balance.finding for name in ("jan", "feb", "mar")
        ] == [
            DayFinding.AFTER_THE_FILE, DayFinding.AFTER_THE_FILE,
            DayFinding.STATED,
        ]
        assert _bank_says(
            card, date(2026, 1, 31), date(2026, 2, 28), _MAR_20,
        ) == _money("-100.00", "-150.00", "-175.00")

    @pytest.mark.parametrize("order", [("early", "late"), ("late", "early")])
    def test_a_charge_that_shows_up_LATE_withdraws_no_balance(
        self, app, card, order,
    ):
        """The later file holds a 23.70 charge of 08-03 that the earlier one,
        downloaded on 08-04 and stating 40.00 owed, did not.  Both balances
        stay, 23.70 apart; nothing about the earlier one was worked out from the
        lines, so a line added under it takes nothing away."""
        outcomes = _import_all(card, {
            "early": _file([_FOOD], _aug(1), _aug(4), "-40.00"),
            "late": _file([_PAID, _SHELL], _aug(2), _aug(16), "0.00"),
        }, order)

        assert [one.anchors_released for one in outcomes.values()] == [0, 0]
        assert _held(card) == {
            "early": (_aug(4), _UNCORROBORATED),
            "late": (_aug(16), _UNCORROBORATED),
        }
        (run,) = bank_record(card.id).runs
        assert run.anchor.file_name == "late"
        # 0.00 less the 63.70 paid is -63.70 on 08-04, less the -40.00 stated.
        assert [point.difference for point in run.checkpoints] == _money("-23.70")


class TestABalanceTheFileDoesNotReach:
    """The lines are recorded, and the balance waits for a file that covers it."""

    def test_JANUARY_ALONE_then_the_whole_span(self, app, card):
        """The whole span is right in every respect.  It was placed on January 10,
        which made the bank's side 250.00 owed on March 20."""
        first = _import(card, "jan", _MONTHS["jan"])
        assert first.recorded_count == 1
        assert _bank_says(card, date(2026, 1, 31)) == [None]

        full = _import(card, "full", _file(
            [_MAR_05, _FEB_12, _JAN_10], date(2026, 1, 1), _MAR_20, "-175.00",
        ))

        assert full.balance.effective_on == _MAR_20
        assert full.balance.disagreement is None
        assert _bank_says(
            card, date(2026, 1, 31), date(2026, 2, 28), _MAR_20,
        ) == _money("-100.00", "-150.00", "-175.00")

    @pytest.mark.parametrize("stated_on, finding", [
        (_aug(8), DayFinding.BEFORE_THE_FILE),
        (_aug(9), DayFinding.STATED),
        (_aug(10), DayFinding.STATED),
        (_aug(15), DayFinding.STATED),
        (_aug(21), DayFinding.STATED),
        (_aug(22), DayFinding.AFTER_THE_FILE),
    ])
    def test_the_days_a_file_of_the_10th_to_the_21st_can_speak_for(
        self, app, card, stated_on, finding,
    ):
        """From the day before its first, which is the balance its first line
        moved, through its last.  08-15 is a day with no line on it."""
        outcome = _import(card, "one", _file(
            [_ACE, _PAID], _aug(10), _aug(21), "-8.00", stated_on,
        ))

        placed_on = stated_on if finding is DayFinding.STATED else None
        assert outcome.balance.finding is finding
        assert outcome.balance.effective_on == placed_on
        assert outcome.balance.stated_on == stated_on
        assert outcome.recorded_count == 2
        assert _held(card)["one"][0] == placed_on

    def test_a_file_with_NO_LINE_states_a_balance_all_the_same(self, app, card):
        """A quiet stretch: 8.00 was owed on 08-21 and still is on 08-31.  No line
        lies between the two, so neither confirms the other."""
        _import(card, "aug21", _AUGUST["aug21"])

        quiet = _import(card, "quiet", _file([], _aug(22), _aug(31), "-8.00"))

        assert quiet.balance.disagreement is None
        assert _held(card) == {
            "aug21": (_aug(21), _UNCORROBORATED),
            "quiet": (_aug(31), _UNCORROBORATED),
        }
        assert _bank_says(card, _aug(25)) == _money("-8.00")


class TestAMissingMonthHoldsNothingBack:
    """It amends ruling#1947 for a source that states its balance's day."""

    def test_both_sides_of_the_gap_are_placed_and_FILLING_it_joins_them(
        self, app, card,
    ):
        """January downloaded on its last day, then March: February's days have no
        balance, and March's stands on its own.  With February's 50.00 in, 100.00
        and 175.00 agree across it."""
        _import(card, "jan", _file(
            [_JAN_10], date(2026, 1, 1), date(2026, 1, 31), "-100.00",
        ))
        _import(card, "mar", _MONTHS["mar"])

        assert _held(card) == {
            "jan": (date(2026, 1, 31), _UNCORROBORATED),
            "mar": (_MAR_20, _UNCORROBORATED),
        }
        assert _bank_says(
            card, date(2026, 1, 31), date(2026, 2, 12), _MAR_20,
        ) == _money("-100.00", None, "-175.00")

        _import(card, "feb", _MONTHS["feb"])

        assert _held(card) == {
            "jan": (date(2026, 1, 31), _CORROBORATED), "feb": (None, None),
            "mar": (_MAR_20, _CORROBORATED),
        }
        assert _bank_says(card, date(2026, 2, 12)) == _money("-150.00")


class TestTheSameFileTwice:
    """An assumption must never confirm itself."""

    def test_it_is_placed_again_and_confirms_nothing(self, app, card):
        """The two are one figure said twice, and they do not disagree."""
        _import(card, "one", _AUGUST["aug16"])

        again = _import(card, "again", _AUGUST["aug16"])

        assert again.recorded_count == 0
        assert again.balance.disagreement is None
        assert _held(card) == {
            "one": (_aug(16), _UNCORROBORATED),
            "again": (_aug(16), _UNCORROBORATED),
        }


class TestDeletingOneOfTwoThatAgree:
    """The other states its own day, so it stands without the first."""

    @pytest.mark.parametrize("order", [("aug16", "aug21"), ("aug21", "aug16")])
    @pytest.mark.parametrize("deleted, survivor, day, figure", [
        ("aug16", "aug21", _aug(21), "-8.00"),
        ("aug21", "aug16", _aug(16), "0.00"),
    ])
    def test_the_survivor_keeps_its_day_and_loses_its_confirmation(
        self, app, card, order, deleted, survivor, day, figure,
    ):
        """Deleting 08-16 takes the charge of 08-03, which only it held.  Neither
        the act nor the sentence asking about it says a balance is released."""
        outcomes = _import_all(card, _AUGUST, order)
        assert _held(card)[survivor] == (day, _CORROBORATED)
        previewed = {
            record.file_name: record.removes.anchors
            for record in import_history(
                card.user_id, card.id, bank_record(card.id),
            ).records
        }

        removal = delete_import(
            outcomes[deleted].import_id, card.user_id, card.id,
        )

        assert removal.lines_removed == 1
        assert removal.anchors_released == 0
        assert previewed == {"aug16": 0, "aug21": 0}
        assert _held(card) == {survivor: (day, _UNCORROBORATED)}
        assert _bank_says(card, day) == _money(figure)


class TestWhatTheReceiptIsTold:
    """:attr:`ImportedBalance.disagreement`, read off the record afterwards."""

    def _said(self, outcome):
        """Return ``(the other file, the day compared on, what it comes to)``."""
        found = outcome.balance.disagreement
        return None if found is None else (
            found.recorded.file_name, found.on, found.comes_to,
        )

    def test_two_that_NOTHING_confirms_name_each_other(self, app, card):
        """63.71 owed on 08-04 less the 63.70 paid is 0.01 owed on 08-16."""
        outcomes = _import_all(card, _AUGUST, ("aug04", "aug16"))

        assert outcomes["aug04"].balance.disagreement is None
        assert self._said(outcomes["aug16"]) == (
            "aug04", _aug(16), Decimal("-0.01"),
        )

    def test_one_that_disagrees_with_a_CONFIRMED_pair_names_the_later(
        self, app, card,
    ):
        """8.00 owed on 08-21, taken back over the 8.00 and the 63.70 paid, is
        63.70 owed on 08-04."""
        outcomes = _import_all(card, _AUGUST, ("aug16", "aug21", "aug04"))

        assert self._said(outcomes["aug04"]) == (
            "aug21", _aug(4), Decimal("-63.70"),
        )

    def test_the_file_that_SETTLES_it_is_told_nothing(self, app, card):
        """08-21 agrees with 08-16, so what is in doubt is 08-04, which Books vs
        bank shows.  Told on this receipt, it would be told on every later one."""
        outcomes = _import_all(card, _AUGUST, ("aug04", "aug16", "aug21"))

        assert outcomes["aug21"].balance.evidence is _CORROBORATED
        assert self._said(outcomes["aug21"]) is None

    def test_two_CONFIRMED_pairs_that_disagree_are_named(self, app, card):
        """63.71 on 08-04 and 0.01 on 08-14 agree across the payment, and so do
        0.00 on 08-16 and 8.00 on 08-21: one error is in two of the files."""
        wrong = _file([_PAID, _SHELL], _aug(2), _aug(14), "-0.01")
        outcomes = _import_all(
            card, {**_AUGUST, "aug14": wrong},
            ("aug04", "aug14", "aug16", "aug21"),
        )

        assert {evidence for _day, evidence in _held(card).values()} == {
            _CORROBORATED,
        }
        # 0.01 owed on 08-14 and the 8.00 of 08-20.
        assert self._said(outcomes["aug21"]) == (
            "aug14", _aug(21), Decimal("-8.01"),
        )
