"""What a schedule reset and an amount-only edit leave a rule: its authored columns, its first
occurrence and its phase.
"""

from datetime import date

from app.services import pay_period_admin
from app.services.pay_calendar import calendar_for
from tests.oracles.recurrence_baseline import EVERY_PERIOD, EVERY_N_PERIODS
from app.services.recurrence import author_rule, reauthor_rule, recurrence_spec, resolve
from tests._test_helpers import rhythm_of, bare_expense_template

from ._helpers import authored_columns, resolved_for, spec_for, assert_reauthoring_changes_nothing


class TestScheduleRebuildRepoint:
    """What a full schedule RESET does to a recurrence rule: nothing.

    ``pay_period_admin`` used to capture every rule carrying a start period
    before the wipe and re-point it at the new schedule's first period
    afterwards, because the pay-period delete cascade SET-NULLed that FK --
    which made a rule the cascade nulled indistinguishable from one that
    legitimately had no explicit start.  Plan step R7b-4 deleted both halves:
    a rule's opening bound is a DATE, which no cascade can reach, and
    ``resolve`` measures it against whatever schedule the owner has now.

    So the class name outlives the function it named, and these cases pin what
    replaced it.
    """

    def test_a_reset_leaves_a_bounded_rule_untouched(
        self, seed_user, db, seed_periods,
    ):
        """The rule is not written at all, and its anchor still follows.

        Rebuilding from 2027-03-05 leaves every authored column byte-identical
        -- there is no FK to re-point -- while the anchor moves, because it is
        ``max(new opening payday, start_date)`` and the new opening dominates
        a bound from the deleted schedule.  Same first occurrence the re-point
        produced, from a rule nothing rewrote.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                EVERY_PERIOD,
                user_id=user_id,
                starts_on=seed_periods[0].start_date,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()
        assert resolved_for(rule).starts_on == date(2026, 1, 2)
        before = authored_columns(rule)

        new_periods = pay_period_admin.reset_pay_periods(
            user_id, date(2027, 3, 5), num_periods=10, rhythm=rhythm_of(14),
        )
        db.session.flush()

        assert new_periods[0].start_date == date(2027, 3, 5)
        assert authored_columns(rule) == before
        assert resolved_for(rule).starts_on == date(2027, 3, 5)

        # **The stored date is stale and the READ answer is not, which is what
        # plan step R7c-b narrowed this to.**  The door writes ``starts_on`` on
        # every RULE write and on no other event, so a schedule rebuilt with
        # nothing rewriting the rule leaves the column holding a payday the
        # owner no longer has.  What changed at R7c-b is the blast radius: a
        # CALENDAR cadence's date is authored and a rebuild must not move it at
        # all, while a PAY-PERIOD one is normalised onto the paycheck that
        # hosts it -- so the READ re-normalises against whatever schedule
        # exists now and answers the new opening payday.  The stored value is
        # repaired by the next write, and nothing reads it without resolving.
        #
        # The MIGRATION re-ran the backfill for exactly this reason: a database
        # that sat between R7c-a and R7c-b through a rebuild would otherwise
        # have carried the stale date into the leaf that makes it
        # authoritative.
        new_calendar = calendar_for(user_id)
        assert rule.starts_on == date(2026, 1, 2)
        assert resolve(
            recurrence_spec(rule), new_calendar,
        ).starts_on == date(2027, 3, 5)

        reauthor_rule(rule, recurrence_spec(rule), new_calendar)
        db.session.flush()
        assert rule.starts_on == date(2027, 3, 5), (
            "a rule REWRITTEN after the rebuild must pick the new schedule up"
        )
        assert_reauthoring_changes_nothing(rule)

    def test_a_reset_keeps_a_bound_that_falls_INSIDE_the_new_schedule(
        self, seed_user, db, seed_periods,
    ):
        """The half the re-point got wrong, and the reason it is gone.

        The re-point moved EVERY captured rule to the new first period,
        whatever date the user had chosen.  Rebuild a schedule to open on
        2026-01-02 while a rule states it starts 2026-03-27, and the re-point
        answered "starts 2026-01-02" -- silently discarding the user's stated
        start because the FK it had to restore could only name the first
        period.  A date has nothing to restore: it survives the rebuild
        untouched.

        2026-01-02 + 6 x 14 days is 2026-03-27, so the stated date IS index
        6's payday -- which is what makes it a legal first occurrence for a
        paycheck-space rule, and why the normalisation leaves it alone.
        """
        user_id = seed_user["user"].id
        stated_start = date(2026, 3, 27)
        rule = author_rule(
            spec_for(
                EVERY_PERIOD,
                user_id=user_id,
                starts_on=stated_start,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        pay_period_admin.reset_pay_periods(
            user_id, date(2026, 1, 2), num_periods=10, rhythm=rhythm_of(14),
        )
        db.session.flush()

        assert rule.starts_on == stated_start
        assert resolved_for(rule).starts_on == stated_start

    def test_a_reset_re_phases_an_every_n_rule_through_the_new_schedule(
        self, seed_user, db, seed_periods,
    ):
        """The phase follows the bound onto the rebuilt schedule.

        The pre-seam bulk update wrote ``offset_periods = 0`` as a
        hand-maintained copy of ``first_period.period_index % interval_n``.
        Nothing transcribes it now and nothing re-points either: the rule
        keeps its stated bound, the new schedule's opening dominates it, and
        the phase is the ordinal of the paycheck that maximum falls in --
        index 0, so 0 for every interval.  Same value the copy asserted, with
        no writer left to get it wrong.

        The COLUMN is stale until something re-authors the rule, and that is
        correct rather than overlooked: nothing reads it (plan step R7b-4), so
        the resolved answer below is what every consumer sees.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                EVERY_N_PERIODS,
                user_id=user_id,
                interval_n=3,
                starts_on=seed_periods[2].start_date,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()
        assert resolved_for(rule).offset_periods == 2  # index 2 % interval 3

        pay_period_admin.reset_pay_periods(
            user_id, date(2027, 3, 5), num_periods=10, rhythm=rhythm_of(14),
        )
        db.session.flush()

        resolved = resolved_for(rule)
        assert resolved.offset_periods == 0  # new index 0 % interval 3
        assert resolved.interval_n == 3

        # **The stale-phase COLUMN this used to assert about is DROPPED**
        # (plan step R7c-c).  It held the OLD schedule's phase until a
        # re-author brought it into line, and the case pinned both halves
        # because a reader could otherwise suspect the reset had left
        # something wrong.  There is no column to be stale: the phase is
        # derived from the first occurrence on every read, which is what the
        # assertion above already measures.  Re-authoring is still exercised,
        # because idempotence after a reset is a different claim from the
        # resolved answer being right.
        reauthor_rule(rule, recurrence_spec(rule), calendar_for(user_id))
        db.session.flush()
        assert resolved_for(rule).offset_periods == 0

    def test_a_rule_with_NO_start_period_follows_the_reset_without_a_write(
        self, seed_user, db, seed_periods,
    ):
        """Its anchor moves because it is COMPUTED, not because it is rewritten.

        This is the case that made plan step R2d worth doing, and it inverts
        an earlier test.  ``resolve`` measures the anchor from the GREATEST of
        the start period, the rule's ``start_date``, and the SCHEDULE'S
        OPENING PAYDAY -- so a reset moves it for a rule naming no start
        period at all.  While the anchor was a stored column that had to be
        re-WRITTEN, and a neutral review found that the re-point pass did not:
        three of the developer's 50 live rules kept a first occurrence from
        the schedule that had just been deleted, a value NOT NULL could never
        have caught because it was not null, only wrong.

        With the anchor computed there is nothing to strand.  The rule is not
        touched at all -- every authored column is byte-identical afterwards
        -- and it still resolves onto the new schedule.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                EVERY_PERIOD,
                user_id=user_id,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()
        assert rule.starts_on == seed_periods[0].start_date
        assert resolved_for(rule).starts_on == seed_periods[0].start_date
        before = authored_columns(rule)

        pay_period_admin.reset_pay_periods(
            user_id, date(2027, 3, 5), num_periods=10, rhythm=rhythm_of(14),
        )
        db.session.flush()

        # Every authored column survives the reset unchanged.  This does not
        # by itself prove the rule was never re-authored -- re-authoring it
        # would also be a value no-op -- and it does not need to: what matters
        # is that no stored value went stale, which is the failure the old
        # stored anchor had.
        assert authored_columns(rule) == before
        # And it still answers for the schedule that exists now.
        assert resolved_for(rule).starts_on == date(2027, 3, 5)


class TestPhasePreservedAcrossAnEdit:
    """Defect D1: an edit used to re-phase every future occurrence."""

    def test_re_authoring_keeps_the_phase_the_start_period_states(
        self, seed_user, db, seed_periods,
    ):
        """An edit that does not touch the schedule leaves the phase alone.

        The pre-seam update path wrote ``offset_periods`` from the payload,
        and no template renders an offset input -- so the value was always the
        schema default 0, and every future occurrence of an every-3-paychecks
        rule shifted by one pay period on an amount-only edit.

        **The defect became UNCONSTRUCTIBLE at plan step R7b-4**, and this
        case is what says so.  Plan step R2d made the phase derive from the
        rule's start period on every write, which fixed the behaviour while
        leaving a phase field on the spec that a caller could still state and
        the door still ignored.  R7b-4 deleted the field: an edit re-reads the
        rule's authored state, replaces the one fact it owns, and re-authors,
        so there is no longer any value a payload can carry that names a
        phase at all.  The edit below is the very one that used to re-phase
        the rule -- everything but the amount left alone -- and the phase is
        still the paycheck the bound falls in.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                EVERY_N_PERIODS,
                user_id=user_id,
                interval_n=3,
                starts_on=seed_periods[2].start_date,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()
        # index 2 % interval 3.  Read through the RESOLVER since plan step
        # R7c-c dropped the column: the phase is derived from the rule's
        # first occurrence on every read, which is the whole reason defect
        # D1's stale-column shape is now unconstructible rather than guarded.
        assert resolved_for(rule).offset_periods == 2

        # An amount-only edit: read the rule whole, change nothing the phase
        # depends on, write it whole.
        reauthor_rule(
            rule, recurrence_spec(rule), calendar_for(user_id),
        )
        db.session.flush()

        assert resolved_for(rule).offset_periods == 2
