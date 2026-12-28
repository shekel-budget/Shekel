"""A stub line records the kind it is printed under, and the migration that added the kind
round-trips.
"""

from decimal import Decimal
from unittest.mock import patch

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub, PayStubLineAmount
from app.models.paycheck_line import PaycheckLine
from tests._empty import EMPTY_LIST

from ._helpers import (
    _KIND_MIGRATION,
    _profile,
    _line,
    _stub,
    _whole_stub,
    _refused,
    _scalar,
    _statements_sent,
    _writes,
    _run,
    _kind_column,
)


class TestAStubLineRecordsItsOwnKind:
    """Ruling R-SAL58: a stub line keeps the kind the stub prints it under.

    The line's kind is the app's plan and stays editable; the stub's is what
    the document printed.  The figures are made up.
    """

    def test_a_stub_line_may_record_a_kind_its_line_does_not_have(self, app, seed_user):
        """A pre-tax line printed under post-tax deductions is stored as printed."""
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health", "200.00")
            stub = _stub(profile)
            post_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.POST_TAX_DEDUCTION)
            stub.line_amounts.append(PayStubLineAmount(
                paycheck_line_id=health.id, paycheck_line_kind_id=post_tax,
                amount=Decimal("200.00"),
            ))
            db.session.commit()
            db.session.expire_all()

            assert [
                a.paycheck_line_kind_id for a in db.session.get(PayStub, stub.id).line_amounts
            ] == [post_tax]
            assert db.session.get(PaycheckLine, health.id).paycheck_line_kind_id == (
                ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.PRE_TAX_DEDUCTION)
            )

    def test_re_kinding_a_line_a_stub_names_moves_nothing_on_the_stub(self, app, seed_user):
        """Finding SAL-567 at the table: the line's kind changes, the stub's stays as printed.

        A raw ``UPDATE`` -- a writer no door sees -- goes through, because
        nothing refuses it: R-SAL58's "A line's kind stays editable, stub or
        not".  The stub line keeps the kind it was entered under.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health", "200.00")
            stub_id = _whole_stub(profile, {health: Decimal("200.00")}).id
            pre_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.PRE_TAX_DEDUCTION)
            post_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.POST_TAX_DEDUCTION)

            db.session.execute(sqlalchemy.text(
                "UPDATE salary.paycheck_lines SET paycheck_line_kind_id = :kind "
                "WHERE id = :id"
            ), {"kind": post_tax, "id": health.id})
            db.session.commit()

            assert _scalar(
                "SELECT paycheck_line_kind_id FROM salary.paycheck_lines WHERE id = :id",
                id=health.id,
            ) == post_tax
            assert _scalar(
                "SELECT paycheck_line_kind_id FROM salary.pay_stub_line_amounts "
                "WHERE pay_stub_id = :id",
                id=stub_id,
            ) == pre_tax

    def test_a_kind_the_catalogue_does_not_hold_is_refused_by_name(self, app, seed_user):
        """``fk_pay_stub_line_amounts_paycheck_line_kind_id`` refuses an unknown kind."""
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            unknown = _scalar("SELECT MAX(id) + 1 FROM ref.paycheck_line_kinds")
            stub = _stub(profile)
            stub.line_amounts.append(PayStubLineAmount(
                paycheck_line_id=health.id, paycheck_line_kind_id=unknown,
                amount=Decimal("310.00"),
            ))
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "fk_pay_stub_line_amounts_paycheck_line_kind_id" in _refused(excinfo)

    def test_a_kind_a_stub_line_records_cannot_be_deleted(self, app, seed_user):
        """The kind key is RESTRICT, like the one-off's.

        The stub line records an AFTER-TAX EARNING, its line is pre-tax and no
        other row here is of that kind, so the stub line's key is the only one
        that can refuse.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            after_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.AFTER_TAX_EARNING)
            stub = _stub(profile)
            stub.line_amounts.append(PayStubLineAmount(
                paycheck_line_id=health.id, paycheck_line_kind_id=after_tax,
                amount=Decimal("310.00"),
            ))
            db.session.commit()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM ref.paycheck_line_kinds WHERE id = :id"
                ), {"id": after_tax})
            db.session.rollback()
            assert "fk_pay_stub_line_amounts_paycheck_line_kind_id" in _refused(excinfo)


class TestTheKindMigrationRoundTrips:
    """``9b64df71cc34`` (ruling R-SAL58): the stub line's own kind, filled from its line.

    Driven over this test's own clone.  While the revision is stepped down the
    model is AHEAD of the table, so every write in that window is raw SQL.  The
    figures are made up.
    """

    def test_the_upgrade_fills_each_stub_lines_kind_from_the_line_it_names(
        self, app, seed_user,
    ):
        """Down: column and key gone.  Up: both back, required, each row its line's kind.

        The row written while stepped down has no kind at all, so only the
        upgrade's fill can give it one; the two lines are of two different
        kinds, so a fill that wrote one constant would fail one of them.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health", "200.00")
            roth = _line(profile, "Roth", "100.00", kind=PaycheckLineKindEnum.POST_TAX_DEDUCTION)
            stub_id = _whole_stub(profile, {health: Decimal("200.00")}).id
            assert _kind_column() == ("NO", True)

            _run(_KIND_MIGRATION.downgrade)
            db.session.commit()
            assert _kind_column() == (None, False)
            db.session.execute(sqlalchemy.text(
                "INSERT INTO salary.pay_stub_line_amounts "
                "(pay_stub_id, paycheck_line_id, salary_profile_id, amount) "
                "VALUES (:stub_id, :line_id, :profile_id, 100.00)"
            ), {"stub_id": stub_id, "line_id": roth.id, "profile_id": profile.id})
            db.session.commit()

            _run(_KIND_MIGRATION.upgrade)
            db.session.commit()
            assert _kind_column() == ("NO", True)
            filled = dict(db.session.execute(sqlalchemy.text(
                "SELECT paycheck_line_id, paycheck_line_kind_id "
                "FROM salary.pay_stub_line_amounts WHERE pay_stub_id = :id"
            ), {"id": stub_id}).all())
            assert filled == {
                health.id: ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.PRE_TAX_DEDUCTION),
                roth.id: ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.POST_TAX_DEDUCTION),
            }

    def test_the_upgrade_refuses_to_require_a_kind_the_fill_left_empty(
        self, app, seed_user,
    ):
        """The database rules' zero-NULL check, forced to fire: a fill that writes nothing.

        No database this chain builds can reach it (the upgrade's docstring
        argues why), so the fill is replaced by a statement that writes
        nothing, leaving the row written while stepped down without a kind.
        The upgrade must then refuse, naming the row, before the column is
        required.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health", "200.00")
            stub_id = _whole_stub(profile, {health: Decimal("200.00")}).id
            _run(_KIND_MIGRATION.downgrade)
            db.session.commit()
            with patch.object(_KIND_MIGRATION, "_BACKFILL_SQL", "SELECT 1"), pytest.raises(
                RuntimeError,
                match=r"1 pay stub line\(s\) were left without a kind by the fill",
            ) as refused:
                _run(_KIND_MIGRATION.upgrade)
            db.session.rollback()
            assert f"{stub_id}, {health.id})" in str(refused.value)

    def test_the_downgrade_refuses_while_a_stub_line_records_its_own_kind(
        self, app, seed_user,
    ):
        """The one lossy case: the older schema would re-kind the row to its line's.

        It raises naming the count having SENT no statement but a ``SELECT``
        -- read off the connection, since the rollback after it would undo a
        ``DROP`` either way -- and the column, its key and the row's own kind
        are all still there afterwards.  The control is the previous test, whose
        downgrade over a stub whose kinds agree succeeds.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health", "200.00")
            post_tax = ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.POST_TAX_DEDUCTION)
            stub = _stub(profile)
            stub.line_amounts.append(PayStubLineAmount(
                paycheck_line_id=health.id, paycheck_line_kind_id=post_tax,
                amount=Decimal("200.00"),
            ))
            db.session.commit()

            with _statements_sent() as sent, pytest.raises(
                RuntimeError, match=r"1 pay stub line\(s\) record a kind their paycheck line",
            ):
                _run(_KIND_MIGRATION.downgrade)
            db.session.rollback()
            assert _writes(sent) == EMPTY_LIST
            assert _kind_column() == ("NO", True)
            assert _scalar(
                "SELECT paycheck_line_kind_id FROM salary.pay_stub_line_amounts "
                "WHERE pay_stub_id = :id",
                id=stub.id,
            ) == post_tax
