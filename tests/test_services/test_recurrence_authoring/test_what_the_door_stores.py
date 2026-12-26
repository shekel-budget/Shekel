"""What the write door stores and the read door reads back: the ceiling, the weekday reading, the
window, the clamp, the interval, the normalised start.
"""

from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.models.recurrence_stretch import RecurrenceStretch
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    EmptyAuthoredWindowError,
    EndsOnDate,
    WeekdayReading,
    author_rule,
    scheduling_day_of_month,
    read_prices_from,
    reauthor_rule,
    recurrence_spec,
    recurrence_spec_with_cadence,
    resolve,
    rule_occurrences,
    where_its_repeat_began,
)
from tests._test_helpers import bare_expense_template
from tests.oracles.recurrence_baseline import (
    EVERY_PERIOD,
    EVERY_N_PERIODS,
    MONTHLY,
    MONTHLY_FIRST,
    QUARTERLY,
    SEMI_ANNUAL,
    ANNUAL,
)

from ._helpers import derived_columns, resolved_for, spec_for, assert_reauthoring_changes_nothing


@pytest.mark.usefixtures("seed_periods")
class TestThePerMonthCeilingRoundTrips:
    """The cadence's third value survives the write door and the read door.

    Plan step salary:R15-a: ``_author`` writes ``max_per_month`` off the
    resolved value, ``recurrence_spec`` reads it back, and the read door that
    takes a STATED cadence drops it where that cadence cannot hold it -- the
    nominal day's own rule, one column over.
    """

    def test_a_ceilinged_rule_stores_and_reads_its_ceiling(self, seed_user, db):
        """Every paycheck at most 2 a month round-trips through the row."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)

        rule = author_rule(
            spec_for(EVERY_PERIOD, user_id=user_id, max_per_month=2),
            calendar,
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        assert rule.newest.max_per_month == 2
        assert recurrence_spec(rule).max_per_month == 2
        assert resolve(recurrence_spec(rule), calendar).newest.max_per_month == 2
        assert_reauthoring_changes_nothing(rule)

    def test_the_stated_cadence_reader_drops_a_ceiling_a_month_unit_cannot_hold(
        self, seed_user, db,
    ):
        """Re-cadencing a ceilinged paycheck rule to monthly reads no ceiling.

        The edit form's repair path: it states the NEW cadence over the stored
        row, and a stored ceiling carried across would build the pair
        ``RecurrenceSpec`` refuses, turning an ordinary edit into a 500.
        """
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        rule = author_rule(
            spec_for(EVERY_PERIOD, user_id=user_id, max_per_month=2),
            calendar,
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        restated = recurrence_spec_with_cadence(
            rule,
            interval_n=1,
            unit=RecurrenceUnitEnum.MONTH,
            placement=PeriodPlacementEnum.CONTAINING_DATE,
            max_per_month=rule.newest.max_per_month,
        )

        assert restated.max_per_month is None
        # And a paycheck cadence keeps what was stated for it.
        assert recurrence_spec_with_cadence(
            rule,
            interval_n=3,
            unit=RecurrenceUnitEnum.PERIOD,
            placement=PeriodPlacementEnum.CONTAINING_DATE,
            max_per_month=1,
        ).max_per_month == 1

    def test_the_database_refuses_a_zero_ceiling(self, seed_user, db):
        """``ck_recurrence_stretches_positive_max_per_month`` is the floor at the table."""
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(EVERY_PERIOD, user_id=user_id, max_per_month=2),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        rule.newest.max_per_month = 0
        with pytest.raises(IntegrityError, match="positive_max_per_month"):
            db.session.flush()
        db.session.rollback()


@pytest.mark.usefixtures("seed_periods")
class TestTheStartingPlaceRoundTrips:
    """Where the line's current dates start survives the write door and the read door.

    Step#5216 (ruling#5685): the door writes ``from_place`` off the
    resolved value, which carries the spec's across verbatim, and
    ``recurrence_spec`` reads it back, so re-authoring a rule keeps it.  Every
    rule stored 1 until a re-dating moves it; a later place is what a
    re-dating will state, so the round trip is graded at one.
    """

    def test_a_new_rule_starts_at_its_lines_first_place(self, seed_user, db):
        """A spec that states none writes the line's first place."""
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(MONTHLY, user_id=user_id),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.commit()
        db.session.expire(rule)

        assert rule.newest.from_place == FIRST_PLACE_IN_LINE

    def test_a_later_starting_place_stores_and_reads_back(self, seed_user, db):
        """Dates starting at the line's 6th place: the row, the spec and the value say 6."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        rule = author_rule(
            spec_for(MONTHLY, user_id=user_id, starts_at_place=6),
            calendar,
            bare_expense_template(db.session, seed_user),
        )
        db.session.commit()
        db.session.expire(rule)

        assert rule.newest.from_place == 6
        assert recurrence_spec(rule).starts_at_place == 6
        assert resolve(recurrence_spec(rule), calendar).newest.from_place == 6
        assert_reauthoring_changes_nothing(rule)

    def test_a_restated_cadence_carries_the_stored_starting_place(
        self, seed_user, db,
    ):
        """Re-cadencing a rule read back from the row keeps where its dates start.

        The edit form's path (``RecurrenceSubmission.applied_to``) states a new
        cadence over the stored row through ``recurrence_spec_with_cadence``,
        which carries the starting place whatever cadence is stated.
        """
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        rule = author_rule(
            spec_for(MONTHLY, user_id=user_id, starts_at_place=6),
            calendar,
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        restated = recurrence_spec_with_cadence(
            rule,
            interval_n=3,
            unit=RecurrenceUnitEnum.MONTH,
            placement=PeriodPlacementEnum.CONTAINING_DATE,
            max_per_month=None,
        )
        reauthor_rule(rule, restated, calendar)
        db.session.commit()
        db.session.expire(rule)

        assert rule.newest.interval_n == 3
        assert rule.newest.from_place == 6

    def test_the_database_refuses_a_starting_place_before_the_first(
        self, seed_user, db,
    ):
        """``ck_recurrence_stretches_positive_from_place`` is the floor at the table."""
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(MONTHLY, user_id=user_id),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        rule.newest.from_place = 0
        with pytest.raises(IntegrityError, match="positive_from_place"):
            db.session.flush()
        db.session.rollback()


@pytest.mark.usefixtures("seed_periods")
class TestWhereTheRepeatBegan:
    """Where the way a rule repeats now began, read off its sets of terms.

    Step#5216's task#6405: an unpaid bill from how a definition repeated before is known by
    a place before this one, so an answer too early would hand those bills to the
    next date typed.  Worked out and stored nowhere since step#5218
    (:func:`~app.services.recurrence.where_its_repeat_began`).
    """

    @pytest.fixture(name="calendar")
    def _calendar(self, seed_user):
        """The owner's pay calendar."""
        return calendar_for(seed_user["user"].id)

    @pytest.fixture(name="monthly")
    def _monthly(self, seed_user, db, calendar):
        """A monthly rule whose dates and repeat both start at its line's first place."""
        rule = author_rule(
            spec_for(MONTHLY, user_id=seed_user["user"].id), calendar,
            bare_expense_template(db.session, seed_user),
        )
        assert _began(db, rule) == (1, 1)
        return rule

    def test_a_re_dating_leaves_it(self, db, monthly, calendar):
        """Dates from the 6th place on: the repeat still began at the first."""
        reauthor_rule(
            monthly, replace(recurrence_spec(monthly), starts_at_place=6), calendar,
        )

        assert _began(db, monthly) == (6, 1)

    @pytest.mark.parametrize("stated", [
        {"interval_n": 2},
        {"unit": RecurrenceUnitEnum.YEAR},
        {"unit": RecurrenceUnitEnum.WEEK},
        {"unit": RecurrenceUnitEnum.PERIOD, "max_per_month": 2},
    ])
    def test_a_change_of_how_often_moves_it_to_the_new_start(
        self, db, monthly, calendar, stated,
    ):
        """To the 6th place, where the new dates start; a re-dating to the 9th leaves it."""
        reauthor_rule(
            monthly, replace(recurrence_spec(monthly), starts_at_place=6, **stated),
            calendar,
        )
        assert _began(db, monthly) == (6, 6)

        reauthor_rule(
            monthly, replace(recurrence_spec(monthly), starts_at_place=9), calendar,
        )
        assert _began(db, monthly) == (9, 6)

    def test_a_ceiling_alone_is_a_change(self, db, monthly, calendar):
        """Every paycheck, then every paycheck at most 2 a month: another schedule."""
        each = replace(
            recurrence_spec(monthly), unit=RecurrenceUnitEnum.PERIOD, starts_at_place=3,
        )
        reauthor_rule(monthly, each, calendar)
        reauthor_rule(
            monthly, replace(each, max_per_month=2, starts_at_place=5), calendar,
        )

        assert _began(db, monthly) == (5, 5)

    def test_twelve_months_for_a_year_is_none(self, db, monthly, calendar):
        """The two are one cadence in two spellings, so nothing began."""
        yearly = replace(
            recurrence_spec(monthly), unit=RecurrenceUnitEnum.YEAR, starts_at_place=4,
        )
        reauthor_rule(monthly, yearly, calendar)
        reauthor_rule(monthly, replace(
            yearly, unit=RecurrenceUnitEnum.MONTH, interval_n=12, starts_at_place=7,
        ), calendar)

        assert _began(db, monthly) == (7, 4)

    def test_a_start_put_before_it_takes_it_along(self, db, monthly, calendar):
        """Dates from the 7th place, under a repeat that began at the 9th: it is the 7th.

        "Stop on Mar 22" does it, whose last bill is an older one.  Every place from the
        start on is dated by the current repeat.
        """
        weekly = replace(
            recurrence_spec(monthly), unit=RecurrenceUnitEnum.WEEK, starts_at_place=9,
        )
        reauthor_rule(monthly, weekly, calendar)
        reauthor_rule(monthly, replace(weekly, starts_at_place=7), calendar)

        assert _began(db, monthly) == (7, 7)

    @pytest.mark.parametrize(("its_own_prices", "began"), [(True, 5), (False, 1)])
    def test_a_change_made_and_unmade(self, db, monthly, calendar, its_own_prices, began):
        """Monthly, every paycheck from the 5th place, then monthly again from the same place.

        ``begin_the_line`` opens a price series beside each change, the 2nd and the 3rd here,
        so the first four bills are another repeat's, at another price.  An item whose amount
        is worked out opens none, and its two monthly sets are one repeat from the 1st place
        (step#5218's Decision).
        """
        for series, stated in (
            (2, {"unit": RecurrenceUnitEnum.PERIOD}),
            (3, {"unit": RecurrenceUnitEnum.MONTH, "starts_on": date(2026, 6, 1)}),
        ):
            reauthor_rule(
                monthly, replace(recurrence_spec(monthly), starts_at_place=5, **stated),
                calendar,
            )
            if its_own_prices:
                read_prices_from(monthly, series)

        assert _began(db, monthly) == (5, began)


    @pytest.mark.parametrize(("series", "began"), [(1, 1), (2, 5)])
    def test_the_days_a_card_gave_before_its_payment_left_it(
        self, db, monthly, calendar, series, began,
    ):
        """Monthly to the 4th place, and on a card's due dates from the 5th.

        A payment sent to another card keeps the days it had, said as a day of each month
        (step#5218, its task#7044): at the same prices it is one repeat.  A change its owner
        makes from monthly to the due dates opens the 2nd series, and is another.
        """
        reauthor_rule(monthly, replace(
            recurrence_spec(monthly), unit=RecurrenceUnitEnum.DUE_DATE, starts_at_place=5,
        ), calendar)
        read_prices_from(monthly, series)

        assert _began(db, monthly) == (5, began)


def _began(db, rule):
    """``(where its dates start, where its repeat began)`` as the rows hold them."""
    db.session.commit()
    db.session.expire(rule)
    return rule.newest.from_place, where_its_repeat_began(rule)


@pytest.mark.usefixtures("seed_periods")
class TestTheEarlierTermsAreKept:
    """A write leaves the terms before the place it starts at, and replaces the rest.

    Step#5218 (**ruling#5374**): a bill planned under the older terms can be worked out
    again with no row of its own to say when it was due.
    """

    @pytest.fixture(name="rent")
    def _rent(self, seed_user, db):
        """Rent on the 25th from Jan 25, its 3rd re-dated to Mar 10 and its 6th to Jun 12."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        rule = author_rule(
            spec_for(MONTHLY, user_id=user_id, starts_on=date(2026, 1, 25)), calendar,
            bare_expense_template(db.session, seed_user),
        )
        for day, place in ((date(2026, 3, 10), 3), (date(2026, 6, 12), 6)):
            reauthor_rule(rule, replace(
                recurrence_spec(rule), starts_on=day, starts_at_place=place,
            ), calendar)
        assert _terms(db, rule) == [
            (1, date(2026, 1, 25)), (3, date(2026, 3, 10)), (6, date(2026, 6, 12)),
        ]
        return rule

    def test_a_later_start_drops_only_what_it_reaches(self, db, rent, seed_user):
        """Dates from the 5th on the 20th: the 1st and the 3rd's stay, the 6th's goes."""
        reauthor_rule(rent, replace(
            recurrence_spec(rent), starts_on=date(2026, 5, 20), starts_at_place=5,
        ), calendar_for(seed_user["user"].id))

        assert _terms(db, rent) == [
            (1, date(2026, 1, 25)), (3, date(2026, 3, 10)), (5, date(2026, 5, 20)),
        ]

    def test_the_same_start_writes_over_its_own_terms_alone(self, db, rent, seed_user):
        """The 3rd's re-dated again, to Mar 4: its row is changed and the 1st's is not."""
        first, third, _sixth = sorted(rent.stretches, key=lambda s: s.from_place)
        kept = (first.id, third.id)
        reauthor_rule(rent, replace(
            recurrence_spec(rent), starts_on=date(2026, 3, 4), starts_at_place=3,
        ), calendar_for(seed_user["user"].id))

        assert _terms(db, rent) == [(1, date(2026, 1, 25)), (3, date(2026, 3, 4))]
        assert tuple(sorted(s.id for s in rent.stretches)) == tuple(sorted(kept))

    def test_a_start_at_the_first_place_replaces_every_set(self, db, rent, seed_user):
        """The whole line on the 8th from Jan 8: one set of terms."""
        reauthor_rule(rent, replace(
            recurrence_spec(rent), starts_on=date(2026, 1, 8), starts_at_place=1,
        ), calendar_for(seed_user["user"].id))

        assert _terms(db, rent) == [(1, date(2026, 1, 8))]

    def test_new_terms_read_the_prices_the_line_reads_now(self, db, rent, seed_user):
        """In the 2nd series, a day moved from the 7th on is still at the 2nd's prices."""
        read_prices_from(rent, 2)
        reauthor_rule(rent, replace(
            recurrence_spec(rent), starts_on=date(2026, 7, 9), starts_at_place=7,
        ), calendar_for(seed_user["user"].id))

        assert _terms(db, rent)[-1] == (7, date(2026, 7, 9))
        assert [
            stretch.series_number
            for stretch in sorted(rent.stretches, key=lambda s: s.from_place)
        ] == [1, 1, 2, 2]

    def test_the_database_refuses_two_sets_at_one_place(self, db, rent):
        """``uq_recurrence_stretches_rule_id_from_place``: a place has one set of terms."""
        rent.newest.from_place = 3
        with pytest.raises(IntegrityError, match="uq_recurrence_stretches_rule_id_from_place"):
            db.session.flush()
        db.session.rollback()

    def test_the_terms_go_with_their_line(self, db, rent):
        """The definition's delete takes the line, and the line every set of its terms."""
        db.session.commit()
        rule_id, template = rent.id, rent.transaction_template
        db.session.delete(template)
        db.session.commit()

        assert db.session.query(RecurrenceStretch).filter_by(rule_id=rule_id).count() == 0


def _terms(db, rule):
    """``[(the first place, the first date)]`` of each set of *rule*'s terms, as stored."""
    db.session.commit()
    db.session.expire(rule)
    return sorted((stretch.from_place, stretch.starts_on) for stretch in rule.stretches)


@pytest.mark.usefixtures("seed_periods")
class TestTheWeekdayReadingRoundTrips:
    """How the first date is read survives the write door and the read door.

    Plan step recurrence:R8-c: ``_author`` writes the resolved reading's value
    into ``weekday_reading``, the read door reads the member back, and the
    reader that takes a STATED cadence drops it where that cadence has no
    month coordinate -- the nominal day's rule and the ceiling's.
    """

    @pytest.mark.parametrize(
        ("starts_on", "reading", "stored"),
        [
            # Tue 2026-11-17: the 17th by day, the third Tuesday by weekday.
            (date(2026, 11, 17), None, None),
            (date(2026, 11, 17), WeekdayReading.FROM_START, "from_start"),
            # Fri 2027-01-29: the last Friday of January 2027.
            (date(2027, 1, 29), WeekdayReading.FROM_END, "from_end"),
        ],
        ids=["day", "from-start", "from-end"],
    )
    def test_every_reading_stores_and_reads_back(
        self, seed_user, db, starts_on, reading, stored,
    ):
        """The row holds the member's value; the spec and the value read it back."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        rule = author_rule(
            spec_for(
                MONTHLY, user_id=user_id, starts_on=starts_on,
                weekday_reading=reading,
            ),
            calendar,
            bare_expense_template(db.session, seed_user),
        )
        db.session.commit()
        db.session.expire(rule)

        assert rule.newest.weekday_reading == stored
        assert recurrence_spec(rule).weekday_reading is reading
        assert resolve(recurrence_spec(rule), calendar).newest.weekday_reading is reading
        assert_reauthoring_changes_nothing(rule)

    def test_the_stated_cadence_reader_drops_a_reading_a_paycheck_unit_cannot_hold(
        self, seed_user, db,
    ):
        """Re-cadencing a third-Tuesday rule onto paychecks reads no reading.

        The edit form's repair path: a reading carried onto a cadence with no
        month coordinate would build the spec ``RecurrenceSpec`` refuses.  A
        yearly cadence has one, and keeps it.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                MONTHLY, user_id=user_id, starts_on=date(2026, 11, 17),
                weekday_reading=WeekdayReading.FROM_START,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        def restated(unit):
            return recurrence_spec_with_cadence(
                rule, interval_n=1, unit=unit,
                placement=PeriodPlacementEnum.CONTAINING_DATE,
                max_per_month=None,
            ).weekday_reading

        assert restated(RecurrenceUnitEnum.PERIOD) is None
        assert restated(RecurrenceUnitEnum.WEEK) is None
        assert restated(RecurrenceUnitEnum.YEAR) is WeekdayReading.FROM_START

    def test_a_stored_weekday_rule_schedules_on_no_one_day(self, seed_user, db):
        """The third Tuesday is the 15th-21st, so the row names no day; the 17th does."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)

        def stored(reading):
            return author_rule(
                spec_for(
                    MONTHLY, user_id=user_id, starts_on=date(2026, 11, 17),
                    weekday_reading=reading,
                ),
                calendar,
                bare_expense_template(db.session, seed_user),
            )

        assert scheduling_day_of_month(stored(None)) == 17
        assert scheduling_day_of_month(stored(WeekdayReading.FROM_START)) is None


@pytest.mark.usefixtures("seed_periods")
class TestTheWriteDoorRefusesAnInvertedStoredPair:
    """``EmptyAuthoredWindowError`` (plan step R7d-g): one comparison at the one writer.

    ``_author`` stores the NORMALISED first occurrence beside the RAW closing
    bound, so a pair every door admits -- the stop at or after the AUTHORED
    start -- can invert once a paycheck-space start is lifted onto its payday.
    ``ck_recurrence_rules_valid_window`` would refuse it at the flush as an
    ``IntegrityError``; the door refuses it first, off the two dates it would
    have stored, and leaves the row untouched.  Measured before the fix (an
    adversarial review of R7d-g-1): an every-paycheck rule authored
    ``2025-06-01`` to ``2025-12-01`` on a schedule opening ``2026-01-02``
    passed both doors and stored ``[2026-01-02, 2025-12-01]``.
    """

    def test_a_paycheck_rule_authored_before_the_schedule_opens_is_refused_with_the_stored_dates(
        self, seed_user, db,
    ):
        """The reviewer's shape: the authored pair is ordered, the stored pair is not."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        assert calendar.opening_bound() == date(2026, 1, 2), (
            "precondition: the schedule opens after the authored window"
        )
        template = bare_expense_template(db.session, seed_user)
        spec = spec_for(
            EVERY_PERIOD, user_id=user_id,
            starts_on=date(2025, 6, 1), end_bound=EndsOnDate(on=date(2025, 12, 1)),
        )

        with pytest.raises(EmptyAuthoredWindowError) as refused:
            author_rule(spec, calendar, template)

        assert refused.value.starts_on == date(2026, 1, 2), (
            "the refusal must name the first occurrence the row would have "
            "STORED, not the date the owner typed"
        )
        assert refused.value.end_date == date(2025, 12, 1)
        assert template.recurrence_rule is None, "the refusal wrote a rule"

    def test_a_paycheck_rule_whose_stop_reaches_the_opening_payday_is_written(
        self, seed_user, db,
    ):
        """The boundary: a stop ON the payday the start lifts to names one occurrence."""
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        template = bare_expense_template(db.session, seed_user)
        rule = author_rule(
            spec_for(
                EVERY_PERIOD, user_id=user_id,
                starts_on=date(2025, 6, 1), end_bound=EndsOnDate(on=date(2026, 1, 2)),
            ),
            calendar, template,
        )
        db.session.flush()
        assert rule.newest.starts_on == date(2026, 1, 2)
        assert rule.end_date == date(2026, 1, 2)

    def test_a_re_author_that_would_invert_the_stored_pair_leaves_the_row_as_it_was(
        self, seed_user, db,
    ):
        """The update shape: a MONTH rule switched to every paycheck with its bounds kept.

        ``[2025-06-01, 2025-12-01]`` is an ordered MONTH-unit pair the table
        admits; re-authored as every paycheck, the start lifts to
        ``2026-01-02`` and the pair inverts.  The refusal fires BEFORE the
        first column assignment, so every column reads as it did.
        """
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        template = bare_expense_template(db.session, seed_user)
        rule = author_rule(
            spec_for(
                MONTHLY, user_id=user_id,
                starts_on=date(2025, 6, 1), end_bound=EndsOnDate(on=date(2025, 12, 1)),
            ),
            calendar, template,
        )
        db.session.flush()
        before = derived_columns(rule) | {"end_date": rule.end_date}

        with pytest.raises(EmptyAuthoredWindowError):
            reauthor_rule(
                rule,
                replace(
                    recurrence_spec(rule),
                    unit=RecurrenceUnitEnum.PERIOD,
                    placement=PeriodPlacementEnum.CONTAINING_DATE,
                    interval_n=1,
                ),
                calendar,
            )

        assert derived_columns(rule) | {"end_date": rule.end_date} == before


class TestTheClampIsResolvedAndStoredOnTheRule:
    """The month-end clamp is carried by the RULE, never by a subtype row.

    **Rewritten at plan step R7c-a**, which falsified what this class used to
    say: that ``budget.recurrence_month_anchors`` holds the day a clamped
    anchor lost and that "there is no such column until plan step R7c, so the
    table must stay empty".  There is such a column now --
    ``recurrence_rules.nominal_day`` -- and ruling R-R16 means the satellite
    table is never written at all: it is dropped unwritten at R7c-c.

    So the guard flips.  It is no longer "nothing is stored"; it is **the
    clamp is stored on the rule and cleared from the rule**, and the subtype
    stays empty because it has no writer and never will.  Asserting the
    CLEARING is what the previous version could not: it checked the resolved
    value only, and a write door that set ``nominal_day`` and never unset it
    would have passed -- restoring the 31st on the next read of a rule the
    user had moved to the 15th, which is the exact residue the old row-based
    design was rejected for.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_a_clamped_day_resolves_its_nominal_day_and_writes_no_row(
        self, seed_user, db,
    ):
        """A day-31 rule anchored in a 30-day month: April has no 31st.

        The resolved anchor clamps to 2026-04-30 while ``nominal_day``
        carries the 31 the user meant, so nothing is lost -- and the day the
        rule fires on is that pair READ TOGETHER rather than a third column
        holding it, which is what ruling R-R16 collapsed and plan step R7c-c
        dropped.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                MONTHLY,
                user_id=user_id,
                starts_on=date(2026, 4, 30),
                nominal_day=31,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        resolved = resolved_for(rule)
        assert resolved.newest.starts_on == date(2026, 4, 30)
        assert resolved.newest.nominal_day == 31
        assert scheduling_day_of_month(rule) == 31
        # The COLUMNS carry what the resolved value carries (plan step
        # R7c-a): the date the month could hold, and the day the rule meant.
        assert rule.newest.starts_on == date(2026, 4, 30)
        assert rule.newest.nominal_day == 31

    @pytest.mark.usefixtures("seed_periods")
    def test_changing_the_day_changes_the_resolved_clamp(
        self, seed_user, db,
    ):
        """Moving the rule to the 15th drops the clamp, with no row to clean up.

        Presence was the discriminator when the row existed, and a surviving
        row would have restored the 31st on the next read of a rule the user
        moved to the 15th -- the residue an upsert-only backfill leaves.
        Recomputing removes the failure mode rather than the residue.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                MONTHLY,
                user_id=user_id,
                starts_on=date(2026, 4, 30),
                nominal_day=31,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()
        assert resolved_for(rule).newest.nominal_day == 31

        reauthor_rule(
            rule,
            replace(
                recurrence_spec(rule),
                starts_on=date(2026, 4, 15), nominal_day=None,
            ),
            calendar_for(user_id),
        )
        db.session.flush()

        resolved = resolved_for(rule)
        assert resolved.newest.starts_on == date(2026, 4, 15)
        assert resolved.newest.nominal_day is None
        # **The CLEARING, which is what this case exists for.**  A door that
        # set the column and never unset it would leave 31 here and restore
        # the month-end on the next read.
        assert rule.newest.starts_on == date(2026, 4, 15)
        assert rule.newest.nominal_day is None
        assert scheduling_day_of_month(rule) == 15
        assert_reauthoring_changes_nothing(rule)


class TestTheIntervalColumnSaysWhatTheCadenceSays:
    """``interval_n`` and the resolved cadence agree, for every cadence.

    **This class asserted the OPPOSITE until plan step R7c-c, deliberately.**
    ``encode_cadence`` wrote ``1`` for every pattern whose interval was baked
    into its NAME, so a Quarterly rule stored ``(unit_id = month, interval_n =
    1)`` -- read at face value, MONTHLY: 12 occurrences a year where 4 are
    owed, over the whole projection, in generated rows and in the projected
    balance.  Nothing read it that way, because every reader went through
    ``decode_pattern``; the class pinned the inequality so that it would go red
    the moment someone re-pointed the column, and whoever did that would be the
    person who had to move the readers with it.

    That happened.  The migration re-points the column and drops the pattern it
    had to be read through, so the pair can be honest and this class says so.
    It is the same guard turned around: it goes red if an encoding ever comes
    back.
    """

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize(
        ("cadence", "two_axis_interval"),
        [
            (EVERY_PERIOD, 1),
            (MONTHLY, 1),
            (MONTHLY_FIRST, 1),
            (QUARTERLY, 3),
            (SEMI_ANNUAL, 6),
            (ANNUAL, 1),
        ],
        ids=lambda value: getattr(value, "label", None),
    )
    def test_the_column_holds_the_cadences_own_interval(
        self, seed_user, db, cadence, two_axis_interval,
    ):
        """The stored column and the resolved cadence name one number.

        Swept over every named cadence rather than the two the encoding
        touched, because the property is now about all of them: a re-introduced
        encoding would show up on whichever one it re-encoded.

        Args:
            seed_user: The owner fixture.
            db: The session fixture.
            cadence: The cadence to author.
            two_axis_interval: The interval it means.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                cadence, user_id=user_id, starts_on=date(2026, 1, 15),
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        assert rule.newest.interval_n == two_axis_interval, (
            "the column stopped saying what the cadence says.  A stored "
            "interval that disagrees with the rule's own rhythm generates a "
            "bill at the wrong frequency for the life of the projection"
        )
        assert resolved_for(rule).newest.interval_n == two_axis_interval


class TestWhatTheWriteDoorNORMALISES:
    """The one column a re-author still moves, stated rather than discovered.

    **Two normalisations left at plan step R7c-c with the encoding that made
    them**: "every 1 paycheck" was stored under ``Every Period``'s name (two
    names for one reading, which the closed set forced a choice between), and a
    stale ``offset_periods`` was rewritten to 0 (that column is dropped, and
    the phase is derived on every read).

    What survives is the pay-period NORMALISATION of the first occurrence,
    which is not an encoding at all: a paycheck-space cadence fires on PAYDAYS,
    so a caller may author any date and ``resolve`` answers the payday of the
    paycheck that hosts it.  A stored value that was not a real occurrence is
    what ruling R-R16 removed, and this is the case that says the door applies
    it.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_a_mid_period_date_is_seated_on_its_paychecks_payday(
        self, seed_user, db, seed_periods,
    ):
        """A pay-period cadence stores a PAYDAY, never the authored date.

        Asserted with the occurrences either side, because a column pinned
        alone says nothing about whether the rule fires where the user meant:
        the first occurrence the walk yields must BE the stored value, which is
        what makes ``starts_on`` a real occurrence by construction rather than
        by two functions agreeing.
        """
        user_id = seed_user["user"].id
        payday = seed_periods[1].start_date
        mid_period = payday + timedelta(days=3)

        rule = author_rule(
            spec_for(
                EVERY_PERIOD, user_id=user_id, starts_on=mid_period,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        assert rule.newest.starts_on == payday
        assert rule_occurrences(rule, calendar_for(user_id))[0].occurrence == (
            payday
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_whole_number_of_years_in_months_is_stored_as_years(
        self, seed_user, db,
    ):
        """Ruling **R-R17** at the door: one rhythm, one spelling.

        Reachable from the form the moment the interval became a free box --
        a user may type "every 12 months" -- and it is the same rhythm as
        "every 1 year".  Two spellings would word one annual bill two ways on
        the Recurring surface and group them apart in the obligations filter.

        The pure substitution is covered in ``test_recurrence_frequency``; this
        is what says the DOOR applies it, which is what stores it.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                MONTHLY, user_id=user_id, interval_n=12,
                starts_on=date(2026, 3, 15),
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        assert rule.newest.interval_n == 1
        assert rule.newest.unit_id == ref_cache.recurrence_unit_id(
            RecurrenceUnitEnum.YEAR,
        )
        assert resolved_for(rule).newest.unit is RecurrenceUnitEnum.YEAR
        assert_reauthoring_changes_nothing(rule)


class TestTheIntervalRoundTripsThroughTheColumn:
    """An authored interval is the interval read back, for every unit.

    **This class changed subject twice.**  It first asserted that a calendar
    PATTERN named its own interval so the form's hidden input could not reach
    it; plan step R7b moved that protection into ``decode_pattern``, which
    ignored a posted interval for every pattern that named one; plan step R7c-c
    deletes both, because there is no encoding left for a value to survive.

    What is left is the property the whole seam rests on and the only one that
    was ever about money: an authored cadence written through the door and read
    back is the SAME cadence.  It is now a straight round trip through one
    column, which is the point of the leaf.
    """

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize(
        ("cadence", "interval_n"),
        [
            (EVERY_N_PERIODS, 4),
            (MONTHLY, 2),
            (MONTHLY, 5),
            (QUARTERLY, 3),
            (ANNUAL, 2),
        ],
        ids=lambda value: getattr(value, "label", None),
    )
    def test_an_authored_interval_reads_back_unchanged(
        self, seed_user, db, cadence, interval_n,
    ):
        """Including the intervals the closed pattern set could not name.

        ``(2, MONTH)`` and ``(2, YEAR)`` are the two cadences this arc exists
        for: they resolve and walk correctly and had nowhere to be written
        until this leaf.  Sweeping them beside the ones the closed set could
        name is what says the column is general rather than widened for a case.

        Args:
            seed_user: The owner fixture.
            db: The session fixture.
            cadence: The cadence whose unit and placement to author.
            interval_n: The interval to state.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                cadence, user_id=user_id, interval_n=interval_n,
                starts_on=date(2026, 2, 10),
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        assert rule.newest.interval_n == interval_n
        assert recurrence_spec(rule).interval_n == interval_n
        assert resolved_for(rule).newest.interval_n == interval_n

    def test_switching_from_paychecks_to_quarterly_restates_the_cadence(
        self, seed_user, db, seed_periods,
    ):
        """An edit that changes the UNIT changes the interval with it.

        A caller states ``(3, MONTH)`` and the row cannot come to mean "every 4
        months", because the interval it stated is what it gets back.  The
        column carried a PAYCHECK count before the edit, so this is also the
        case that says nothing of the old cadence survives into the new one.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                EVERY_N_PERIODS,
                user_id=user_id,
                interval_n=4,
                starts_on=seed_periods[0].start_date,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        reauthor_rule(
            rule,
            replace(
                recurrence_spec(rule),
                unit=RecurrenceUnitEnum.MONTH,
                interval_n=3,
                starts_on=date(2026, 2, 10),
            ),
            calendar_for(user_id),
        )
        db.session.flush()

        resolved = resolved_for(rule)
        assert resolved.newest.interval_n == 3
        assert resolved.newest.unit is RecurrenceUnitEnum.MONTH
        assert resolved.newest.placement is PeriodPlacementEnum.CONTAINING_DATE
        assert rule.newest.interval_n == 3
        assert_reauthoring_changes_nothing(rule)
