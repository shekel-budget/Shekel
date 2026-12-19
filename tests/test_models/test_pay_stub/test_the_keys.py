"""The keys: one of each child per stub, lines of the stub's own profile only, and the remaining
keys and checks.
"""

from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db

from ._helpers import (
    _PAYDAY,
    _BASE_PAY,
    _profile,
    _line,
    _amount,
    _stub,
    _withholding,
    _one_off,
    _refused,
    _scalar,
)


class TestOneOfEachPerStub:
    """One stub per payday per profile, and each child is unique within its stub."""

    def test_a_second_stub_on_one_payday_is_refused(self, app, seed_user):
        """``uq_pay_stubs_profile_payday``: fork 4, "One stub per payday per job"."""
        with app.app_context():
            profile = _profile(seed_user)
            _stub(profile)
            db.session.commit()
            _stub(profile, base_pay=Decimal("3635.84"))
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "uq_pay_stubs_profile_payday" in _refused(excinfo)

    def test_another_profile_may_hold_a_stub_on_the_same_payday(self, app, seed_user):
        """The control: the key is PER PROFILE, so a second job's stub that day stores."""
        with app.app_context():
            first = _profile(seed_user)
            second = _profile(seed_user, name="Second job")
            _stub(first)
            _stub(second, base_pay=Decimal("500.00"))
            db.session.commit()
            assert _scalar(
                "SELECT COUNT(*) FROM salary.pay_stubs WHERE payday = :payday",
                payday=_PAYDAY,
            ) == 2

    def test_a_stub_names_a_line_once(self, app, seed_user):
        """``uq_pay_stub_line_amounts_stub_line``: one figure per line per stub."""
        with app.app_context():
            profile = _profile(seed_user)
            line = _line(profile, "Health")
            stub = _stub(profile)
            stub.line_amounts.append(
                _amount(line, Decimal("310.00")),
            )
            stub.line_amounts.append(
                _amount(line, Decimal("300.00")),
            )
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "uq_pay_stub_line_amounts_stub_line" in _refused(excinfo)

    def test_a_stub_prints_a_tax_once(self, app, seed_user):
        """``uq_pay_stub_withholdings_stub_kind``: one figure per tax per stub."""
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("84.00")),
            )
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("86.00")),
            )
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "uq_pay_stub_withholdings_stub_kind" in _refused(excinfo)

    def test_a_one_off_name_is_unique_within_its_stub(self, app, seed_user):
        """``uq_pay_stub_one_offs_stub_name``: fork 8b's "stub + name unique"."""
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            stub.one_offs.append(_one_off())
            stub.one_offs.append(_one_off(amount=Decimal("5.00")))
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "uq_pay_stub_one_offs_stub_name" in _refused(excinfo)


class TestAStubNamesOnlyItsOwnProfilesLines:
    """The two composite keys make a cross-profile line amount unstorable."""

    def test_a_line_of_another_profile_is_unstorable(self, app, seed_user):
        """The same owner's SECOND JOB's line cannot be named on the first job's stub.

        Both profiles are the owner's, so every single-column fact is valid; it
        is ``fk_pay_stub_line_amounts_paycheck_line`` over ``(paycheck_line_id,
        salary_profile_id)`` that refuses a line whose profile is not the
        stub's.
        """
        with app.app_context():
            first = _profile(seed_user)
            second = _profile(seed_user, name="Second job")
            second_jobs_line = _line(second, "Health")
            stub = _stub(first)
            stub.line_amounts.append(
                _amount(second_jobs_line, Decimal("310.00")),
            )
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "fk_pay_stub_line_amounts_paycheck_line" in _refused(excinfo)

    def test_a_line_of_another_owner_is_unstorable(self, app, seed_user, second_user):
        """Another owner's line is refused by the same key: the IDOR, made structural."""
        with app.app_context():
            mine = _profile(seed_user)
            theirs = _profile(second_user, name="Theirs")
            their_line = _line(theirs, "Health")
            stub = _stub(mine)
            stub.line_amounts.append(
                _amount(their_line, Decimal("310.00")),
            )
            with pytest.raises(IntegrityError) as excinfo:
                db.session.flush()
            db.session.rollback()
            assert "fk_pay_stub_line_amounts_paycheck_line" in _refused(excinfo)

    def test_a_profile_key_that_disagrees_with_the_stub_is_unstorable(
        self, app, seed_user,
    ):
        """A raw row naming the OTHER profile's line under that profile is refused too.

        This row satisfies the LINE key (the line IS the second profile's and
        the row says so), so only ``fk_pay_stub_line_amounts_pay_stub`` over
        ``(pay_stub_id, salary_profile_id)`` can refuse it: the stub belongs to
        the first profile.  Written in raw SQL because the ORM relationship
        would copy the stub's profile over the value this case needs.
        """
        with app.app_context():
            first = _profile(seed_user)
            second = _profile(seed_user, name="Second job")
            second_jobs_line = _line(second, "Health")
            stub = _stub(first)
            db.session.flush()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "INSERT INTO salary.pay_stub_line_amounts "
                    "(pay_stub_id, paycheck_line_id, salary_profile_id, "
                    "paycheck_line_kind_id, amount) "
                    "VALUES (:stub_id, :line_id, :profile_id, :kind_id, 310.00)"
                ), {
                    "stub_id": stub.id, "line_id": second_jobs_line.id,
                    "profile_id": second.id,
                    "kind_id": second_jobs_line.paycheck_line_kind_id,
                })
            db.session.rollback()
            assert "fk_pay_stub_line_amounts_pay_stub" in _refused(excinfo)


class TestTheRemainingKeysAndChecks:
    """The version CHECK and the two reference keys, each refused by name."""

    def test_a_non_positive_version_is_refused(self, app, seed_user):
        """``ck_pay_stubs_version_id_positive``: a raw INSERT at version 0 is refused."""
        with app.app_context():
            profile = _profile(seed_user)
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "INSERT INTO salary.pay_stubs "
                    "(salary_profile_id, payday, base_pay, version_id) "
                    "VALUES (:profile_id, :payday, :base_pay, 0)"
                ), {
                    "profile_id": profile.id, "payday": _PAYDAY,
                    "base_pay": _BASE_PAY,
                })
            db.session.rollback()
            assert "ck_pay_stubs_version_id_positive" in _refused(excinfo)

    def test_a_tax_kind_a_stub_uses_cannot_be_deleted(self, app, seed_user):
        """``fk_pay_stub_withholdings_withholding_kind_id`` is RESTRICT."""
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            stub.withholdings.append(
                _withholding(WithholdingKindEnum.STATE_INCOME, Decimal("84.00")),
            )
            db.session.commit()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM ref.withholding_kinds WHERE id = :id"
                ), {"id": ref_cache.withholding_kind_id(
                    WithholdingKindEnum.STATE_INCOME,
                )})
            db.session.rollback()
            assert "fk_pay_stub_withholdings_withholding_kind_id" in _refused(excinfo)

    def test_a_line_kind_a_one_off_uses_cannot_be_deleted(self, app, seed_user):
        """``fk_pay_stub_one_offs_paycheck_line_kind_id`` is RESTRICT.

        The one-off is a TAXABLE EARNING and no paycheck line of that kind
        exists here, so the one-off's key is the only one that can refuse.
        """
        with app.app_context():
            profile = _profile(seed_user)
            stub = _stub(profile)
            stub.one_offs.append(_one_off())
            db.session.commit()
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sqlalchemy.text(
                    "DELETE FROM ref.paycheck_line_kinds WHERE id = :id"
                ), {"id": ref_cache.paycheck_line_kind_id(
                    PaycheckLineKindEnum.TAXABLE_EARNING,
                )})
            db.session.rollback()
            assert "fk_pay_stub_one_offs_paycheck_line_kind_id" in _refused(excinfo)
