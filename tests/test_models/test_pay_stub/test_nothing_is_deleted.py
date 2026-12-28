"""Nothing a stub holds is deleted, a stub is never deleted or moved, and its own fields and lines
stay editable.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app.enums import WithholdingKindEnum
from app.extensions import db
from app.pay_stub_infrastructure import remove_pay_stub_infrastructure
from app.models.pay_stub import PayStub
from app.models.paycheck_line import PaycheckLine
from app.models.salary_profile import SalaryProfile
from tests._test_helpers import refused_by_database_rule

from ._helpers import (
    _STUB_TABLES,
    _profile,
    _line,
    _stub,
    _withholding,
    _whole_stub,
    _refused,
    _scalar,
)


class TestNothingIsDeleted:
    """A stub is a record: what it names and what holds it cannot be deleted."""

    def test_a_line_a_stub_names_cannot_be_deleted(self, app, seed_user):
        """Fork 10: the ORM delete ``delete_line`` issues is refused by the line key."""
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            _whole_stub(profile, {health: Decimal("310.00")})
            db.session.delete(db.session.get(PaycheckLine, health.id))
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "fk_pay_stub_line_amounts_paycheck_line" in _refused(excinfo)
            assert db.session.get(PaycheckLine, health.id) is not None

    def test_a_line_no_stub_names_is_still_deletable(self, app, seed_user):
        """The control, and fork 10's other half.

        "A line that no stub names can still be deleted."
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            dental = _line(profile, "Dental", "40.00")
            _whole_stub(profile, {health: Decimal("310.00")})
            db.session.delete(db.session.get(PaycheckLine, dental.id))
            db.session.commit()
            assert db.session.get(PaycheckLine, dental.id) is None

    def test_a_profile_holding_a_stub_cannot_be_deleted(self, app, seed_user):
        """``fk_pay_stubs_salary_profile_id`` is RESTRICT: the stub outlives nothing.

        The stub here names no line, so the stub's own profile key is the only
        path that can refuse; the control below proves the same delete
        succeeds without the stub.
        """
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("84.00")),
            )
            db.session.commit()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM salary.salary_profiles WHERE id = :id"
                ), {"id": profile.id})
            db.session.rollback()
            assert "fk_pay_stubs_salary_profile_id" in _refused(excinfo)
            assert db.session.get(SalaryProfile, profile.id) is not None

    def test_a_profile_holding_no_stub_still_deletes(self, app, seed_user):
        """The control: the identical raw delete succeeds when no stub holds the profile."""
        with app.app_context():
            profile = _profile(seed_user)
            _line(profile, "Health")
            db.session.commit()
            profile_id = profile.id
            db.session.execute(sqlalchemy.text(
                "DELETE FROM salary.salary_profiles WHERE id = :id"
            ), {"id": profile_id})
            db.session.commit()
            assert _scalar(
                "SELECT COUNT(*) FROM salary.salary_profiles WHERE id = :id",
                id=profile_id,
            ) == 0

    def test_trigger_order_decides_nothing(self, app, seed_user):
        """A profile delete is refused as migrated, and still refused under a CASCADE stub key.

        Ruling **R-CC32**'s principle: a delete's outcome must not depend on
        which path PostgreSQL evaluates first.  As migrated, the stub key's
        RESTRICT refuses (it fires at the first level, so the refusal names
        it; either key's name is accepted because the order is not the
        claim).  Then the stub key is re-made ``CASCADE`` inside this test's
        transaction: the cascaded delete of the stub now meets the trigger
        family's DELETE arm, which fires on a cascaded delete like any other.
        That second guard is what makes the outcome independent of trigger
        order -- this leaf's second review measured the CASCADE key refused in
        both orders with the family in place, and deleting the stub and its
        lines in one of them without it.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            stub_id = _whole_stub(profile, {health: Decimal("310.00")}).id

            savepoint = db.session.begin_nested()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM salary.salary_profiles WHERE id = :id"
                ), {"id": profile.id})
            savepoint.rollback()
            assert (
                "fk_pay_stubs_salary_profile_id" in _refused(excinfo)
                or "fk_pay_stub_line_amounts_paycheck_line" in _refused(excinfo)
            ), _refused(excinfo)

            db.session.execute(sqlalchemy.text(
                "ALTER TABLE salary.pay_stubs "
                "DROP CONSTRAINT fk_pay_stubs_salary_profile_id"
            ))
            db.session.execute(sqlalchemy.text(
                "ALTER TABLE salary.pay_stubs "
                "ADD CONSTRAINT fk_pay_stubs_salary_profile_id "
                "FOREIGN KEY (salary_profile_id) "
                "REFERENCES salary.salary_profiles (id) ON DELETE CASCADE"
            ))
            savepoint = db.session.begin_nested()
            with refused_by_database_rule("DELETE rejected"):
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM salary.salary_profiles WHERE id = :id"
                ), {"id": profile.id})
            savepoint.rollback()
            assert db.session.get(PayStub, stub_id) is not None
            assert _scalar(
                "SELECT COUNT(*) FROM salary.pay_stub_line_amounts "
                "WHERE pay_stub_id = :id",
                id=stub_id,
            ) == 1
            db.session.rollback()

    def test_an_owner_holding_a_stub_cannot_be_deleted(self, app, seed_user):
        """The profile key's RESTRICT reaches the owner through the profile's own cascade.

        No door deletes a user; this states what one would meet.  The control
        below proves the same delete succeeds when no stub holds the profile.
        """
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("84.00")),
            )
            db.session.commit()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM auth.users WHERE id = :id"
                ), {"id": seed_user["user"].id})
            db.session.rollback()
            assert "fk_pay_stubs_salary_profile_id" in _refused(excinfo)

    def test_an_owner_holding_no_stub_still_deletes(self, app, seed_user):
        """The control: the identical user delete succeeds with a profile and no stub."""
        with app.app_context():
            _profile(seed_user)
            db.session.commit()
            user_id = seed_user["user"].id
            db.session.execute(sqlalchemy.text(
                "DELETE FROM auth.users WHERE id = :id"
            ), {"id": user_id})
            db.session.commit()
            assert _scalar(
                "SELECT COUNT(*) FROM auth.users WHERE id = :id", id=user_id,
            ) == 0


class TestAStubIsNeverDeletedOrMoved:
    """Rulings R-SAL44 and R-SAL46: the family refuses every routine writer, not only the doors."""

    def test_a_stub_cannot_be_deleted(self, app, seed_user):
        """A raw DELETE and the ORM's delete are both refused; every line survives."""
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            stub_id = _whole_stub(profile, {health: Decimal("310.00")}).id

            with refused_by_database_rule("DELETE rejected"):
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM salary.pay_stubs WHERE id = :id"
                ), {"id": stub_id})
            db.session.rollback()

            db.session.delete(db.session.get(PayStub, stub_id))
            with refused_by_database_rule("DELETE rejected"):
                db.session.flush()
            db.session.rollback()

            assert db.session.get(PayStub, stub_id) is not None
            for table, rows in (
                ("pay_stub_line_amounts", 1),
                ("pay_stub_withholdings", 4),
                ("pay_stub_one_offs", 1),
            ):
                assert _scalar(
                    f"SELECT COUNT(*) FROM salary.{table} WHERE pay_stub_id = :id",
                    id=stub_id,
                ) == rows, table

    def test_a_stub_cannot_move_to_another_profile(self, app, seed_user, second_user):
        """A stub holding only taxes cannot be re-pointed at another owner's profile.

        Such a stub has no line amount, so neither composite key anchors it;
        this leaf's adversarial review moved one with a plain ``UPDATE`` before
        the trigger existed.  The move arm is what refuses it now.
        """
        with app.app_context():
            mine = _profile(seed_user)
            theirs = _profile(second_user, name="Theirs")
            stub = _stub(mine)
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("84.00")),
            )
            db.session.commit()
            with refused_by_database_rule("moving it to"):
                db.session.execute(sqlalchemy.text(
                    "UPDATE salary.pay_stubs SET salary_profile_id = :theirs "
                    "WHERE id = :id"
                ), {"theirs": theirs.id, "id": stub.id})
            db.session.rollback()
            assert _scalar(
                "SELECT salary_profile_id FROM salary.pay_stubs WHERE id = :id",
                id=stub.id,
            ) == mine.id

    def test_a_stubs_own_fields_stay_editable(self, app, seed_user):
        """The control: payday, base pay, the switch and notes all edit, and the version bumps.

        An ``UPDATE`` that names ``salary_profile_id`` without changing it is
        not a move either, which the move arm's ``WHEN`` clause admits.
        """
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            db.session.commit()
            stub.payday = date(2026, 9, 10)
            stub.base_pay = Decimal("3676.70")
            stub.use_for_pricing = False
            stub.notes = "Transcribed from the 09-10 stub"
            db.session.commit()
            db.session.execute(sqlalchemy.text(
                "UPDATE salary.pay_stubs SET salary_profile_id = salary_profile_id "
                "WHERE id = :id"
            ), {"id": stub.id})
            db.session.commit()
            db.session.expire_all()

            stored = db.session.get(PayStub, stub.id)
            assert (stored.payday, stored.base_pay) == (
                date(2026, 9, 10), Decimal("3676.70"),
            )
            assert stored.use_for_pricing is False
            assert stored.notes == "Transcribed from the 09-10 stub"
            assert stored.version_id == 2

    @pytest.mark.parametrize("table", _STUB_TABLES)
    def test_a_truncate_is_refused_by_the_tables_own_arm(self, app, table):
        """``TRUNCATE`` fires no row trigger and writes no audit row, so it is refused.

        Ruling **R-SAL46** puts an arm on all four tables, and each case must
        be refused by ITS TABLE'S arm -- the message names the table -- or a
        sibling's arm answering for a missing one would pass (this leaf's
        second review measured exactly that).  A child is truncated ``ONLY``.
        ``pay_stubs`` cannot be: its children's keys stop a bare truncate
        before any trigger fires, so it is truncated ``CASCADE`` with the three
        child arms dropped inside this test's transaction, which leaves its
        own arm the only one that can refuse.
        """
        with app.app_context():
            if table == "pay_stubs":
                for child in _STUB_TABLES[1:]:
                    db.session.execute(sqlalchemy.text(
                        f"DROP TRIGGER refuse_pay_stub_truncate ON salary.{child}"
                    ))
                statement = "TRUNCATE salary.pay_stubs CASCADE"
            else:
                statement = f"TRUNCATE ONLY salary.{table}"
            with refused_by_database_rule(
                rf"salary\.{table} holds transcribed pay stubs; TRUNCATE rejected",
            ):
                db.session.execute(sqlalchemy.text(statement))
            db.session.rollback()

    def test_under_a_lift_a_stub_takes_its_lines_with_it(self, app, seed_user):
        """The child stub keys CASCADE: once the guard is lifted, the parts go with the stub.

        No door deletes a stub and the trigger family refuses it.  This is the
        path a future migration that truly must remove a stub takes --
        :func:`remove_pay_stub_infrastructure` first -- and it shows no line
        of that stub outlives it.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            stub_id = _whole_stub(profile, {health: Decimal("310.00")}).id
            remove_pay_stub_infrastructure(
                lambda statement: db.session.execute(sqlalchemy.text(statement))
            )
            db.session.execute(sqlalchemy.text(
                "DELETE FROM salary.pay_stubs WHERE id = :id"
            ), {"id": stub_id})
            for table in _STUB_TABLES[1:]:
                assert _scalar(
                    f"SELECT COUNT(*) FROM salary.{table} WHERE pay_stub_id = :id",
                    id=stub_id,
                ) == 0, table
            db.session.rollback()


class TestAStubIsEditedLineByLine:
    """What the entry door (S11-b) relies on to edit a stub one line at a time."""

    def test_removing_a_line_from_its_stub_deletes_it(self, app, seed_user):
        """Each collection is ``delete-orphan``: a removed line leaves its table.

        Without it, removing a line from its stub would try to clear the line's
        NOT NULL stub key rather than delete the row.
        """
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            stub = _whole_stub(profile, {health: Decimal("310.00")})
            stub.line_amounts.remove(stub.line_amounts[0])
            stub.withholdings.remove(stub.withholdings[0])
            stub.one_offs.remove(stub.one_offs[0])
            db.session.commit()
            for table, rows in (
                ("pay_stub_line_amounts", 0),
                ("pay_stub_withholdings", 3),
                ("pay_stub_one_offs", 0),
            ):
                assert _scalar(
                    f"SELECT COUNT(*) FROM salary.{table} WHERE pay_stub_id = :id",
                    id=stub.id,
                ) == rows, table
