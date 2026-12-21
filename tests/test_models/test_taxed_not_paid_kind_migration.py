"""Migration ``0def88754ef5`` -- taxed, not paid to you: an amount taxed and never paid is a kind.

Plan step **step#2638** (**ruling#5261**, "A new line kind"; **ruling#5264**,
its name): ``imputed_income`` ("Taxed, not paid to you") joins
``ref.paycheck_line_kinds``.  Every assertion reads the DATABASE for the rows,
both directions are driven through the migration's own shipped callables, and
its claim about itself -- that the downgrade REFUSES, by name, while a line, a
stub line amount or a one-off carries the kind, and leaves them as it found
them -- is graded with each of the three seeded and shown to name it.  The
``47beea2b628a`` test's shape (``test_s11e_pre_fica_kind_migration.py``).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStubOneOff
from tests._test_helpers import (
    add_test_pay_stub,
    load_migration_module,
    make_flat_paycheck_line,
    make_salary_profile,
    run_migration_callable as _run,
)

_M = load_migration_module("0def88754ef5_taxed_not_paid_is_a_line_kind.py")

#: The kinds the tree below this revision holds.
_BELOW = {
    "taxable_earning", "pre_fica_deduction", "pre_tax_deduction", "post_tax_deduction",
    "after_tax_earning",
}

#: A stub's four printed taxes (made-up figures; none is read here).
_TAXES = {
    WithholdingKindEnum.FEDERAL_INCOME: "0.00",
    WithholdingKindEnum.STATE_INCOME: "100.00",
    WithholdingKindEnum.SOCIAL_SECURITY: "150.00",
    WithholdingKindEnum.MEDICARE: "35.00",
}


def _kind_names() -> set[str]:
    """The ref table's row names, read from the database."""
    return {row[0] for row in db.session.execute(text("SELECT name FROM ref.paycheck_line_kinds"))}


def _profile(seed_user):
    """A fresh salary profile, flushed."""
    profile = make_salary_profile(
        seed_user, db.session, name="Day Job", pay=Decimal("3000.00"),
        pay_from=date(2026, 1, 2),
    )
    db.session.flush()
    return profile


class TestTheKindAndItsRoundTrip:
    """Head carries the kind; down removes it; up restores it; the enum matches."""

    def test_head_carries_the_kind_and_the_enum_names_it(self, app):
        """The rows and the enum spell the same six names, the new one among them."""
        with app.app_context():
            assert _kind_names() == _BELOW | {_M.KIND}
            assert {member.value for member in PaycheckLineKindEnum} == _kind_names()
            assert _M.KIND == PaycheckLineKindEnum.IMPUTED_INCOME.value

    def test_down_then_up_restores_the_row_and_the_upgrade_is_idempotent(self, app):
        """With nothing of the kind the downgrade deletes exactly its row; up seeds it once."""
        with app.app_context():
            before = dict(db.session.execute(text(
                "SELECT name, id FROM ref.paycheck_line_kinds"
            )).all())

            _run(_M.downgrade, db.session)
            assert _kind_names() == _BELOW

            _run(_M.upgrade, db.session)
            assert _kind_names() == _BELOW | {_M.KIND}
            after = dict(db.session.execute(text(
                "SELECT name, id FROM ref.paycheck_line_kinds"
            )).all())
            # The five rows below kept their ids (nothing touched them).
            for name in _BELOW:
                assert after[name] == before[name]

            # A second upgrade seeds nothing twice.
            _run(_M.upgrade, db.session)
            assert db.session.execute(text(
                "SELECT count(*) FROM ref.paycheck_line_kinds"
            )).scalar() == len(_BELOW) + 1


class TestTheDowngradeRefusesWhileTheKindIsHeld:
    """Each of the three rows that names a kind stops the downgrade, named, untouched."""

    def _refusal(self) -> str:
        """Run the downgrade, expecting it to refuse; return its message, rows as found."""
        with pytest.raises(RuntimeError) as excinfo:
            _run(_M.downgrade, db.session)
        db.session.rollback()
        assert _kind_names() == _BELOW | {_M.KIND}
        return str(excinfo.value)

    def test_a_payroll_line_of_the_kind_is_named(self, app, seed_user):
        """A Group Life line of the kind stops it, and the refusal names the line and says why."""
        with app.app_context():
            life = make_flat_paycheck_line(
                _profile(seed_user), "Group Life", "5.00", PaycheckLineKindEnum.IMPUTED_INCOME,
            )
            db.session.commit()
            message = self._refusal()
            assert message.startswith("1 row(s) carry the kind 'Taxed, not paid to you'")
            assert f"payroll line {life.id} ('Group Life')" in message
            assert "it would join every deposit it prices" in message
            db.session.expire_all()
            assert life.paycheck_line_kind_id == ref_cache.paycheck_line_kind_id(
                PaycheckLineKindEnum.IMPUTED_INCOME,
            )

    def test_a_stub_line_amount_of_the_kind_is_named(self, app, seed_user):
        """A stub that records a taxable line under the kind stops it, named by payday and line."""
        with app.app_context():
            profile = _profile(seed_user)
            phone = make_flat_paycheck_line(
                profile, "Phone", "60.00", PaycheckLineKindEnum.TAXABLE_EARNING,
            )
            db.session.flush()
            stub = add_test_pay_stub(
                profile, date(2026, 1, 16), "3000.00", _TAXES,
                lines=((phone, "60.00", PaycheckLineKindEnum.IMPUTED_INCOME),),
            )
            db.session.commit()
            amount_id = stub.line_amounts[0].id
            message = self._refusal()
            assert f"pay stub line amount {amount_id} ('2026-01-16 Phone')" in message

    def test_a_stub_one_off_of_the_kind_is_named(self, app, seed_user):
        """A one-off recorded under the kind stops it, named by its stub's payday and its name."""
        with app.app_context():
            profile = _profile(seed_user)
            stub = add_test_pay_stub(profile, date(2026, 1, 16), "3000.00", _TAXES)
            one_off = PayStubOneOff(
                pay_stub_id=stub.id, name="Group Life", amount=Decimal("5.00"),
                paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(
                    PaycheckLineKindEnum.IMPUTED_INCOME,
                ),
            )
            db.session.add(one_off)
            db.session.commit()
            message = self._refusal()
            assert f"pay stub one-off {one_off.id} ('2026-01-16 Group Life')" in message
