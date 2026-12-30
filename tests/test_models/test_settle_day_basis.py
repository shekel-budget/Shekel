"""A day a door is handed says how it is known: :class:`app.services.settle_day.SettleDay`.

Plan step **X-az**, finding **N-332**.  A day a bank statement showed, a day a typed balance had
the money by and a day the owner typed are three kinds of fact, and nothing once said which one a
stored day was.  How a day is known is stored nowhere now (step#7254): it follows from what gave
the day.  What a door is handed still says it, and these grade that value and the one rule on a
form's:

* **the value type's two refusals**, an instant and a ``None`` day;
* **the ECHO rule**: every full-edit form prefills the day, so an untouched Save re-submits the one
  the row already has.  Taken as ``entered`` it would rewrite a balance's bound as the owner's own
  typing.
"""

from datetime import date, datetime, timezone

import pytest

from app.enums import SettledDayBasisEnum
from app.services.settle_day import SettleDay, submitted_settle_day
from tests._test_helpers import an_asserted_day, an_entered_day, an_observed_day


class TestTheValueTypeRefusesWhatItDocuments:
    """:class:`SettleDay` enforces its own two invariants.

    A value type that states a rule and does not enforce it is prose, and the
    whole reason the pair travels as one value is that a door cannot then build
    a malformed one to hand over.
    """

    def test_an_instant_is_refused_at_construction(self):
        """The ``datetime`` refusal, one layer earlier than the seam's was.

        ``datetime`` subclasses ``date``, so the annotation catches nothing and
        PostgreSQL truncates the instant on the UTC session clock -- filing an
        8pm-Eastern settle under tomorrow (finding **N-179**).  Refusing at
        construction means a wrong-typed day cannot even be PACKAGED for a door,
        which is what makes "a refused call leaves the row untouched" free.
        """
        with pytest.raises(TypeError, match="must be a date"):
            SettleDay(
                day=datetime(2026, 3, 4, 4, 30, tzinfo=timezone.utc),
                basis=SettledDayBasisEnum.ENTERED,
            )

    def test_a_none_day_is_refused(self):
        """A row with no settle day carries no :class:`SettleDay` at all.

        Left unrefused, a day of nothing would travel through a whole call chain and
        read as a day somebody said, instead of naming the caller that meant to pass
        nothing.
        """
        with pytest.raises(ValueError, match="cannot wrap"):
            SettleDay(day=None, basis=SettledDayBasisEnum.ENTERED)

    def test_a_civil_day_is_accepted_on_every_basis(self):
        """The pass-through arm, so the refusals are not a blanket ban."""
        day = date(2026, 3, 4)
        for basis in SettledDayBasisEnum:
            assert SettleDay(day=day, basis=basis).day == day


class TestAReSubmittedDayDoesNotRestateItsBasis:
    """The ECHO rule -- the defect two independent adversarial reviews found.

    Every full-edit form and the purchase popover PREFILL the settle-day control
    and submit it on Save, so an untouched Save re-posts the day the row already
    carries.  Wrapping that as ``entered`` rewrote a reconcile-panel BOUND as the
    owner's own typing, and ``CandidateRow.expected_window`` then collapsed the
    purchase to a POINT at the assertion day, out of reach of its own bank line.
    Measured on production 2026-08-22: 59 of 66 linked purchases, one innocuous
    save each.

    It is :func:`app.services.status_seam.figure_for_status`' own rule one column
    over, and it is stated ONCE for all three form doors.
    """

    def test_an_echoed_day_keeps_the_basis_the_row_records(self):
        """The defect itself: the same day does not become ``entered``."""
        day = date(2026, 8, 18)

        answer = submitted_settle_day(day, an_asserted_day(day))

        assert answer == an_asserted_day(day)

    def test_an_echo_of_an_observed_day_keeps_observed_too(self):
        """The other stored basis, so the rule is not asserted-only."""
        day = date(2026, 8, 18)

        answer = submitted_settle_day(day, an_observed_day(day))

        assert answer == an_observed_day(day)

    def test_a_day_that_moved_is_the_owners_own(self):
        """The firing half: a real correction is ``entered`` and must be.

        Without this the rule is satisfied by one that keeps the old basis
        always, which would report a day the owner typed as one the bank showed
        -- the same laundering in the other direction.
        """
        stored, typed = date(2026, 8, 18), date(2026, 8, 15)

        answer = submitted_settle_day(typed, an_asserted_day(stored))

        assert answer == an_entered_day(typed)

    def test_a_row_recording_no_day_takes_the_owners_own(self):
        """A row settling for the first time has nothing to echo."""
        typed = date(2026, 8, 15)

        assert submitted_settle_day(typed, None) == an_entered_day(typed)
