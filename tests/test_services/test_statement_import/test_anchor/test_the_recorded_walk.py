"""What the account's recorded statements say it held before a day: the walk from a placed balance
over the recorded lines, forward and backward, and the gap it will not cross.
"""

from datetime import date
from decimal import Decimal

from app.services.statement_import import CoverageGap
from tests.test_services.test_statement_import._placement_builder import (
    _seed_import,
    opening_of_a_file_on,
)

from ._helpers import _FILE_CHAIN, _CORROBORATED, _UNCORROBORATED


class TestTheRecordedHistoryWalk:
    """What this account's OWN recorded statements say it held before a day.

    Asked the way the import door asks it
    (:func:`~app.services.statement_import.window_opening`), of a file of one
    line on the day.
    """

    def test_it_answers_NOTHING_for_an_account_with_no_anchored_import(
        self, app, db, seed_user,
    ):
        """A first import has nothing to check against, and says so."""
        assert opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 1),
        ) is None

    def test_an_UNANCHORED_import_is_never_selected_as_the_anchor(
        self, app, db, seed_user,
    ):
        """The filter that stops a date-range export becoming the anchor.

        Without it the anchor selection returned a row whose placed day was
        ``None`` and the coverage test raised ``TypeError`` comparing a date
        against it -- a 500.  Found by adversarial review 2026-08-23.  (The
        selection moved into ``_balance`` at plan step
        ``bank_import:X-f6e-2``, became per run at ``balance:X-bj-1b``, and
        since ``balance:X-bj-1`` an unplaced import simply owns no level row;
        this reaches it through the public reader that consumes it.)
        """
        _seed_import(
            db, seed_user["account"], stated="2459.60", effective_on=None,
            evidence=None, lines=[(date(2026, 3, 1), "100.00")],
        )

        assert opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 5),
        ) is None

    def test_it_walks_FORWARD_from_an_anchor_over_the_recorded_lines(
        self, app, db, seed_user,
    ):
        """Everything through the anchor's day is already inside its figure.

        Anchor: 1085.00 at 03-03 over +100.00, -40.00, +25.00.  Asked for the
        balance before 03-04, the two sums cancel and the answer is the anchor
        itself.
        """
        _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00"),
                   (date(2026, 3, 2), "-40.00"),
                   (date(2026, 3, 3), "25.00")],
        )

        known = opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 4),
        )

        assert known.amount == Decimal("1085.00")

    def test_it_walks_BACKWARD_with_no_branch_deciding_the_sign(
        self, app, db, seed_user,
    ):
        """A day BEFORE the anchor subtracts, out of the same subtraction.

        Before 03-02: 1085.00 less the 03-02 (-40.00) and 03-03 (+25.00) lines
        is 1100.00.  Before the first line at all: less +100.00 too, so
        1000.00.
        """
        _seed_import(
            db, seed_user["account"], stated="1085.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00"),
                   (date(2026, 3, 2), "-40.00"),
                   (date(2026, 3, 3), "25.00")],
        )
        account_id = seed_user["account"].id

        assert opening_of_a_file_on(
            account_id, date(2026, 3, 2),
        ).amount == Decimal("1100.00")
        assert opening_of_a_file_on(
            account_id, date(2026, 3, 1),
        ).amount == Decimal("1000.00")

    def test_the_evidence_is_CAPPED_at_corroborated(self, app, db, seed_user):
        """Agreeing with a proved anchor is corroboration, not proof.

        The file being imported states no chain of its own, so it cannot
        inherit ``file_chain`` however strong the anchor behind it is.
        """
        _seed_import(
            db, seed_user["account"], stated="1100.00",
            effective_on=date(2026, 3, 1), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
        )

        known = opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 2),
        )

        assert known.evidence is _CORROBORATED

    def test_the_evidence_is_no_STRONGER_than_the_anchor_behind_it(
        self, app, db, seed_user,
    ):
        """The weakest link, at the database tier rather than in a unit."""
        _seed_import(
            db, seed_user["account"], stated="1100.00",
            effective_on=date(2026, 3, 1), evidence=_UNCORROBORATED,
            lines=[(date(2026, 3, 1), "100.00")],
        )

        known = opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 2),
        )

        assert known.evidence is _UNCORROBORATED

    def test_the_STRONGEST_anchor_is_chosen_not_the_most_recent(
        self, app, db, seed_user,
    ):
        """Recency is only the tie-break, and the comment saying otherwise was
        refuted.

        Two anchors on one account: a proved one at 03-01 and a later
        uncorroborated one at 03-02.  ``created_at`` is the IMPORT ACT's time,
        so ordering by it would take the weaker.  Walking from the proved
        anchor gives 1100.00 and corroboration; from the weaker one it would
        give 1150.00 and no corroboration.
        """
        account = seed_user["account"]
        _seed_import(
            db, account, stated="1100.00", effective_on=date(2026, 3, 1),
            evidence=_FILE_CHAIN, lines=[(date(2026, 3, 1), "100.00")],
            file_name="proved.csv",
        )
        _seed_import(
            db, account, stated="1150.00", effective_on=date(2026, 3, 2),
            evidence=_UNCORROBORATED, lines=[(date(2026, 3, 2), "50.00")],
            file_name="assumed.csv",
        )

        known = opening_of_a_file_on(account.id, date(2026, 3, 2))

        assert known.amount == Decimal("1100.00")
        assert known.evidence is _CORROBORATED

    def test_a_GAP_in_coverage_answers_NOTHING_rather_than_a_wrong_figure(
        self, app, db, seed_user,
    ):
        """ONE uncovered day is enough, which is the boundary that had no test.

        The anchor's import spans 03-01..03-03; 03-04 is covered by nothing, so
        a walk to 03-05 crosses a day whose lines nobody has imported.
        Answering a GAP sends the door to record the claim unsolved, which the
        receipt SAYS.  A pre-existing test asked this three MONTHS past the
        boundary and so could not see an off-by-one; mutating the comparison
        to ``>=`` left the whole suite green.  Found by adversarial review
        2026-08-23.
        """
        _seed_import(
            db, seed_user["account"], stated="1100.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00"),
                   (date(2026, 3, 3), "0.01")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )

        assert opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 5),
        ) == CoverageGap()

    def test_the_day_IMMEDIATELY_after_the_span_is_still_covered(
        self, app, db, seed_user,
    ):
        """The other side of that boundary, or the arm above passes vacuously.

        Asked for the balance before 03-04, the days strictly between the
        anchor (03-03) and it are EMPTY, so nothing can be missing.
        """
        _seed_import(
            db, seed_user["account"], stated="1100.00",
            effective_on=date(2026, 3, 3), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00"),
                   (date(2026, 3, 3), "0.01")],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )

        assert opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 4),
        ).amount == Decimal("1100.00")

    def test_it_sums_only_ITS_OWN_accounts_lines(
        self, app, db, seed_user, seed_second_user,
    ):
        """A real second account holding its own anchor and its own lines.

        **The previous version of this test could not fail.**  It asked for a
        NON-EXISTENT account id, so the anchor query returned ``None`` and
        execution never reached either sum -- deleting the account filter from
        both left the whole suite green while the walk summed every account's
        lines in the database into one owner's balance.  Found by adversarial
        review 2026-08-23.
        """
        _seed_import(
            db, seed_user["account"], stated="1100.00",
            effective_on=date(2026, 3, 1), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "100.00")],
        )
        _seed_import(
            db, seed_second_user["account"], stated="9000.00",
            effective_on=date(2026, 3, 1), evidence=_FILE_CHAIN,
            lines=[(date(2026, 3, 1), "8000.00")],
            file_name="other.csv",
        )

        known = opening_of_a_file_on(
            seed_user["account"].id, date(2026, 3, 2),
        )

        # 1100.00, not 1100.00 plus the other account's 8000.00 line.
        assert known.amount == Decimal("1100.00")


    def test_a_file_continuing_an_ASSUMED_run_opens_from_THAT_runs_anchor(
        self, app, db, seed_user,
    ):
        """Ruling **R-BAL66**: the anchor that priced the day is the cap.

        January holds a proved level; March, across an unimported February,
        holds an assumed 500.00 at 03-20.  A file starting 03-21 opens at
        500.00 -- walked from March's own anchor -- and is held
        ``uncorroborated``, never stronger than that anchor.  Before plan
        step ``balance:X-bj-1b`` the account-wide walk from the proved
        January level could not reach 03-20, so this file got no opening and
        a GUESSED day; it gets a SOLVED one now.
        """
        account = seed_user["account"]
        _seed_import(
            db, account, stated="1000.00", effective_on=date(2026, 1, 31),
            evidence=_FILE_CHAIN, lines=[(date(2026, 1, 31), "10.00")],
            file_name="january.csv",
        )
        _seed_import(
            db, account, stated="500.00", effective_on=date(2026, 3, 20),
            evidence=_UNCORROBORATED, file_name="march.csv",
            lines=[(date(2026, 3, 20), "-5.00")],
        )

        known = opening_of_a_file_on(account.id, date(2026, 3, 21))

        assert known.amount == Decimal("500.00")
        assert known.evidence is _UNCORROBORATED

    def test_a_file_starting_inside_a_GAP_still_opens_on_nothing(
        self, app, db, seed_user,
    ):
        """Two anchored runs either side of a gap reach nothing inside it."""
        account = seed_user["account"]
        _seed_import(
            db, account, stated="1000.00", effective_on=date(2026, 1, 31),
            evidence=_FILE_CHAIN, lines=[(date(2026, 1, 31), "10.00")],
            file_name="january.csv",
        )
        _seed_import(
            db, account, stated="500.00", effective_on=date(2026, 3, 20),
            evidence=_UNCORROBORATED, file_name="march.csv",
            lines=[(date(2026, 3, 20), "-5.00")],
        )

        assert opening_of_a_file_on(
            account.id, date(2026, 3, 10),
        ) == CoverageGap()

    def test_a_DISAGREEING_checkpoint_between_anchor_and_opening_changes_nothing(
        self, app, db, seed_user,
    ):
        """Ruling **R-BAL66**: reported on the page, and a gate on nothing.

        Anchor: proved 1000.00 at 03-05 over +100.00 (03-01), -40.00
        (03-03), +25.00 (03-05).  A statement that assumed 1075.00 for 03-03
        sits between the anchor and the opening day and is off by -100.00.
        The balance before 03-02 is still the anchor's walk, 1015.00, and
        still ``corroborated``: the checkpoint is the weaker figure by rank,
        and the comparison is an instrument, never a gate (**R-GF**).
        """
        account = seed_user["account"]
        _seed_import(
            db, account, stated="1000.00", effective_on=date(2026, 3, 5),
            evidence=_FILE_CHAIN, file_name="ytd.csv",
            lines=[(date(2026, 3, 1), "100.00"),
                   (date(2026, 3, 3), "-40.00"),
                   (date(2026, 3, 5), "25.00")],
        )
        _seed_import(
            db, account, stated="1075.00", effective_on=date(2026, 3, 3),
            evidence=_UNCORROBORATED, file_name="guessed.csv", lines=[],
            period=(date(2026, 3, 1), date(2026, 3, 3)),
        )

        known = opening_of_a_file_on(account.id, date(2026, 3, 2))

        assert known.amount == Decimal("1015.00")
        assert known.evidence is _CORROBORATED
