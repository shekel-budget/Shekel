"""The withholding catalogue is the enum, and each column's domain is the database's: every CHECK
refuses its out-of-domain value by name.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.ref import WithholdingKind
from tests._empty import EMPTY_LIST

from ._helpers import (
    _STUB_TABLES,
    _MODELS,
    _PAYDAY,
    _BASE_PAY,
    _WITHHOLDINGS,
    _profile,
    _line,
    _amount,
    _stub,
    _withholding,
    _one_off,
    _whole_stub,
    _refused,
    _scalar,
    _stated_checks,
)


class TestTheWithholdingKindsAreTheEnum:
    """``ref.withholding_kinds`` is exactly :class:`WithholdingKindEnum`."""

    def test_the_catalogue_holds_exactly_the_enums_values(self, app):
        """Four rows, named as the four members are valued, no more and no fewer."""
        with app.app_context():
            names = {row.name for row in db.session.query(WithholdingKind).all()}
            assert names == {member.value for member in WithholdingKindEnum}
            assert names == {
                "federal_income", "state_income", "social_security", "medicare",
            }

    def test_each_member_resolves_to_its_own_row(self, app):
        """The cache maps each member to a distinct id whose row carries its value."""
        with app.app_context():
            ids = {
                member: ref_cache.withholding_kind_id(member)
                for member in WithholdingKindEnum
            }
            assert len(set(ids.values())) == len(WithholdingKindEnum)
            for member, kind_id in ids.items():
                assert db.session.get(WithholdingKind, kind_id).name == member.value


class TestTheDomainIsTheDatabases:
    """Each CHECK refuses its value by name; in-domain rows are admitted."""

    def test_a_whole_stub_is_stored_whole(self, app, seed_user):
        """The control: every figure round-trips, and each line takes the stub's profile.

        Without this the refusal cases below could be satisfied by tables that
        refused every row.  ``salary_profile_id`` is never set on the line
        amounts here: the stub's ``line_amounts`` relationship joins over both
        columns of ``fk_pay_stub_line_amounts_pay_stub``, so appending copies
        the stub's profile into each amount's co-located key.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health", "310.00")
            dental = _line(profile, "Dental", "40.00")
            stub_id = _whole_stub(
                profile, {health: Decimal("310.00"), dental: Decimal("40.00")},
            ).id
            db.session.expire_all()

            stored = db.session.get(PayStub, stub_id)
            assert stored.salary_profile_id == profile.id
            assert stored.payday == _PAYDAY
            assert stored.base_pay == _BASE_PAY
            assert stored.use_for_pricing is True
            assert stored.notes is None
            assert stored.version_id == 1
            assert {
                (a.paycheck_line_id, a.amount, a.salary_profile_id)
                for a in stored.line_amounts
            } == {
                (health.id, Decimal("310.00"), profile.id),
                (dental.id, Decimal("40.00"), profile.id),
            }
            assert {
                (w.withholding_kind_id, w.amount) for w in stored.withholdings
            } == {
                (ref_cache.withholding_kind_id(kind), amount)
                for kind, amount in _WITHHOLDINGS.items()
            }
            assert [(o.name, o.amount) for o in stored.one_offs] == [
                ("Retroactive raise", Decimal("120.00")),
            ]

    def test_the_bound_of_each_domain_is_admitted(self, app, seed_user):
        """A one-cent base pay and a ``$0.00`` amount on every child are stored.

        The refusal cases probe one step OUTSIDE each domain; without this, a
        CHECK written one step too tight (``base_pay > 0.01``, ``amount > 0``)
        would pass every one of them.  ``$0.00`` is a real stub figure: the
        developer's federal withholding is ``$0.00``.
        """
        with app.app_context():
            profile = _profile(seed_user)
            line = _line(profile, "Health")
            stub = _stub(profile, base_pay=Decimal("0.01"))
            stub.line_amounts.append(
                _amount(line, Decimal("0.00")),
            )
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.MEDICARE, Decimal("0.00")),
            )
            stub.one_offs.append(_one_off(amount=Decimal("0.00")))
            db.session.commit()
            db.session.expire_all()

            stored = db.session.get(PayStub, stub.id)
            assert stored.base_pay == Decimal("0.01")
            assert [a.amount for a in stored.line_amounts] == [Decimal("0.00")]
            assert [w.amount for w in stored.withholdings] == [Decimal("0.00")]
            assert [o.amount for o in stored.one_offs] == [Decimal("0.00")]

    @pytest.mark.parametrize("case, check_name", [
        ("base_pay_zero", "ck_pay_stubs_positive_base_pay"),
        ("base_pay_negative", "ck_pay_stubs_positive_base_pay"),
        ("line_amount_negative", "ck_pay_stub_line_amounts_nonneg_amount"),
        ("withholding_negative", "ck_pay_stub_withholdings_nonneg_amount"),
        ("one_off_negative", "ck_pay_stub_one_offs_nonneg_amount"),
        ("one_off_name_empty", "ck_pay_stub_one_offs_name_not_blank"),
        ("one_off_name_spaces", "ck_pay_stub_one_offs_name_not_blank"),
    ])
    def test_an_out_of_domain_value_is_refused_by_name(
        self, app, seed_user, case, check_name,
    ):
        """*case* fails *check_name* on flush.

        The refusal must NAME the constraint: a bare integrity error could be
        any of the tables' other constraints, and a CHECK dropped from its table
        would leave the sibling cases green.
        """
        with app.app_context():
            profile = _profile(seed_user)
            line = _line(profile, "Health")
            base_pay = {
                "base_pay_zero": Decimal("0.00"),
                "base_pay_negative": Decimal("-0.01"),
            }.get(case, _BASE_PAY)
            stub = _stub(profile, base_pay=base_pay)
            if case == "line_amount_negative":
                stub.line_amounts.append(
                    _amount(line, Decimal("-0.01")),
                )
            elif case == "withholding_negative":
                stub.withholdings.append(
                    _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("-0.01")),
                )
            elif case == "one_off_negative":
                stub.one_offs.append(_one_off(amount=Decimal("-0.01")))
            elif case == "one_off_name_empty":
                stub.one_offs.append(_one_off(name=""))
            elif case == "one_off_name_spaces":
                stub.one_offs.append(_one_off(name="   "))

            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert check_name in _refused(excinfo)

    def test_every_child_column_is_required(self, app):
        """Only the year-to-date figures and the stub's ``notes`` admit NULL.

        The ruling's own words for why (round 4): "Every column is required, so
        a row that is two things at once or a duplicate can't exist."  The one
        exception in each child table is its year-to-date figure, and on the
        stub its year-to-date gross.  The gross's and a tax's are nullable for
        the stubs saved before the two existed and for those alone (step#2637,
        ruling#5249, which requires them on every save); a line's and a
        one-off's for those saved before THEY existed, and for a row of no
        pre-tax kind, of which none is asked (step#7663, ruling#7701).  Read
        from the live catalogue, so a nullable column added later fails here.
        """
        with app.app_context():
            nullable = db.session.execute(sqlalchemy.text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'salary' AND is_nullable = 'YES' "
                "AND table_name IN ('pay_stubs', 'pay_stub_line_amounts', "
                "'pay_stub_withholdings', 'pay_stub_one_offs') "
                "ORDER BY table_name, column_name"
            )).all()
            assert [tuple(row) for row in nullable] == [
                ("pay_stub_line_amounts", "ytd_amount"),
                ("pay_stub_one_offs", "ytd_amount"),
                ("pay_stub_withholdings", "ytd_amount"),
                ("pay_stubs", "notes"),
                ("pay_stubs", "ytd_gross"),
            ]

    def test_the_switch_defaults_on_at_both_tiers(self, app, seed_user):
        """``use_for_pricing`` is on for the ORM constructor AND a raw INSERT.

        The Python-side default serves the constructor only; the
        ``server_default`` is what a writer outside the ORM gets (fork 8a':
        "on when entered").
        """
        with app.app_context():
            profile = _profile(seed_user)
            orm_stub = _stub(profile)
            db.session.flush()
            db.session.execute(sqlalchemy.text(
                "INSERT INTO salary.pay_stubs (salary_profile_id, payday, base_pay) "
                "VALUES (:profile_id, :payday, :base_pay)"
            ), {
                "profile_id": profile.id, "payday": date(2026, 9, 10),
                "base_pay": _BASE_PAY,
            })
            raw = _scalar(
                "SELECT use_for_pricing FROM salary.pay_stubs "
                "WHERE salary_profile_id = :profile_id AND payday = :payday",
                profile_id=profile.id, payday=date(2026, 9, 10),
            )
            assert orm_stub.use_for_pricing is True
            assert raw is True
            db.session.rollback()

    def test_autogenerate_sees_no_drift_on_the_tables(self, app):
        """The migrated tables and the models agree on every column, type, default and key.

        Alembic's own comparison over the test database (migrated, never
        ``create_all``'d), scoped to the five tables this leaf creates and the
        one it adds a key to, with server defaults compared.  A CHECK is outside
        its sight; the next test covers those.
        """
        scoped = {("salary", table) for table in _STUB_TABLES} | {
            ("ref", "withholding_kinds"), ("salary", "paycheck_lines"),
        }
        with app.app_context():
            ctx = MigrationContext.configure(
                connection=db.session.connection(),
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    "include_schemas": True,
                    # Filters BOTH sides, so an older table's drift stays out of
                    # this verdict (the credit_card_params test's reasoning).
                    "include_object": lambda obj, name, type_, *_: (
                        type_ != "table" or (obj.schema, name) in scoped
                    ),
                },
            )
            assert compare_metadata(ctx, db.metadata) == EMPTY_LIST

    def test_the_models_and_the_migration_state_the_same_checks(self, app):
        """Every CHECK's SQL on each model equals the migrations', by name.

        Compared as a MAPPING per table, so a CHECK added on one side and not
        the other is a failure too.  Three revisions state them
        (:func:`~._helpers._stated_checks`).
        """
        with app.app_context():
            for table, model in _MODELS.items():
                model_checks = {
                    c.name: str(c.sqltext)
                    for c in model.__table__.constraints
                    if isinstance(c, sqlalchemy.CheckConstraint)
                }
                assert model_checks == _stated_checks(table), table
