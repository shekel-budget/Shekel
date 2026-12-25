"""A placed balance is withdrawn only by a change in the days it rests on.

**ruling#4869** (importing), **ruling#4873** (deleting) and **ruling#4890**
(which days), Josh 2026-12-19; **finding#4871**.  A placement rests on the
unbroken stretch of days leading up to it that were imported when it was
worked out.  Until the first two every placement on or after the earliest
changed day went, so a March statement withdrew August's proven balance though
it changed none of August's lines, and August was left priced by nothing.
Until the third, days imported later joined the stretch, so importing a longer
file and deleting it withdrew a balance it had no part in.

``test_anchor/test_the_release.py`` grades the release row itself and ``test_undo`` the delete
door; these grade WHICH placements go, pure and then through both doors.  The
March figures are ``test_worked_back_opening``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import AccountAnchorHistory
from app.services.bank_file_coverage import covered_runs
from app.services.statement_import import (
    bank_levels,
    bank_record,
    delete_import,
    fold_bank_balances,
    import_history,
)
from app.services.statement_import._anchor import LineChange
from app.services.statement_import._balance import (
    Placement,
    placements_of,
    standing_bank_levels,
)

from tests._test_helpers import capture_sql_statements

from ._placement_builder import _seed_import
from .test_worked_back_opening import (
    _MARCH_1,
    _MARCH_5,
    _MARCH_10,
    _MARCH_12,
    _MARCH_20,
    _upload,
)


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
        "changed, stretch, undercut_from",
        [
            # Both ends of the stretch are inside it ...
            (_march(5), (5, 10), 5),
            (_march(10), (5, 10), 10),
            # ... the day before it and the day after the placement are not.
            (_march(4), (5, 10), None),
            (_march(11), (5, 10), None),
            # One line before the stretch and another inside it: the day named
            # is the one the placement was worked out without.
            (_march(1, 8), (5, 10), 8),
            (_march(8, 6), (5, 10), 6),
            # Another stretch's lines, and the gap's, are no part of it.
            (_march(8, 15), (20, 25), None),
            (_march(8, 21), (20, 25), 21),
            # The balance a stretch STARTS from rests on no line of it.
            (_march(4, 5), (5, 4), None),
            ((), (5, 10), None),
        ],
    )
    def test_only_a_day_inside_the_stretch_undercuts_it(
        self, changed, stretch, undercut_from,
    ):
        """Each case names the earliest changed day the placement rests on."""
        rests_from, placed_on = _march(*stretch)
        placement = Placement(
            level=AccountAnchorHistory(observed_on=placed_on),
            rests_from=rests_from,
        )

        assert LineChange(days=changed).undercuts_from(placement) == (
            None if undercut_from is None else date(2026, 3, undercut_from)
        )


class TestTheDaysAPlacementWasWorkedOutOver:
    """:func:`placements_of`: the record as it stood at each placement."""

    def test_each_reads_the_windows_up_to_and_including_its_own(
        self, app, db, seed_user,
    ):
        """Four files in the order they ran, **ruling#4890**.

        03-05..03-10 stands alone.  03-01..03-04 touches it, so the two are
        one stretch from 03-01.  03-20..03-25 is across a gap, and its figure
        is for 03-19, the balance it starts from.  03-11..03-19 then closes
        the gap: the whole month is one run now, and only its own figure was
        worked out over that.  One query answers for all four.
        """
        account = seed_user["account"]
        for (first, last), placed_on in (
            (_march(5, 10), 10), (_march(1, 4), 4),
            (_march(20, 25), 19), (_march(11, 19), 15),
        ):
            _seed_import(
                db, account, stated="100.00",
                effective_on=date(2026, 3, placed_on), period=(first, last),
                file_name=f"{first.day}.csv",
            )
        levels = standing_bank_levels(account.id)

        placements, statements = capture_sql_statements(
            lambda: placements_of(account.id, levels),
        )

        assert [
            (one.level.observed_on.day, one.rests_from.day)
            for one in placements
        ] == [(10, 5), (4, 1), (19, 20), (15, 1)]
        assert covered_runs(account.id) == [_march(1, 25)]
        assert len(statements) == 1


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
        """**ruling#4859**'s example: 03-01 and 03-12 are new and neither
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

    @pytest.mark.parametrize(
        "late_day, standing",
        [
            # 03-03 is in 03-01..03-12 and not in 03-05..03-10 ...
            (3, {10: "965.00", 14: "961.00"}),
            # ... and 03-08 is in both.
            (8, {14: "961.00"}),
        ],
    )
    def test_a_late_line_withdraws_only_balances_BUILT_over_its_day(
        self, app, db, seed_user, late_day, standing,
    ):
        """**ruling#4890**: the days imported when it was worked out.

        965.00 was proved over 03-05..03-10 alone; the longer file's 962.00
        over 03-01..03-12.  A third file then shows a -6.00 the first two
        missed: 1,006.00 - 20.00 - 6.00 - 10.00 - 5.00 - 3.00 - 1.00 = 961.00.
        On 03-03 it takes the 962.00 only.  The longer file has since joined
        03-03 onto 03-05..03-10, and the 965.00 was never worked out over it.
        """
        _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
            proved_from="980.00",
        )
        _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "962.00", "03/12/2026", proved_from="1000.00",
        )

        late = _upload(
            seed_user,
            sorted([
                _MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12,
                (date(2026, 3, late_day), "-6.00", "POS DEBIT (Late)"),
                (date(2026, 3, 14), "-1.00", "POS DEBIT (Kiosk)"),
            ]),
            "961.00", "03/14/2026", proved_from="1006.00",
        )

        assert _standing(seed_user) == {
            date(2026, 3, day): Decimal(figure)
            for day, figure in standing.items()
        }
        assert late.anchors_released == 3 - len(standing)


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
            for row in import_history(
                user_id, account_id, bank_record(account_id),
            ).records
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
            for row in import_history(
                user_id, account_id, bank_record(account_id),
            ).records
        }

        removal = delete_import(earlier.import_id, user_id, account_id)

        assert previewed[earlier.import_id] == 1
        assert removal.anchors_released == 1
        assert _standing(seed_user) == {}

    def test_importing_a_file_and_DELETING_it_leaves_every_other_balance(
        self, app, db, seed_user,
    ):
        """**ruling#4890**'s example: 965.00 over 03-05..03-10, then a
        longer 03-01..03-12 imported and deleted.  The record is the first
        file's again, and so is the balance it proved."""
        user_id, account_id = seed_user["user"].id, seed_user["account"].id
        _upload(
            seed_user, [_MARCH_5, _MARCH_10], "965.00", "03/10/2026",
            proved_from="980.00",
        )
        mistaken = _upload(
            seed_user, [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12],
            "962.00", "03/12/2026", proved_from="1000.00",
        )
        previewed = {
            row.import_id: row.removes.anchors
            for row in import_history(
                user_id, account_id, bank_record(account_id),
            ).records
        }

        removal = delete_import(mistaken.import_id, user_id, account_id)

        assert previewed[mistaken.import_id] == 0
        assert removal.anchors_released == 0
        assert _standing(seed_user) == {date(2026, 3, 10): Decimal("965.00")}
        assert fold_bank_balances(
            account_id, [date(2026, 3, 5)],
        ).balances == {date(2026, 3, 5): Decimal("970.00")}

    def test_EVERY_deleted_day_is_asked_about_not_the_earliest_alone(
        self, app, db, seed_user,
    ):
        """The lines that go are on 03-01 and 03-08, and only the second is
        in the days the 982.00 was worked out over, 03-05..03-12.

        The first file shows an 03-08 charge the second does not; the third
        shows it again, with an 03-01 one that is new.  Deleting the first
        takes no line, since another file shows each of its three.  Deleting
        the third then takes both.
        """
        user_id, account_id = seed_user["user"].id, seed_user["account"].id
        march_8 = (date(2026, 3, 8), "-6.00", "POS DEBIT (Kiosk)")
        first = _upload(
            seed_user, [_MARCH_5, march_8, _MARCH_10], "985.00", "03/10/2026",
            proved_from="1006.00",
        )
        _upload(
            seed_user, [_MARCH_5, _MARCH_10, _MARCH_12], "982.00",
            "03/12/2026", proved_from="1000.00",
        )
        third = _upload(
            seed_user, [_MARCH_1, _MARCH_5, march_8, _MARCH_10], "985.00",
            "03/10/2026", proved_from="1026.00",
        )
        assert third.anchors_released == 0
        emptied = delete_import(first.import_id, user_id, account_id)
        assert (emptied.lines_removed, emptied.anchors_released) == (0, 0)
        previewed = {
            row.import_id: row.removes.anchors
            for row in import_history(
                user_id, account_id, bank_record(account_id),
            ).records
        }

        removal = delete_import(third.import_id, user_id, account_id)

        assert removal.lines_removed == 2
        assert previewed[third.import_id] == 1
        assert removal.anchors_released == 1
        assert _standing(seed_user) == {}
