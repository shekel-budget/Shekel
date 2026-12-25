"""Migration ``7c2e9f4b1d60``: a definition's first price has no date.

task#6109 under step#5313.  The upgrade deletes each version that states no
change from the one before it and clears each series' earliest date; the
downgrade dates each first price before every later change.  Neither moves a
price on any day, which is the claim graded hardest here.

**Both directions are EXECUTED** over each case's own database.  A case about
the upgrade states dated versions alone and steps the schema down under them,
which writes no row where no version is undated, so the upgrade meets the
series as they stood before the revision.
That the models build the same table is ``test_schema_parity``'s case, which
compares every index's definition.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db as _db
from app.models.template_amount_version import TemplateAmountVersion
from app.services import template_amount_service as tas
from tests._test_helpers import (
    constraint_name_from,
    create_savings_account,
    load_migration_module,
    make_expense_template,
    make_salary_profile,
    make_transfer_template,
    run_migration_callable as _run,
)

_MIGRATION = load_migration_module(
    "7c2e9f4b1d60_a_definitions_first_price_has_no_date.py",
)

#: The later revision that keys both indexes by a price's series too (step#5216).
_SERIES_REVISION = load_migration_module(
    "9d4e6a2b7c31_a_price_names_the_series_it_is_in.py",
)

_TRANSACTION_INDEX = "uq_template_amount_versions_transaction_effective"
_TRANSFER_INDEX = "uq_template_amount_versions_transfer_effective"

#: Noon UTC on 2026-08-12, the same day in New York.
_RECORDED = datetime(2026, 8, 12, 12, 0, tzinfo=timezone.utc)

#: Every day of 2026, and the two ends of what the range CHECK admits.
_DAYS = [
    date(2000, 1, 1),
    *(date(2026, 1, 1) + timedelta(days=n) for n in range(365)),
    date(2100, 12, 31),
]


def _states(definition, *versions, recorded=_RECORDED):
    """Give *definition* exactly *versions*, ``(effective_date, amount)`` each.

    The fixture's own price goes first, in a flush of its own: a session
    INSERTs before it DELETEs, so two first prices would meet in one flush.
    """
    definition.amount_versions.clear()
    _db.session.flush()
    for effective_date, amount in versions:
        definition.amount_versions.append(TemplateAmountVersion(
            series_number=1, effective_date=effective_date, amount=Decimal(amount),
            created_at=recorded,
        ))
    _db.session.flush()
    return definition


def _expense(seed_user, name, *versions, recorded=_RECORDED):
    """Return an expense definition named *name* stating *versions*."""
    return _states(
        make_expense_template(_db.session, seed_user, name=name),
        *versions, recorded=recorded,
    )


def _transfer(seed_user, name, *versions, recorded=_RECORDED):
    """Return a transfer definition named *name*, into a savings account of its own."""
    savings = create_savings_account(
        seed_user, _db.session, name, Decimal("0.00"),
    )
    definition = make_transfer_template(_db.session, seed_user, savings)
    definition.name = name
    return _states(definition, *versions, recorded=recorded)


def _stored(definition):
    """Return *definition*'s series as the database holds it, oldest first."""
    _db.session.expire_all()
    return [
        (effective_date, str(amount))
        for effective_date, amount in tas.series_image(definition)
    ]


def _prices(definition):
    """Return what *definition* is worth on each of :data:`_DAYS`, at head."""
    _db.session.expire_all()
    return [tas.amount_as_of(definition, day) for day in _DAYS]


def _prices_below(definition):
    """Return what *definition* was worth on each of :data:`_DAYS` below this revision.

    The rule the app read a dated series by until step#5313: the newest price at
    or before the day, and before every date the EARLIEST one, which held flat.
    Stated here because head's reader answers nothing before a series' first
    date, and a migration that moves no price is graded against the reader the
    data was written for.
    """
    dated = _stored(definition)
    return [
        Decimal(([amount for since, amount in dated if since <= day] or [dated[0][1]])[-1])
        for day in _DAYS
    ]


def _schema():
    """Return the date's nullability and both indexes' definitions."""
    nullable = _db.session.execute(text(
        "SELECT is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'budget' "
        "AND table_name = 'template_amount_versions' "
        "AND column_name = 'effective_date'"
    )).scalar_one()
    indexes = dict(_db.session.execute(text(
        "SELECT indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = 'budget' AND indexname = ANY(:names)"
    ), {"names": [_TRANSACTION_INDEX, _TRANSFER_INDEX]}).all())
    return nullable, indexes


class TestTheUpgrade:
    """Dated series in, each with an undated first price out."""

    def test_each_series_first_price_loses_its_date_and_no_other(
        self, app, db, seed_user,
    ):
        """Two definitions of each kind, so no series is read as another's.

        The second of each states the price the first one's series would put
        just before it: read as one series, it would be deleted as no change.
        """
        del app
        geico = _expense(
            seed_user, "Geico",
            (date(2026, 9, 1), "165.30"), (date(2026, 4, 1), "178.00"),
            (date(2026, 6, 1), "178.32"),
        )
        yearly = _expense(seed_user, "Yearly", (date(2027, 1, 15), "165.30"))
        saving = _transfer(
            seed_user, "Saving",
            (date(2026, 5, 21), "250.00"), (date(2026, 6, 4), "300.00"),
        )
        holiday = _transfer(seed_user, "Holiday", (date(2026, 7, 1), "300.00"))

        _run(_MIGRATION.downgrade, db.session)
        _run(_MIGRATION.upgrade, db.session)

        assert _stored(geico) == [
            (None, "178.00"), (date(2026, 6, 1), "178.32"),
            (date(2026, 9, 1), "165.30"),
        ]
        assert _stored(yearly) == [(None, "165.30")]
        assert _stored(saving) == [
            (None, "250.00"), (date(2026, 6, 4), "300.00"),
        ]
        assert _stored(holiday) == [(None, "300.00")]

    def test_a_series_nothing_prices_from_today_is_converted_too(
        self, app, db, seed_user,
    ):
        """A salary profile prices this definition; its series waits for an archive."""
        del app
        paycheck = _expense(
            seed_user, "Paycheck", (date(2026, 4, 1), "2000.00"),
        )
        make_salary_profile(seed_user, db.session).template_id = paycheck.id
        db.session.flush()
        db.session.expire(paycheck)
        assert not tas.owns_its_amount(paycheck)

        _run(_MIGRATION.downgrade, db.session)
        _run(_MIGRATION.upgrade, db.session)

        assert _stored(paycheck) == [(None, "2000.00")]

    def test_a_version_that_states_no_change_is_deleted(
        self, app, db, seed_user,
    ):
        """100, 100, 120, 120, 120, 100 is a rise in June and a fall in September.

        The September $100.00 stays though an earlier version states it: it is
        compared with the version before it, $120.00.
        """
        del app
        bill = _expense(
            seed_user, "Water",
            (date(2026, 4, 1), "100.00"), (date(2026, 5, 1), "100.00"),
            (date(2026, 6, 1), "120.00"), (date(2026, 7, 1), "120.00"),
            (date(2026, 8, 1), "120.00"), (date(2026, 9, 1), "100.00"),
        )
        before = _prices_below(bill)

        _run(_MIGRATION.downgrade, db.session)
        _run(_MIGRATION.upgrade, db.session)

        assert _stored(bill) == [
            (None, "100.00"), (date(2026, 6, 1), "120.00"),
            (date(2026, 9, 1), "100.00"),
        ]
        assert _prices(bill) == before


class TestTheDowngrade:
    """Each first price is dated before every later change."""

    @pytest.mark.parametrize("recorded, later, expected", [
        # Nothing later: the day it was recorded.
        (_RECORDED, [], date(2026, 8, 12)),
        # 03:00 UTC on the 13th is 11 PM on the 12th in New York.
        (
            datetime(2026, 8, 13, 3, 0, tzinfo=timezone.utc), [],
            date(2026, 8, 12),
        ),
        # Recorded before its first change: still the day it was recorded.
        (_RECORDED, [date(2026, 9, 1), date(2027, 1, 1)], date(2026, 8, 12)),
        # A change on the day it was recorded, and one before: the day before.
        (_RECORDED, [date(2026, 8, 12)], date(2026, 8, 11)),
        (_RECORDED, [date(2026, 9, 1), date(2026, 6, 1)], date(2026, 5, 31)),
    ])
    @pytest.mark.parametrize("make", [_expense, _transfer])
    def test_it_is_dated_when_recorded_or_the_day_before_the_next_change(
        self, app, db, seed_user, make, recorded, later, expected,
    ):
        """The first price takes *expected*; every change keeps its own date.

        A second definition whose only change is years earlier stands beside
        it, so a date worked from another series' change would show.
        """
        del app
        changes = [
            (day, f"{110 + index}.00") for index, day in enumerate(sorted(later))
        ]
        definition = make(
            seed_user, "Graded", (None, "100.00"), *changes, recorded=recorded,
        )
        make(seed_user, "Beside it", (None, "7.00"), (date(2020, 1, 1), "8.00"))
        before = _prices(definition)

        _run(_MIGRATION.downgrade, db.session)

        assert _stored(definition) == [(expected, "100.00"), *changes]
        assert _prices_below(definition) == before

    def test_a_first_price_with_no_day_left_is_refused_and_nothing_is_written(
        self, app, db, seed_user,
    ):
        """A change on 2000-01-01, the range CHECK's first day, leaves none before it."""
        del app
        stuck = _expense(
            seed_user, "Stuck", (None, "100.00"), (date(2000, 1, 1), "120.00"),
        )
        fine = _expense(seed_user, "Fine", (None, "50.00"))
        head = _schema()
        stuck_id = tas.amount_versions(stuck)[0].id

        with pytest.raises(RuntimeError) as refused:
            _run(_MIGRATION.downgrade, db.session)
        db.session.rollback()

        message = str(refused.value)
        assert "1 first price(s) cannot be dated" in message
        assert f"({stuck_id}, {stuck.id}, None, Decimal('100.00'))" in message
        assert _schema() == head
        assert _stored(stuck) == [
            (None, "100.00"), (date(2000, 1, 1), "120.00"),
        ]
        assert _stored(fine) == [(None, "50.00")]


class TestTheSchema:
    """A first price needs no date, and a definition has only one."""

    def test_the_round_trip(self, app, db):
        """Down requires the date and lets NULLs differ; up undoes both exactly.

        Asked at this revision's own schema: a later one's column goes first, as
        ``flask db downgrade`` walks them.
        """
        del app
        _run(_SERIES_REVISION.downgrade, db.session)
        head = _schema()
        assert head[0] == "YES"
        assert len(head[1]) == 2
        for definition in head[1].values():
            assert "UNIQUE" in definition
            assert "NULLS NOT DISTINCT WHERE" in definition

        _run(_MIGRATION.downgrade, db.session)

        assert _schema() == ("NO", {
            name: definition.replace(" NULLS NOT DISTINCT", "")
            for name, definition in head[1].items()
        })

        _run(_MIGRATION.upgrade, db.session)

        assert _schema() == head

    @pytest.mark.parametrize("make, index", [
        (_expense, _TRANSACTION_INDEX), (_transfer, _TRANSFER_INDEX),
    ])
    def test_a_second_first_price_is_refused(
        self, app, db, seed_user, make, index,
    ):
        """Two definitions may each hold one; neither may hold two."""
        del app
        definition = make(seed_user, "One", (None, "100.00"))
        make(seed_user, "Another", (None, "100.00"))
        db.session.commit()

        definition.amount_versions.append(TemplateAmountVersion(
            series_number=1, effective_date=None, amount=Decimal("120.00"),
        ))
        with pytest.raises(IntegrityError) as refused:
            db.session.flush()

        assert constraint_name_from(refused.value) == index
        db.session.rollback()
