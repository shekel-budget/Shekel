"""The door covers the table, and both invariants hold over every cadence the app can author."""

import ast
import inspect
import textwrap
from dataclasses import fields
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.extensions import db as _db
from app.models.recurrence_rule import RecurrenceRule
from app.models.recurrence_stretch import RecurrenceStretch
from app.services.pay_calendar import calendar_for
from tests.oracles.recurrence_baseline import BASELINE_CADENCES, EVERY_PERIOD
from app.services.recurrence import (
    AuthoredLine,
    RecurrenceSpec,
    author_rule,
    recurrence_spec,
    resolve,
)
from app.services.recurrence import _authoring, _stored
from tests._test_helpers import (
    bare_expense_template,
    create_savings_account,
    make_line_cadence_rule,
    make_expense_template,
    make_salary_profile,
    make_transfer_template,
)

from ._helpers import (
    _AUTHORED_COLUMNS,
    _LINE_COLUMNS,
    _OWNING_ARC_COLUMNS,
    _DERIVED_COLUMNS,
    _DB_ASSIGNED_COLUMNS,
    _RETIRED_COLUMNS,
    derived_columns,
    spec_for,
    assert_reauthoring_changes_nothing,
    assert_resolves_completely,
)


def _columns_assigned_by(name: str, *functions: str) -> set[str]:
    """Return every ``<name>.<column> = ...`` target inside *functions* of the write door.

    Read from the SOURCE rather than inferred from behaviour, because the
    property is about what the function can write at all, and a column it never
    assigns is invisible to every behavioural check -- a value nobody writes
    also never changes.

    Args:
        name: What they call the row they write.
        functions: Every function that writes the line, or a set of its terms.

    Returns:
        The assigned attribute names.
    """
    source = inspect.getsource(_authoring)
    tree = ast.parse(source)
    doors = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in functions
    ]
    assert len(doors) == len(functions), "a function of the write door was renamed"
    return {
        target.attr
        for door in doors
        for node in ast.walk(door)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == name
    }


class TestTheAuthoredSurfaceIsWholeAndClosed:
    """Every column of both tables is either authored or assigned by the database.

    The door writes a whole ``RecurrenceSpec`` rather than a field at a time,
    which is only meaningful if the door actually COVERS the table.  Add a
    column to ``budget.recurrence_stretches`` and forget the door, and it silently
    stops being able to author it: the column takes its server default forever,
    no writer can set it, and no other test notices -- the round-trip and
    idempotence checks both pass, because a value nobody writes also never
    changes.

    **Asserted against what ``_author`` ASSIGNS, not against the spec's field
    names**, and plan step R7b is why.  The two were the same set while every
    spec field was a column; they are not any more -- a caller authors ``unit``
    and ``placement`` and the door encodes both into ``pattern_id`` -- and a
    shape comparison between two vocabularies can only be kept true by a
    hand-maintained exception list, which is the thing this class exists
    instead of.  The assignment census is also STRONGER: it fails on a column
    the spec carries and the door forgets, which the old comparison could not
    see.

    **It DID fail, on purpose, at plan step R7c-a**, which is what this
    paragraph used to predict -- though it named ``anchor_date``, a column the
    D28 ruling of 2026-08-14 replaced with ``starts_on``.  Exactly one of the
    two arms fired, and which one is the useful part: the door already assigned
    all five new columns, so the census passed; what failed was
    :meth:`test_the_helper_covers_every_authored_column`, because the list the
    comparison helpers read had not grown with the table.  That is the arm
    catching a column that would otherwise sit outside every round-trip
    assertion in this file.
    """

    def test_the_write_door_assigns_every_column_the_database_does_not(self):
        """``_write_end`` writes a line and three functions a set of its terms, whole.

        Every column but the DB-assigned and RETIRED ones.  ``_write_terms`` writes what a
        set says, ``_terms_from`` the prices it reads, and ``_hold`` how far it goes.  The
        line's ``stretches`` is its relationship to its terms, not a column.
        """
        line = {column.key for column in RecurrenceRule.__table__.columns}
        terms = {column.key for column in RecurrenceStretch.__table__.columns}

        assert _columns_assigned_by("rule", "_write_end") == (
            line - _DB_ASSIGNED_COLUMNS - _RETIRED_COLUMNS - _OWNING_ARC_COLUMNS
        )
        assert _columns_assigned_by("terms", "_write_terms", "_terms_from", "_hold") == (
            terms - _DB_ASSIGNED_COLUMNS - _RETIRED_COLUMNS
        ), (
            "budget.recurrence_stretches and the write door have diverged.  A "
            "column none of these assigns cannot be authored at all -- "
            "it would keep its server default forever, and neither the "
            "round-trip nor the idempotence check would notice, because a "
            "value nobody writes also never changes."
        )

    def test_the_helpers_cover_every_column_between_them(self):
        """The two lists PARTITION the table, so no column escapes both.

        The comparison helpers in this file read only these names, so a name
        missing from both would exempt that column from every assertion built
        on them.  Keyed on the TABLE because that is what they ``getattr`` off.

        **Disjointness is asserted too**: a column on both lists would be
        claimed as caller-stated AND as resolver-derived, and the two carry
        opposite expectations under a schedule rebuild -- one must not move,
        the other legitimately does.
        """
        assert not set(_AUTHORED_COLUMNS) & set(_DERIVED_COLUMNS), (
            "a column cannot be both authored and derived: the reset and "
            "round-trip assertions expect it to hold still, and the resolver "
            "assertion expects it to follow the schedule."
        )
        line = {column.key for column in RecurrenceRule.__table__.columns}
        terms = {column.key for column in RecurrenceStretch.__table__.columns}

        assert set(_LINE_COLUMNS) == (
            line - _DB_ASSIGNED_COLUMNS - _RETIRED_COLUMNS - _OWNING_ARC_COLUMNS
        )
        assert set(_AUTHORED_COLUMNS) | set(_DERIVED_COLUMNS) == (
            terms - _DB_ASSIGNED_COLUMNS - _RETIRED_COLUMNS
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_the_owning_arc_is_written_and_exclusive(self, seed_user, db):
        """``author_rule`` fills exactly one arm of the arc, for either kind.

        The behavioural stand-in for the AST census above, which cannot see
        these two columns because ``_author`` does not assign them --
        :func:`~app.services.recurrence.author_rule` does, from the ``owner``
        it takes.  Without this the pair would sit outside every assertion in
        this file: a door that stopped linking the owner would leave both NULL,
        and only ``ck_recurrence_rules_one_owner`` firing at flush would say
        so, which is a constraint reporting a code defect rather than a test
        catching one.

        Every kind, because the arc has three arms and one call site fills
        any -- ``owner.recurrence_rule`` dispatches on the owner's own mapper,
        so a regression that hard-coded one arm would pass on the other
        definitions.  The third arm, a payroll deduction, arrived at plan step
        salary:R15-b (ruling R-SAL32) and reads its owner through its profile.

        Args:
            seed_user: The owner fixture.
            db: The session fixture.
        """
        # pylint: disable=import-outside-toplevel
        from app.models.paycheck_line import PaycheckLine
        from app.models.ref import CalcMethod, PaycheckLineKind

        user_id = seed_user["user"].id
        savings = create_savings_account(
            seed_user, db.session, "Arc Savings", Decimal("0.00"),
        )
        expense = make_expense_template(db.session, seed_user)
        transfer = make_transfer_template(db.session, seed_user, savings)
        profile = make_salary_profile(seed_user, db.session)
        db.session.flush()
        deduction = PaycheckLine(
            salary_profile_id=profile.id,
            paycheck_line_kind_id=db.session.query(PaycheckLineKind).first().id,
            calc_method_id=db.session.query(CalcMethod).first().id,
            name="Arc Health", amount=Decimal("100.00"),
        )
        db.session.add(deduction)
        db.session.flush()
        make_line_cadence_rule(db.session, deduction, 24)

        arms = ("transaction_template_id", "transfer_template_id", "paycheck_line_id")
        for owner, filled in (
            (expense, "transaction_template_id"),
            (transfer, "transfer_template_id"),
            (deduction, "paycheck_line_id"),
        ):
            rule = owner.recurrence_rule
            assert rule is not None, (
                f"{type(owner).__name__} carries no rule, so the arc this "
                f"test grades was never written"
            )
            assert getattr(rule, filled) == owner.id, (
                f"author_rule did not point {filled} at the "
                f"{type(owner).__name__} it was given"
            )
            for empty in arms:
                if empty == filled:
                    continue
                assert getattr(rule, empty) is None, (
                    f"author_rule filled {empty} beside {filled}; "
                    f"ck_recurrence_rules_one_owner allows exactly one"
                )
            assert rule.user_id == user_id, (
                "the derived user_id does not read through to the owner's"
            )

    def test_the_derived_columns_equal_the_resolver(self, seed_user, db, seed_periods):  # pylint: disable=unused-argument
        """Every DERIVED column holds what the resolver answers, per cadence.

        **What this proves, stated narrowly because an adversarial review of
        plan step R7c-a found the wider claim false.**  It says the write door
        ASSIGNS every derived column from the resolver and that the read door
        round-trips them -- so a door that forgot one, or a read that lost a
        field, fails here.  It does **not** grade the first occurrence itself:
        both sides of the comparison read ``starts_on`` off ``resolve``, so it
        is a producer checked against itself, which
        ``docs/plans/verification.md`` standard 2 rules out.  The independent
        oracle for that date is the occurrence WALK, in
        :class:`TestTheFirstOccurrenceIsTheWalksFirstYield`
        (``test_recurrence_occurrence/test_the_bounds_and_the_first_occurrence.py``).

        Asserted per cadence rather than once because the door's branch set is
        per unit -- a pay-period rule's ``starts_on`` is a PAYDAY and a
        calendar rule's is the date it states.

        Args:
            seed_user: The owner fixture.
            db: The session fixture.
            seed_periods: The owner's schedule.
        """
        user_id = seed_user["user"].id
        calendar = calendar_for(user_id)
        for cadence in BASELINE_CADENCES:
            rule = author_rule(
                spec_for(
                    cadence, user_id=user_id,
                    starts_on=date(2026, 1, 15),
                ),
                calendar,
                bare_expense_template(db.session, seed_user),
            )
            db.session.flush()
            resolved = resolve(recurrence_spec(rule), calendar)
            assert derived_columns(rule) == {
                "interval_n": resolved.newest.interval_n,
                "unit_id": ref_cache.recurrence_unit_id(resolved.newest.unit),
                "unit_has_day_of_month": (
                    ref_cache.recurrence_unit_has_day_of_month(resolved.newest.unit)
                ),
                "placement_id": ref_cache.period_placement_id(
                    resolved.newest.placement,
                ),
                "shift_id": ref_cache.business_day_shift_id(resolved.newest.shift),
                "starts_on": resolved.newest.starts_on,
                "nominal_day": resolved.newest.nominal_day,
                # The member's value is what the column names (plan step
                # recurrence:R8-c); every baseline cadence reads its day.
                "weekday_reading": (
                    None if resolved.newest.weekday_reading is None
                    else resolved.newest.weekday_reading.value
                ),
                "max_per_month": resolved.newest.max_per_month,
            }, (
                f"the {cadence} rule's stored cadence columns disagree "
                f"with what the resolver answers for it, so the table states "
                f"its cadence twice and the two have drifted."
            )

    def test_every_retired_column_still_exists(self):
        """:data:`_RETIRED_COLUMNS` names columns, not memories.

        The exemption list above is what keeps the write-door census passing
        for a column nothing writes, so a stale name on it would silently
        exempt nothing while reading as though it did -- and once plan step
        R7c drops these columns, this is what says the list must empty with
        them.
        """
        table_columns = {
            column.key
            for model in (RecurrenceRule, RecurrenceStretch)
            for column in model.__table__.columns
        }

        assert _RETIRED_COLUMNS <= table_columns, (
            f"_RETIRED_COLUMNS names "
            f"{_RETIRED_COLUMNS - table_columns}, which "
            f"budget.recurrence_rules does not carry.  A dropped column needs "
            f"no exemption; remove the name with the migration that drops it."
        )

    def test_every_spec_field_reaches_the_row(self):
        """No field of the spec is silently dropped on the way to the table.

        The census above says the door fills every column; this says the door
        READS every field.  Together they close the two directions a write door
        can be incomplete in.

        **The exception list is EMPTY since plan step R7b-4**, and that is the
        strongest this assertion has ever been.  ``offset_periods`` sat on it
        -- a spec field ``_author`` deliberately did not read, taking the
        resolver's answer instead because the value is DERIVED on every write
        (defect **D1**'s fix).  A field a caller can state and the door
        ignores is a field that lies about what it does, so R7b-4 removed it
        from the spec rather than from this list: nobody authors a phase now.

        **Two names, not one, since plan step R7c-b.**  A spec field reaches
        the row by one of two routes: the door copies it (``spec.x``) or the
        RESOLVER answers it and the door copies that (``resolved.x``).
        ``starts_on`` travels the second route and must -- a paycheck-space
        rule's first occurrence is normalised onto a payday, so the value the
        column holds is deliberately not the one the caller stated -- and
        counting only ``spec.`` reads would have reported it as dropped.
        Widening the census does not weaken it: a field on NEITHER name is
        still a field nothing carries, and whether ``resolve`` carries what it
        is handed is graded separately, by
        ``test_recurrence_resolution.TestTotality``.

        **And two functions beside the door**: what a spec says of the
        OLDER terms (``starts_at_place``, ``kept_through``) reaches the table through
        ``_stored.kept_terms``, the one answer to which of them a line keeps, which the door
        stores as it is (step#5218).  The breaks its own terms go on over reach it through
        ``AuthoredLine``, which holds each run of places as a set, and the door stores each
        (step#5217, ``test_a_date_carried_over_a_break``).
        """
        source = "\n".join((
            inspect.getsource(_authoring), inspect.getsource(_stored.kept_terms),
            textwrap.dedent(inspect.getsource(AuthoredLine.__post_init__)),
        ))
        carriers = {"spec", "resolved"}
        read_from_spec = {
            node.attr
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in carriers
        }
        spec_fields = {field.name for field in fields(RecurrenceSpec)}

        assert spec_fields - read_from_spec == set(), (
            "a RecurrenceSpec field the write door never reads -- on the spec "
            "OR on the value the resolver returns -- is one a caller can "
            "state and the table will not carry."
        )


class TestEveryCadenceAuthorsAndResolves:
    """Both invariants, stated over every cadence the app can author."""

    @pytest.mark.parametrize(
        "cadence", BASELINE_CADENCES, ids=lambda c: c.label,
    )
    def test_an_authored_rule_resolves_and_round_trips(
        self, seed_user, db, seed_periods, cadence,
    ):
        """Every cadence resolves completely, and re-authoring is a no-op.

        Parametrised over the whole shared vocabulary rather than a sample.
        Completeness is the property the ``NOT NULL`` columns rest on -- a
        cadence that resolved partially would be an un-storable row -- and
        idempotence is what makes the read-modify-re-author idiom safe for
        every writer in the application.
        """
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                cadence,
                user_id=user_id,
                starts_on=seed_periods[1].start_date,
            ),
            calendar_for(user_id),
            bare_expense_template(db.session, seed_user),
        )
        db.session.flush()

        assert_resolves_completely(rule)
        assert_reauthoring_changes_nothing(rule)

    @pytest.mark.usefixtures("db", "seed_periods")
    def test_the_rule_is_flushed_with_an_id_the_caller_can_link(
        self, seed_user,
    ):
        """``author_rule`` flushes, because every caller links the rule next."""
        user_id = seed_user["user"].id
        rule = author_rule(
            spec_for(
                EVERY_PERIOD,
                user_id=user_id,
            ),
            calendar_for(user_id),
            bare_expense_template(_db.session, seed_user),
        )

        assert rule.id is not None
        assert _db.session.get(RecurrenceRule, rule.id) is rule
