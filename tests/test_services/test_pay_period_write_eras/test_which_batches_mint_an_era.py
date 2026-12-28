"""Which batches of paydays mint an era, which continue one, and what a mint retires."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import BusinessDayShiftEnum
from app.exceptions import ValidationError
from app.services import pay_period_admin, pay_period_write, pay_schedule_service
from app.services.pay_rhythm import FixedDays
from app.utils.business_days import shortest_collision_free_cadence
from tests._test_helpers import record_paydays_across_a_hole, rhythm_of

from ._helpers import _eras, _paydays, _all_period_ids


class TestABatchMintsAnEraWhenItStatesOne:
    """The three arms of the rule, each through the writer."""

    def test_a_first_batch_mints_an_era_at_its_first_payday(
        self, app, db, bare_user,
    ):
        """A first schedule is one era, phased on the batch's own first payday."""
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=3, rhythm=rhythm_of(14),
            )
            db.session.commit()

            assert _eras(db.session, user_id) == [(date(2026, 1, 2), 14)]
            assert pay_schedule_service.get_schedule(user_id) is not None

    def test_a_cadence_corrected_going_forward_KEEPS_the_past_era(
        self, app, db, bare_user,
    ):
        """Ledger row **N-492**'s write half: the old rhythm is not overwritten.

        Two fortnightly paydays, then a weekly batch from the plan's next
        payday (01-30, the one day a stated rhythm change may open on
        without moving a paycheck): one stored cadence of 7 before this step
        described the first two paydays as 7-day ones.  Now the 14-day era
        survives beside the 7-day one, and each payday's era is the one
        covering its day.  Through the writer, so the era rule graded is
        ``record_paydays``' own.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 30),
                num_periods=1, rhythm=rhythm_of(7),
            )
            db.session.commit()

            assert _eras(db.session, user_id) == [
                (date(2026, 1, 2), 14), (date(2026, 1, 30), 7),
            ]
            assert pay_schedule_service.resolve_cadence(user_id) == FixedDays(7)

    def test_a_phase_corrected_going_forward_mints_an_era_at_the_new_day(
        self, app, db, bare_user,
    ):
        """Same cadence, first payday OFF the covering grid: a new era.

        ``regenerate``'s shape -- the tail from 2026-01-30 is retired and
        rebuilt from 2026-02-03 at the same 14 days.  2026-02-03 is 32 days
        past the era's day, not a multiple of 14, so the batch mints from it;
        the retired 01-30 paycheck's era (the first) stays for the paydays it
        still describes.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=3, rhythm=rhythm_of(14),
            )
            db.session.commit()
            doomed = {
                period_id
                for period_id, payday in pay_period_write._owner_paydays(  # pylint: disable=protected-access
                    user_id,
                )
                if payday >= date(2026, 1, 30)
            }

            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 2, 3),
                num_periods=2, rhythm=rhythm_of(14),
                retiring_ids=doomed,
            )
            db.session.commit()

            assert _paydays(db.session, user_id) == [
                date(2026, 1, 2), date(2026, 1, 16),
                date(2026, 2, 3), date(2026, 2, 17),
            ]
            assert _eras(db.session, user_id) == [
                (date(2026, 1, 2), 14), (date(2026, 2, 3), 14),
            ]


    def test_a_row_the_session_already_holds_answers_the_NEW_era(
        self, app, db, bare_user,
    ):
        """``PaySchedule.eras`` is view-only, so ``_apply`` expires the session after a mint.

        A request that loaded the schedule row before a mint -- the generate
        route reads it to dispatch, then records -- would otherwise keep the
        eras the row had BEFORE: a view-only relationship gets no event from
        the insert, and a joined load does not replace a collection the
        identity map already holds.  **What makes this pass is the
        ``expire_all`` in ``pay_period_write._apply``**, measured by deleting
        its mint clause: the second read then answers ``[14]``.  Graded
        through the row the session ALREADY holds, which is the instance
        ``get_schedule`` returns again.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            held = pay_schedule_service.get_schedule(user_id)
            assert [e.cadence_days for e in held.eras] == [14]

            # Through the WRITER: this case grades ``_apply``'s expire, and a
            # helper with an expire of its own would grade nothing.
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 30),
                num_periods=1, rhythm=rhythm_of(7),
            )

            again = pay_schedule_service.get_schedule(user_id)
            assert again is held, "the identity map hands back the same row"
            assert [e.cadence_days for e in again.eras] == [14, 7]
            assert pay_schedule_service.resolve_cadence(user_id) == FixedDays(7)


class TestAContinuingBatchMintsNothing:
    """The negative arm: extend and the top-up write no era."""

    def test_an_extend_leaves_the_one_era_standing(self, app, db, bare_user):
        """The extend's first payday is on the era's grid at its rhythm."""
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            db.session.commit()

            pay_period_admin.extend_pay_periods(user_id, 3)
            db.session.commit()

            assert _eras(db.session, user_id) == [(date(2026, 1, 2), 14)]
            assert _paydays(db.session, user_id)[-1] == date(2026, 2, 27)

    def test_a_batch_naming_only_existing_paydays_writes_no_era(
        self, app, db, bare_user,
    ):
        """Finding **P12**'s shape: a batch that creates nothing states nothing.

        Even at a NEW cadence -- the rhythm rides with the paydays it spaces,
        and there are none.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=1, rhythm=rhythm_of(14),
            )
            created = pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=1, rhythm=rhythm_of(30),
            )
            db.session.commit()

            assert created == []
            assert _eras(db.session, user_id) == [(date(2026, 1, 2), 14)]

    def test_a_continuing_batch_is_NOT_re_judged_against_the_collision_floor(
        self, app, db, bare_user,
    ):
        """Ledger row **N-494**, closed: an illegal STORED pair no longer refuses an extend.

        The pair is made illegal underneath the owner by SQL -- a cadence of
        3 under ``prior`` sits below the floor of 4 -- which is what a later
        holiday-set change would do to a pair the write door once accepted
        (ledger row **N-493**).  Before this step the extend handed that pair
        back through the schedule upsert and was refused, on a read path with
        no handler; now the extend continues the era and records the grid's
        next payday.  Hand-computed on the 3-day grid from 08-04 (plan step
        ``C17-b-2``): the last record 09-01 stands for the grid's 08-31, paid
        a day late, so the next planned payday is 09-03, an open Thursday,
        and that is the day recorded.  *It was 09-04 -- the nominal 09-06
        displaced onto the Friday before the Labor Day weekend -- while the
        horizon stepped one cadence from the recorded 09-01.*

        **The control is the STATING batch below**: the same pair, stated by
        a batch that would mint, is still refused with the floor's message --
        so this case cannot pass by the refusal having been deleted.
        """
        user_id = bare_user["user"].id
        floor = shortest_collision_free_cadence()
        assert floor > 3, "the case needs 3 to be BELOW the floor"
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 8, 4),
                num_periods=3, rhythm=rhythm_of(14),
            )
            db.session.commit()
            db.session.execute(text(
                "UPDATE budget.pay_eras SET cadence_days = 3, shift_id = :prior "
                " WHERE user_id = :uid"
            ), {
                "prior": ref_cache.business_day_shift_id(
                    BusinessDayShiftEnum.PRIOR,
                ),
                "uid": user_id,
            })
            db.session.commit()

            appended = pay_period_admin.extend_pay_periods(user_id, 1)
            db.session.commit()

            assert [p.start_date for p in appended] == [date(2026, 9, 3)]
            assert _eras(db.session, user_id) == [(date(2026, 8, 4), 3)]

            # 2026-09-08 is off the 3-day grid through 08-04 (35 days), an
            # open Tuesday no recorded payday holds, and inside the window
            # the plan allows after 09-03 (its next payday is the nominal
            # 09-06 paid Friday 09-04, the one after 09-09), so the batch
            # would record a day and mint -- which is where the pairing is
            # judged.  Through the WRITER, so a stating batch is still
            # refused on the writer's path (its own call fires first;
            # ``mint_era`` asks the same predicate behind it, so this control
            # cannot tell the two apart -- measured by mutation at C17-c-2a).
            with pytest.raises(ValidationError, match=f"at least {floor}"):
                pay_period_write.record_paydays(
                    user_id=user_id, first_payday=date(2026, 9, 8),
                    num_periods=1,
                    rhythm=rhythm_of(3, BusinessDayShiftEnum.PRIOR),
                )
            db.session.rollback()


class TestAMintRetiresWhatItSupersedes:
    """Minting from day X retires every era from X on; a wipe retires them all."""

    def test_a_rebuild_from_an_earlier_day_retires_the_later_era(
        self, app, db, bare_user,
    ):
        """Eras from 01-02 (14) and 02-20 (7); a rebuild from 02-12 at 30 supersedes 02-20.

        02-12 rather than the plan's own 02-13: the ceiling (plan step
        ``C17-c-2a``) reads the eras the batch leaves standing, and the kept
        fortnightly rhythm's window after 01-16 is ``[01-30, 02-13)``.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            record_paydays_across_a_hole(
                user_id=user_id, first_payday=date(2026, 2, 20),
                num_periods=2, rhythm=rhythm_of(7),
            )
            db.session.commit()
            doomed = {
                period_id
                for period_id, payday in pay_period_write._owner_paydays(  # pylint: disable=protected-access
                    user_id,
                )
                if payday >= date(2026, 2, 20)
            }

            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 2, 12),
                num_periods=1, rhythm=rhythm_of(30),
                retiring_ids=doomed,
            )
            db.session.commit()

            assert _eras(db.session, user_id) == [
                (date(2026, 1, 2), 14), (date(2026, 2, 12), 30),
            ]

    def test_a_rebuild_CONTINUING_the_earlier_era_retires_the_later_one(
        self, app, db, bare_user,
    ):
        """An adversarial review of C17-a built this regenerate, and it was wrong.

        Eras from 01-02 (14) and 02-20 (7).  A regenerate from 01-30 at 14
        days, retiring the 7-day tail, CONTINUES the first era -- same rhythm,
        on its grid -- so nothing is minted; the rule that retired only on a
        mint left the 7-day era standing as the LATEST, and every reader then
        derived a fortnightly owner weekly.  The retirement is keyed on the
        record instead: every era past the last surviving payday goes,
        whether or not the batch mints.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            record_paydays_across_a_hole(
                user_id=user_id, first_payday=date(2026, 2, 20),
                num_periods=2, rhythm=rhythm_of(7),
            )
            db.session.commit()
            doomed = {
                period_id
                for period_id, payday in pay_period_write._owner_paydays(  # pylint: disable=protected-access
                    user_id,
                )
                if payday >= date(2026, 2, 20)
            }

            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 30),
                num_periods=3, rhythm=rhythm_of(14),
                retiring_ids=doomed,
            )
            db.session.commit()

            assert _paydays(db.session, user_id) == [
                date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30),
                date(2026, 2, 13), date(2026, 2, 27),
            ]
            assert _eras(db.session, user_id) == [(date(2026, 1, 2), 14)]
            assert pay_schedule_service.resolve_cadence(user_id) == FixedDays(14)

    def test_a_whole_schedule_replacement_leaves_ONE_era(
        self, app, db, bare_user,
    ):
        """``reset``'s shape: every payday goes, so every era goes, and one is minted.

        Even where the new batch's rhythm and grid match an era already
        held -- the same 14 days from a day on the old grid -- because
        nobody was paid on the retired eras any more, and an era is *how I
        have been paid since*.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            record_paydays_across_a_hole(
                user_id=user_id, first_payday=date(2026, 2, 20),
                num_periods=1, rhythm=rhythm_of(7),
            )
            db.session.commit()

            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2025, 12, 5),
                num_periods=3, rhythm=rhythm_of(14),
                retiring_ids=_all_period_ids(user_id),
            )
            db.session.commit()

            assert _eras(db.session, user_id) == [(date(2025, 12, 5), 14)]
            assert _paydays(db.session, user_id) == [
                date(2025, 12, 5), date(2025, 12, 19), date(2026, 1, 2),
            ]

    def test_a_truncate_retires_NO_era(self, app, db, bare_user):
        """Retiring a tail shortens the record and leaves the declared rhythm.

        The 7-day era's paydays all go; the era stays, so the next extend
        continues the rhythm the owner stated rather than reverting to the
        one before it.
        """
        user_id = bare_user["user"].id
        with app.app_context():
            pay_period_write.record_paydays(
                user_id=user_id, first_payday=date(2026, 1, 2),
                num_periods=2, rhythm=rhythm_of(14),
            )
            record_paydays_across_a_hole(
                user_id=user_id, first_payday=date(2026, 2, 20),
                num_periods=2, rhythm=rhythm_of(7),
            )
            db.session.commit()
            doomed = {
                period_id
                for period_id, payday in pay_period_write._owner_paydays(  # pylint: disable=protected-access
                    user_id,
                )
                if payday >= date(2026, 2, 20)
            }

            assert pay_period_write.retire_paydays(user_id, doomed) == 2
            db.session.commit()

            assert _eras(db.session, user_id) == [
                (date(2026, 1, 2), 14), (date(2026, 2, 20), 7),
            ]
            assert pay_schedule_service.resolve_cadence(user_id) == FixedDays(7)
