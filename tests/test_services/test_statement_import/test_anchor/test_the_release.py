"""A placed balance is withdrawn when the lines it rests on change: the release row the two doors
append, and which placements rest on a changed day.
"""

from datetime import date
from decimal import Decimal

from app.models.account import AccountAnchorHistory
from app.services.statement_import import release_anchors_from
from app.services.statement_import._anchor import resting_on
from app.services.statement_import._balance import standing_bank_levels
from tests.test_services.test_statement_import._placement_builder import (
    _change,
    _placement,
    _seed_import,
)

from ._helpers import _FILE_CHAIN


class TestTheDoorsThatChangeLinesReleaseTheAnchorsTheyUndercut:
    """An anchor is a conclusion drawn from lines at or before its own day.

    Two defects were reproduced as SILENTLY WRONG OPENINGS by independent
    adversarial reviews on 2026-08-23 -- a later export inserting a line into a
    day an earlier anchor had priced, and a delete removing the lines an anchor
    rested on -- and one rule closes both: the evidence moved, so the
    conclusion goes.

    **A release is an APPENDED row since plan step ``balance:X-bj-1``**: the
    level relation is append-only at the database tier, so the withdrawal is
    a ``budget.anchor_releases`` row naming the level and the import whose
    lines changed, and a level STANDS when no release names it.  Every case
    here therefore seeds the CAUSE -- the import that recorded the changing
    line -- because both doors have one and the door's own id is what it
    passes.
    """

    def test_it_releases_an_anchor_at_or_after_the_changed_day(
        self, app, db, seed_user,
    ):
        """A line recorded inside an anchor's window was not in its solve."""
        row = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        cause = _seed_import(
            db, seed_user["account"],
            lines=[(date(2026, 3, 2), "-15.00")], file_name="later.csv",
        )

        assert release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 2), cause.id),
        ) == 1
        level, release = _placement(db, row)
        # The level is untouched -- append-only -- and the release names
        # the cause and the day.
        assert level.observed_on == date(2026, 3, 3)
        assert release is not None
        assert release.anchor_id == level.id
        assert release.released_by_import_id == cause.id
        assert release.lines_changed_from == date(2026, 3, 2)
        assert standing_bank_levels(seed_user["account"].id) == []

    def test_it_LEAVES_an_anchor_that_predates_the_change(
        self, app, db, seed_user,
    ):
        """A line after an anchor's day says nothing about days before it."""
        row = _seed_import(
            db, seed_user["account"], stated="1100.00",
            effective_on=date(2026, 3, 1), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        cause = _seed_import(
            db, seed_user["account"],
            lines=[(date(2026, 3, 2), "-15.00")], file_name="later.csv",
        )

        assert release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 2), cause.id),
        ) == 0
        level, release = _placement(db, row)
        assert level.observed_on == date(2026, 3, 1)
        assert release is None

    def test_the_recording_import_is_EXCLUDED_from_its_own_release(
        self, app, db, seed_user,
    ):
        """It solved against its own COMPLETE line list, so nothing undercuts it."""
        row = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )

        assert release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 2), row.id),
        ) == 0
        level, release = _placement(db, row)
        assert level.observed_on == date(2026, 3, 3)
        assert release is None

    def test_it_is_scoped_to_ITS_OWN_account(
        self, app, db, seed_user, seed_second_user,
    ):
        """Another owner's anchors are not this owner's to release."""
        other = _seed_import(
            db, seed_second_user["account"], stated="9000.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "8000.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
            file_name="other.csv",
        )
        cause = _seed_import(
            db, seed_user["account"],
            lines=[(date(2026, 3, 1), "-15.00")], file_name="mine.csv",
        )

        assert release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 1), cause.id),
        ) == 0
        level, release = _placement(db, other)
        assert level.observed_on == date(2026, 3, 3)
        assert release is None

    def test_a_released_level_is_released_ONCE(self, app, db, seed_user):
        """A withdrawn level rests on nothing: a second change releases nothing.

        ``resting_on`` reads STANDING levels, so the second door finds none,
        and ``uq_anchor_releases_anchor`` would refuse a second row anyway.
        """
        row = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        first = _seed_import(
            db, seed_user["account"],
            lines=[(date(2026, 3, 2), "-15.00")], file_name="first.csv",
        )
        second = _seed_import(
            db, seed_user["account"],
            lines=[(date(2026, 3, 2), "-20.00")], file_name="second.csv",
        )
        assert release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 2), first.id),
        ) == 1

        assert release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 2), second.id),
        ) == 0
        _level, release = _placement(db, row)
        assert release.released_by_import_id == first.id

    def test_deleting_the_CAUSE_keeps_the_release_and_nulls_the_cause(
        self, app, db, seed_user,
    ):
        """The one UPDATE the append-only refusal admits: the key's SET NULL.

        The level stays withdrawn -- nothing re-instates it -- and the release
        keeps the day whose lines changed; only the import it named is gone.
        Committed, because the refusal's DELETE arm is a deferred constraint
        trigger and the audit row is the record that survives.
        """
        row = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        cause = _seed_import(
            db, seed_user["account"],
            lines=[(date(2026, 3, 2), "-15.00")], file_name="later.csv",
        )
        release_anchors_from(
            seed_user["account"].id,
            _change(seed_user["account"].id, date(2026, 3, 2), cause.id),
        )
        db.session.commit()

        db.session.delete(cause)
        db.session.commit()

        _level, release = _placement(db, row)
        assert release is not None
        assert release.released_by_import_id is None
        assert release.lines_changed_from == date(2026, 3, 2)
        assert standing_bank_levels(seed_user["account"].id) == []


class TestWhichPlacementsRestOnAChangedDay:
    """``resting_on`` over ``standing_bank_levels``: THE predicate, stated once.

    Plan step ``bank_import:X-gr``, finding **BI-490**.  The release door acts
    on this list and the delete confirmation counts it, so what the pair
    answers is graded on its own rather than only through the release -- the
    cases above change a day strictly BEFORE a placement, and none of them
    graded the boundary.

    **The pair is imported from the package's private modules.**  The
    partition of the release into a fetch and a predicate has no importer
    outside the package, so exporting it from ``statement_import.__init__``
    would be the public surface ``CLAUDE.md`` rule 13 forbids.  Reaching into
    it from the module's own tests is the allowance ``test_merchant_schema``
    takes for ``_merchants``.
    """

    def test_a_placement_ON_the_changed_day_itself_rests_on_it(
        self, app, db, seed_user,
    ):
        """The boundary is inclusive: a placement at *d* rests on *d*'s lines.

        A placement is a conclusion drawn from the lines at or before its own
        day, so a line recorded ON that day was not in its solve.  Written
        ``>`` instead of ``>=`` this reads empty on the first assertion.
        """
        row = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        standing = standing_bank_levels(seed_user["account"].id)

        assert [
            one.statement_import_id
            for one in resting_on(standing, _change(
                seed_user["account"].id, date(2026, 3, 3),
            ))
        ] == [row.id]
        assert resting_on(standing, _change(
                seed_user["account"].id, date(2026, 3, 4),
            )) == []

    def test_standing_bank_levels_holds_the_PLACED_ones_only(
        self, app, db, seed_user,
    ):
        """A claim with no placement owns no level and is not fetched.

        And the OWNER's own levels are not bank levels: an assertion typed
        through the true-up door sits in the same relation since plan step
        ``balance:X-bj-1`` and names no import, so it can neither anchor the
        bank walk nor be released by a line change.
        """
        placed = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        _seed_import(
            db, seed_user["account"], stated="2459.60",
            lines=[(date(2026, 3, 5), "10.00")],
            period=(date(2026, 3, 5), date(2026, 3, 5)),
            file_name="unplaced.csv",
        )
        db.session.add(AccountAnchorHistory(
            account_id=seed_user["account"].id,
            anchor_balance=Decimal("1085.00"),
            observed_on=date(2026, 3, 3),
        ))
        db.session.flush()

        assert [
            one.statement_import_id
            for one in standing_bank_levels(seed_user["account"].id)
        ] == [placed.id]

    def test_the_exclusion_leaves_the_named_import_and_no_other(
        self, app, db, seed_user,
    ):
        """Two placements rest on the day; naming one leaves exactly the other."""
        first = _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )
        second = _seed_import(
            db, seed_user["account"], stated="1095.00",
            effective_on=date(2026, 3, 5), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 5), "10.00")],
            period=(date(2026, 3, 4), date(2026, 3, 5)),
            file_name="second.csv",
        )
        standing = standing_bank_levels(seed_user["account"].id)

        def imports_of(levels):
            return [one.statement_import_id for one in levels]

        assert imports_of(
            resting_on(standing, _change(
                seed_user["account"].id, date(2026, 3, 1), first.id,
            )),
        ) == [second.id]
        assert imports_of(
            resting_on(standing, _change(
                seed_user["account"].id, date(2026, 3, 1), second.id,
            )),
        ) == [first.id]
        assert imports_of(
            resting_on(standing, _change(
                seed_user["account"].id, date(2026, 3, 1),
            )),
        ) == [first.id, second.id]
