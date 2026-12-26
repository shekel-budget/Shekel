"""``restate_line``: a line whose dates are moved from outside it keeps its sets of terms.

New paydays and a card's corrected terms move the dates of a line its owner did not change
(step#5218, its task#7040).  Each set of terms is written where it stood, so it reads the
prices it read; one with no paycheck left is deleted, and one said as two is two, at the same
prices (its task#7044).
"""

from dataclasses import replace
from datetime import date

import pytest

from app.models.recurrence_stretch import RecurrenceStretch
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    NEVER_ENDS,
    AuthoredLine,
    EarlierTerms,
    EndsOnDate,
    author_rule,
    authored_line,
    read_prices_from,
    reauthor_rule,
    recurrence_spec,
    restate_line,
)
from tests._test_helpers import bare_expense_template
from tests.oracles.recurrence_baseline import MONTHLY

from ._helpers import spec_for

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="calendar")
def _calendar(seed_user):
    """The owner's pay-period schedule."""
    return calendar_for(seed_user["user"].id)


@pytest.fixture(name="rent")
def _rent(seed_user, db, calendar):
    """Rent on the 25th from Jan 25, its 3rd re-dated to Mar 10 and its 6th to Jun 12.

    The 6th on read the second series of prices.
    """
    rule = author_rule(
        spec_for(MONTHLY, user_id=seed_user["user"].id, starts_on=date(2026, 1, 25)),
        calendar, bare_expense_template(db.session, seed_user),
    )
    for day, place in ((date(2026, 3, 10), 3), (date(2026, 6, 12), 6)):
        reauthor_rule(rule, replace(
            recurrence_spec(rule), starts_on=day, starts_at_place=place,
        ), calendar)
    read_prices_from(rule, 2)
    db.session.commit()
    return rule


def _stored(db, rule):
    """``[(first place, last place stored, first date, prices)]`` of its sets, read back."""
    db.session.commit()
    db.session.expire_all()
    return sorted(
        (terms.from_place, terms.until_place, terms.starts_on, terms.series_number)
        for terms in rule.stretches
    )


def _moved(line, *starts):
    """*line* with its sets, oldest first, starting at *starts*, each ``(date, place)``."""
    specs = [
        replace(spec, starts_on=day, starts_at_place=place)
        for spec, (day, place) in zip(
            [*(terms.spec for terms in line.earlier), line.newest], starts, strict=True,
        )
    ]
    return AuthoredLine(newest=specs[-1], earlier=tuple(
        replace(terms, spec=spec) for terms, spec in zip(line.earlier, specs)
    ))


def test_each_set_is_written_where_it_stood(db, rent, calendar):
    """Every date two days later: the same three rows, with the prices they read."""
    rows = {terms.id for terms in rent.stretches}

    restate_line(rent, _moved(
        authored_line(rent),
        (date(2026, 1, 27), 1), (date(2026, 3, 12), 3), (date(2026, 6, 14), 6),
    ), calendar)

    assert _stored(db, rent) == [
        (1, None, date(2026, 1, 27), 1), (3, None, date(2026, 3, 12), 1),
        (6, None, date(2026, 6, 14), 2),
    ]
    assert {terms.id for terms in rent.stretches} == rows


def test_sets_that_start_later_keep_their_rows(db, rent, calendar):
    """The 1st is gone, and the 3rd: each set starts one place later, at its own prices.

    The first set still goes through the 2nd and the second through the 5th, so nothing says
    how far either goes but the next one's start, except the first's, which now stops one
    place before the 4th.
    """
    rows = {terms.id for terms in rent.stretches}

    restate_line(rent, _moved(
        authored_line(rent),
        (date(2026, 2, 25), 2), (date(2026, 4, 10), 4), (date(2026, 6, 12), 6),
    ), calendar)

    assert _stored(db, rent) == [
        (2, 2, date(2026, 2, 25), 1), (4, None, date(2026, 4, 10), 1),
        (6, None, date(2026, 6, 12), 2),
    ]
    assert {terms.id for terms in rent.stretches} == rows


def test_a_set_the_line_no_longer_has_is_deleted(db, rent, calendar):
    """The first two bills are gone: the line starts at the 3rd, and two rows are left."""
    line = authored_line(rent)

    restate_line(rent, replace(line, earlier=line.earlier[1:]), calendar)

    assert _stored(db, rent) == [
        (3, None, date(2026, 3, 10), 1), (6, None, date(2026, 6, 12), 2),
    ]
    assert db.session.query(RecurrenceStretch).filter_by(rule_id=rent.id).count() == 2


def test_a_set_said_as_two_is_two_at_the_same_prices(db, rent, calendar):
    """The 3rd to the 5th, on the 10th: the 4th and 5th said as the 8th of each month.

    The set that stood keeps its row and its place, and the new one governs from the 4th.
    Each reads the first series of prices, as the set they were did.
    """
    rows = {terms.from_place: terms.id for terms in rent.stretches}
    line = authored_line(rent)
    first, second = line.earlier

    restate_line(rent, replace(line, earlier=(
        first,
        replace(second, through_place=3),
        EarlierTerms(
            replace(second.spec, starts_on=date(2026, 4, 8), starts_at_place=4),
            through_place=5,
        ),
    )), calendar)

    assert _stored(db, rent) == [
        (1, None, date(2026, 1, 25), 1), (3, None, date(2026, 3, 10), 1),
        (4, None, date(2026, 4, 8), 1), (6, None, date(2026, 6, 12), 2),
    ]
    assert rows.items() <= {terms.from_place: terms.id for terms in rent.stretches}.items()


def test_the_end_is_written_with_the_first_place_it_may_stop(db, rent, calendar):
    """Ends Aug 14, stopping places from the 9th; then no end, and no place with it."""
    line = authored_line(rent)
    ends = replace(line.newest, end_bound=EndsOnDate(on=date(2026, 8, 14)), end_from_place=9)

    restate_line(rent, replace(line, newest=ends), calendar)
    db.session.commit()
    assert (rent.end_date, rent.end_from_place) == (date(2026, 8, 14), 9)

    restate_line(
        rent, replace(line, newest=replace(ends, end_bound=NEVER_ENDS)), calendar,
    )
    db.session.commit()
    assert (rent.end_date, rent.max_occurrences, rent.end_from_place) == (None, None, None)


def test_a_line_restated_as_it_stands_moves_nothing(db, rent, calendar):
    """The line read is the line written."""
    before = _stored(db, rent)

    restate_line(rent, authored_line(rent), calendar)

    assert _stored(db, rent) == before
