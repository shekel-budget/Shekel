"""``app/utils/leftover.py``: an item's answer for money left over, paycheck by paycheck.

step#6530 (``docs/design/envelopes.md`` section 2).  The value alone, no rows: which
answer a paycheck reads, and what the two ways of making a new setting leave.  The
paychecks are Dec 3, Dec 17, Dec 31 and Jan 14, the design's own example.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.utils.leftover import (
    NO_SETTING,
    EnvelopePaychecks,
    EnvelopeTurn,
    LeftoverChange,
    LeftoverSetting,
    leftover_setting_of,
)

_DEC_3 = date(2026, 12, 3)
_DEC_17 = date(2026, 12, 17)
_DEC_31 = date(2026, 12, 31)
_JAN_14 = date(2027, 1, 14)


@pytest.fixture(name="ids")
def _ids(app):
    """Return the three answers' ids: back, over and unpaid."""
    with app.app_context():
        return tuple(ref_cache.leftover_answer_id(member) for member in (
            LeftoverAnswerEnum.BACK_TO_CHECKING,
            LeftoverAnswerEnum.CARRIES_OVER,
            LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        ))


class TestWhichAnswerAPaycheckReads:
    """The latest change dated on or before the paycheck's first day."""

    def test_a_change_from_dec_17_leaves_dec_3s_as_it_was(self, ids):
        """Dec 3's paycheck runs to Dec 16, and Dec 17's and later read the change."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=over, changes=(LeftoverChange(_DEC_17, back),))

        assert [setting.answer_on(day) for day in (_DEC_3, _DEC_17, _DEC_31)] == [
            over, back, back,
        ]

    def test_only_the_two_pooled_answers_make_an_envelope(self, ids):
        """Unpaid until paid is a bill, before a change and after one."""
        back, over, unpaid = ids
        assert LeftoverSetting(first=back).is_envelope_on(_DEC_3)
        assert LeftoverSetting(first=over).is_envelope_on(_DEC_3)
        assert not LeftoverSetting(first=unpaid).is_envelope_on(_DEC_3)
        turned = LeftoverSetting(first=over, changes=(LeftoverChange(_DEC_17, unpaid),))
        assert turned.is_envelope_on(_DEC_3)
        assert not turned.is_envelope_on(_DEC_17)

    def test_is_envelope_from_sees_a_later_change_and_no_earlier_one(self, ids):
        """An item that takes purchases again in January still does, asked in December."""
        _back, over, unpaid = ids
        again = LeftoverSetting(first=unpaid, changes=(LeftoverChange(_JAN_14, over),))
        assert not again.is_envelope_on(_DEC_17)
        assert again.is_envelope_from(_DEC_17)
        ended = LeftoverSetting(first=over, changes=(LeftoverChange(_DEC_17, unpaid),))
        assert ended.is_envelope_from(_DEC_3)
        assert not ended.is_envelope_from(_DEC_17)

    def test_what_has_no_setting_takes_no_purchases(self):
        """A transfer's definition, asked with no reference data loaded."""
        assert leftover_setting_of(object()) is NO_SETTING
        assert NO_SETTING.answer_on(_DEC_3) is None
        assert NO_SETTING.is_envelope_on(_DEC_3) is False


class TestInWhichPaychecksItIsAnEnvelope:
    """Yes or no for each paycheck: what a schedule asks, whatever the answer is called."""

    def test_two_answers_that_take_purchases_are_one_value(self, ids):
        """Gas goes back to checking and Dining out carries over: one kind of row."""
        back, over, _unpaid = ids
        assert LeftoverSetting(first=back).envelope_paychecks() == (
            LeftoverSetting(first=over).envelope_paychecks()
        ) == EnvelopePaychecks(first=True)

    def test_a_bill_is_what_an_item_with_no_setting_is(self, ids):
        """Never an envelope, either way."""
        _back, _over, unpaid = ids
        assert LeftoverSetting(first=unpaid).envelope_paychecks() == (
            NO_SETTING.envelope_paychecks()
        ) == EnvelopePaychecks()

    def test_only_a_change_of_kind_is_a_turn(self, ids):
        """Over, back from Dec 17, unpaid from Dec 31, over from Jan 14: two turns.

        Dec 17's takes purchases as the answer before it did, so it is none.
        """
        back, over, unpaid = ids
        setting = LeftoverSetting(first=over, changes=(
            LeftoverChange(_DEC_17, back),
            LeftoverChange(_DEC_31, unpaid),
            LeftoverChange(_JAN_14, over),
        ))

        paychecks = setting.envelope_paychecks()

        assert paychecks == EnvelopePaychecks(first=True, turns=(
            EnvelopeTurn(_DEC_31, False), EnvelopeTurn(_JAN_14, True),
        ))
        for payday, is_envelope in (
            (_DEC_3, True), (_DEC_17, True), (_DEC_31, False), (_JAN_14, True),
        ):
            assert paychecks.on(payday) is is_envelope
            assert setting.is_envelope_on(payday) is is_envelope


class TestStatingAnAnswerFromAPaycheck:
    """A new answer from one paycheck on, earlier ones left alone."""

    def test_it_adds_one_change_and_keeps_the_first_answer(self, ids):
        """Carries over from the start, back to checking from Dec 17."""
        back, over, _unpaid = ids
        assert LeftoverSetting(first=over).stating(back, _DEC_17) == LeftoverSetting(
            first=over, changes=(LeftoverChange(_DEC_17, back),),
        )

    def test_the_answer_already_in_force_adds_nothing(self, ids):
        """Saving the form with nothing changed leaves no line in the history."""
        _back, over, _unpaid = ids
        assert LeftoverSetting(first=over).stating(over, _DEC_17) == LeftoverSetting(
            first=over,
        )

    def test_a_later_change_stays(self, ids):
        """From Dec 17 back, and Jan 14's own change to unpaid is still his."""
        back, over, unpaid = ids
        setting = LeftoverSetting(first=over, changes=(LeftoverChange(_JAN_14, unpaid),))
        assert setting.stating(back, _DEC_17).changes == (
            LeftoverChange(_DEC_17, back), LeftoverChange(_JAN_14, unpaid),
        )

    def test_a_later_change_it_now_repeats_stays(self, ids):
        """Jan 14 said back.  Back from Dec 17 by mistake, put right: Jan 14 still does."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=over, changes=(LeftoverChange(_JAN_14, back),))

        by_mistake = setting.stating(back, _DEC_17)

        assert by_mistake.changes == (
            LeftoverChange(_DEC_17, back), LeftoverChange(_JAN_14, back),
        )
        assert by_mistake.stating(over, _DEC_17) == setting

    def test_the_answer_a_change_says_already_leaves_it(self, ids):
        """Saved from Jan 14 as it stands, whether or not Jan 14 repeats Dec 17."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=over, changes=(
            LeftoverChange(_DEC_17, back), LeftoverChange(_JAN_14, back),
        ))
        assert setting.stating(back, _JAN_14) == setting

    def test_todays_answer_from_a_later_change_takes_that_change_back(self, ids):
        """Decision d7: back today, over from Jan 14; back from Jan 14 undoes it."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=back, changes=(LeftoverChange(_JAN_14, over),))
        assert setting.stating(back, _JAN_14) == LeftoverSetting(first=back)


class TestCorrectingTheAnswerAPaycheckReads:
    """The entry keeps its day, so no change nobody made is left behind."""

    def test_the_first_answer_is_put_right_in_place(self, ids):
        """Nothing came before it, so there is nothing to date."""
        back, over, _unpaid = ids
        assert LeftoverSetting(first=over).correcting(back, _DEC_17) == LeftoverSetting(
            first=back,
        )

    def test_a_change_is_put_right_on_its_own_day(self, ids):
        """Corrected from Dec 31, the change from Dec 17 says it from Dec 17."""
        back, over, unpaid = ids
        setting = LeftoverSetting(first=over, changes=(LeftoverChange(_DEC_17, back),))
        assert setting.correcting(unpaid, _DEC_31) == LeftoverSetting(
            first=over, changes=(LeftoverChange(_DEC_17, unpaid),),
        )

    def test_a_change_put_right_to_the_answer_before_it_goes(self, ids):
        """Dec 17's back was the mistake: over from the start, and nothing after."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=over, changes=(LeftoverChange(_DEC_17, back),))
        assert setting.correcting(over, _DEC_31) == LeftoverSetting(first=over)

    def test_a_later_change_the_first_answer_now_repeats_stays(self, ids):
        """The same mistake on an item with nothing earlier, put right the same way."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=over, changes=(LeftoverChange(_JAN_14, back),))

        by_mistake = setting.correcting(back, _DEC_17)

        assert by_mistake == replace(setting, first=back)
        assert by_mistake.correcting(over, _DEC_17) == setting


class TestTheDaysOnceThePaydaysMove:
    """step#6852: each change is dated the day its paycheck is paid now, whatever it says."""

    def test_each_goes_to_its_paychecks_new_day(self, ids):
        """Dec 17 is paid Dec 16 and Dec 31 as before: the answers and the first stand."""
        back, over, unpaid = ids
        setting = LeftoverSetting(first=over, changes=(
            LeftoverChange(_DEC_17, back), LeftoverChange(_DEC_31, unpaid),
        ))
        now = {_DEC_17: date(2026, 12, 16), _DEC_31: _DEC_31}

        assert setting.redated(now.__getitem__) == LeftoverSetting(first=over, changes=(
            LeftoverChange(date(2026, 12, 16), back), LeftoverChange(_DEC_31, unpaid),
        ))

    def test_one_that_repeats_the_one_before_it_stays(self, ids):
        """What taking an earlier change back rests on, so moving the days never tidies it."""
        back, over, _unpaid = ids
        setting = LeftoverSetting(first=back, changes=(
            LeftoverChange(_DEC_17, back), LeftoverChange(_DEC_31, over),
        ))

        assert setting.redated(lambda day: day) == setting

    @pytest.mark.parametrize("first_lands_on", [
        # On the later one's own day, and past it.
        _DEC_31, date(2027, 1, 5),
    ])
    def test_one_that_would_land_on_or_after_the_next_goes(self, ids, first_lands_on):
        """Its paychecks are gone: from Dec 31 on, "carries over" is the last thing said."""
        back, over, unpaid = ids
        setting = LeftoverSetting(first=unpaid, changes=(
            LeftoverChange(_DEC_17, back), LeftoverChange(_DEC_31, over),
        ))
        now = {_DEC_17: first_lands_on, _DEC_31: _DEC_31}

        assert setting.redated(now.__getitem__) == LeftoverSetting(
            first=unpaid, changes=(LeftoverChange(_DEC_31, over),),
        )
