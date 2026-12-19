"""A placed balance is withdrawn only by a change in the days it rests on.

Rulings **plan#4869** (importing) and **plan#4873** (deleting), Josh
2026-12-19; finding **plan#4871**.  A placement rests on the unbroken stretch
of imported days leading up to it.  Until the rulings every placement on or
after the earliest changed day went, so a March statement withdrew August's
proven balance though it changed none of August's lines, and August was left
priced by nothing.

``test_anchor/test_the_release.py`` grades the release row itself and ``test_undo`` the delete
door; these grade WHICH placements go, pure and then through both doors.  The
March figures are ``test_worked_back_opening``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.statement_import import (
    bank_levels,
    delete_import,
    fold_bank_balances,
    import_history,
)
from app.services.statement_import._anchor import LineChange

from .test_worked_back_opening import (
    _MARCH_1,
    _MARCH_5,
    _MARCH_10,
    _MARCH_12,
    _MARCH_20,
    _upload,
)

#: The run 03-05..03-10 and, after a gap, 03-20..03-25.
_RUNS = [
    (date(2026, 3, 5), date(2026, 3, 10)),
    (date(2026, 3, 20), date(2026, 3, 25)),
]

#: August, which proves 2,000.00 - 10.00 - 5.00 = 1,985.00 on 08-21.
_AUGUST = [
    (date(2026, 8, 3), "-10.00", "POS DEBIT (Food Lion)"),
    (date(2026, 8, 21), "-5.00", "POS DEBIT (Shell)"),
]


def _march(*days):
    """Return *days* of March 2026 as dates."""
    return tuple(date(2026, 3, day) for day in days)


def _standing(seed_user):
    """Return ``{day: figure}`` over the account's standing placements."""
    return {
        level.observed_on: level.anchor_balance
        for level, release in bank_levels(seed_user["account"].id)
        if release is None
    }


class TestTheStretchAPlacementRestsOn:
    """:meth:`LineChange.undercuts_from`, pure."""

    @pytest.mark.parametrize(
        "changed, placed_on, undercut_from",
        [
            # Both ends of the stretch are inside it ...
            (_march(5), 10, 5),
            (_march(10), 10, 10),
            # ... the day before it and the day after the placement are not.
            (_march(4), 10, None),
            (_march(11), 10, None),
            # One line before the stretch and another inside it: the day named
            # is the one the placement was worked out without.
            (_march(1, 8), 10, 8),
            (_march(8, 6), 10, 6),
            # The other run's lines, and the gap's, are no part of it.
            (_march(8, 15), 25, None),
            (_march(8, 21), 25, 21),
            # The balance a run STARTS from rests on no line of it.
            (_march(4, 5), 4, None),
            ((), 10, None),
        ],
    )
    def test_only_a_day_inside_the_stretch_undercuts_it(
        self, changed, placed_on, undercut_from,
    ):
        """Each case names the earliest changed day the placement rests on."""
        change = LineChange(days=changed, runs=_RUNS)

        assert change.undercuts_from(date(2026, 3, placed_on)) == (
            None if undercut_from is None else date(2026, 3, undercut_from)
        )


class TestAnImportWithdrawsOnlyWhatItUndercuts:
    """Through the upload door."""

    def test_an_OLDER_file_across_a_GAP_keeps_the_newer_balance(
        self, app, db, seed_user,
    ):
        """The ruling's example: both files prove themselves, 1,985.00 on
        08-21 and then 470.00 on 03-05 (500.00 - 20.00 - 10.00).  Both stand,
        and August is still priced."""
        _upload(
            seed_user, _AUGUST, "1985.00", "08/21/2026", proved_from="2000.00",
        )

        older = _upload(
            seed_user, [_MARCH_1, _MARCH_5], "470.00", "03/05/2026",
            proved_from="500.00",
        )

        assert older.anchors_released == 0
        assert _standing(seed_user) == {
            date(2026, 3, 5): Decimal("470.00"),
            date(2026, 8, 21): Decimal("1985.00"),
        }
        assert fold_bank_balances(
            seed_user["account"].id, [date(2026, 8, 3)],
        ).balances == {date(2026, 8, 3): Decimal("1990.00")}

    def test_an_older_file_ending_the_day_BEFORE_keeps_it_too(
        self, app, db, seed_user,
    ):
        """No gap, and still no line in the stretch: 03-01..03-04 joins the
        run 03-05..03-10, whose 965.00 was worked out over its own lines.
        The older file's 980.00 is that run's opening, so the two agree."""
        _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
            proved_from="980.00",
        )

        older = _upload(
            seed_user,
            [_MARCH_1, (date(2026, 3, 4), "-1.00", "POS DEBIT (Kiosk)")],
            "980.00", "03/04/2026", proved_from="1001.00",
        )

        assert older.anchors_released == 0
        assert _standing(seed_user) == {
            date(2026, 3, 4): Decimal("980.00"),
            date(2026, 3, 10): Decimal("965.00"),
        }

    def test_a_LONGER_file_keeps_the_balance_it_was_worked_back_from(
        self, app, db, seed_user,
    ):
        """Ruling **plan#4859**'s example: 03-01 and 03-12 are new and neither
        is in 03-05..03-10, so the 965.00 stands beside the 962.00 -- and the
        one run they now share checks one against the other, 962.00 + 3.00."""
        _upload(seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026")

        longer = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "962.00", "03/12/2026",
        )

        assert longer.anchors_released == 0
        assert _standing(seed_user) == {
            date(2026, 3, 10): Decimal("965.00"),
            date(2026, 3, 12): Decimal("962.00"),
        }
        [run] = fold_bank_balances(seed_user["account"].id, []).runs
        assert run.anchor.day == date(2026, 3, 12)
        [checked] = run.checkpoints
        assert (checked.day, checked.walked) == (
            date(2026, 3, 10), Decimal("965.00"),
        )
        assert checked.agrees

    def test_a_line_added_INSIDE_the_stretch_withdraws_it_and_names_that_day(
        self, app, db, seed_user,
    ):
        """The control, and why every new day is passed: the same file with
        -6.00 on 03-08.  The earliest new day is 03-01, which undercuts
        nothing; the release names 03-08, the line the 965.00 was worked out
        without."""
        first = _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
        )

        longer = _upload(
            seed_user,
            [
                _MARCH_1, _MARCH_5,
                (date(2026, 3, 8), "-6.00", "POS DEBIT (Late)"),
                _MARCH_10, _MARCH_12,
            ],
            "956.00", "03/12/2026",
        )

        assert longer.anchors_released == 1
        assert _standing(seed_user) == {date(2026, 3, 12): Decimal("956.00")}
        [release] = [
            release for level, release in bank_levels(seed_user["account"].id)
            if level.statement_import_id == first.import_id
        ]
        assert release.released_by_import_id == longer.import_id
        assert release.lines_changed_from == date(2026, 3, 8)


class TestADeleteWithdrawsByTheSameRule:
    """Through the delete door, against the confirmation it previews with."""

    def test_deleting_an_older_file_across_a_GAP_keeps_the_newer_balance(
        self, app, db, seed_user,
    ):
        """March goes and August's 1,985.00 stands; the confirmation had
        promised that nothing else would be withdrawn."""
        user_id, account_id = seed_user["user"].id, seed_user["account"].id
        older = _upload(
            seed_user, [_MARCH_1, _MARCH_5], "470.00", "03/05/2026",
            proved_from="500.00",
        )
        _upload(
            seed_user, _AUGUST, "1985.00", "08/21/2026", proved_from="2000.00",
        )
        previewed = {
            row.import_id: row.removes.anchors
            for row in import_history(user_id, account_id)
        }

        removal = delete_import(older.import_id, user_id, account_id)

        assert previewed[older.import_id] == 0
        assert removal.anchors_released == 0
        assert _standing(seed_user) == {
            date(2026, 8, 21): Decimal("1985.00"),
        }

    def test_deleting_lines_INSIDE_the_stretch_still_withdraws_it(
        self, app, db, seed_user,
    ):
        """The control: 03-01..03-10 and then 03-11..03-20 are one stretch, so
        the later file's 955.00 rests on the lines the delete removes, and
        the confirmation says one placement goes."""
        user_id, account_id = seed_user["user"].id, seed_user["account"].id
        earlier = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10],
            "965.00", "03/10/2026", proved_from="1000.00",
        )
        _upload(
            seed_user,
            [
                (date(2026, 3, 11), "-1.00", "POS DEBIT (Kiosk)"),
                (date(2026, 3, 12), "-2.00", "POS DEBIT (Lowes)"), _MARCH_20,
            ],
            "955.00", "03/20/2026", proved_from="965.00",
        )
        previewed = {
            row.import_id: row.removes.anchors
            for row in import_history(user_id, account_id)
        }

        removal = delete_import(earlier.import_id, user_id, account_id)

        assert previewed[earlier.import_id] == 1
        assert removal.anchors_released == 1
        assert _standing(seed_user) == {}
