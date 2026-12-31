"""What a tax return was estimated to come to is kept beside its payment (step#7648, task#7778).

Revision ``a3f6c8e1d527`` adds the table, empty.  On this test's own clone: what the table refuses,
that each change to it is in the audit log, that the way down refuses while an estimate is held,
and that with none held the way down and back up leaves the same table, audited.
"""

from datetime import date

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.tax_return_estimate import TaxReturnEstimate
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._settle_days import undo_payment
from tests._tax_returns import FEDERAL, FEDERAL_2026, row_of, tax_return_item, years_of_pay
from tests._test_helpers import (
    constraint_name_from,
    freeze_today,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "a3f6c8e1d527_the_estimate_is_kept_beside_a_tax_payment.py",
)

#: The table's columns, constraints and triggers, by where PostgreSQL lists each.
_PARTS = """
SELECT column_name || ' ' || data_type || ' ' || is_nullable FROM information_schema.columns
 WHERE table_schema = 'budget' AND table_name = 'tax_return_estimates'
UNION ALL
SELECT conname || ' ' || pg_get_constraintdef(oid) FROM pg_constraint
 WHERE conrelid = to_regclass('budget.tax_return_estimates')
UNION ALL
SELECT tgname::text FROM pg_trigger
 WHERE tgrelid = to_regclass('budget.tax_return_estimates') AND NOT tgisinternal
"""

_LOGGED = """
SELECT operation FROM system.audit_log WHERE table_name = 'tax_return_estimates' ORDER BY id
"""


def _parts():
    """What the database holds of the table now, in no order."""
    return sorted(db.session.scalars(sa.text(_PARTS)))


@pytest.fixture(name="refund")
def _refund(monkeypatch, seed_user):
    """2026's federal refund of $130.06, received on 2027-03-15, today."""
    freeze_today(monkeypatch, date(2027, 3, 15))
    years_of_pay(seed_user, saved=40)
    row = row_of(tax_return_item(seed_user, FEDERAL, date(2027, 3, 15)))
    paid(row)
    db.session.commit()
    return row


def test_a_payment_holds_one(refund):
    """A second estimate of one payment is refused, and so is one that is no number."""
    held = db.session.query(TaxReturnEstimate).one()
    assert (held.share.transaction_id, held.refund) == (refund.id, FEDERAL_2026)

    with pytest.raises(IntegrityError) as refused:
        db.session.execute(sa.text(
            "INSERT INTO budget.tax_return_estimates (share_id, refund) VALUES (:share, 1.00)"
        ), {"share": held.share_id})
    db.session.rollback()
    assert constraint_name_from(refused.value) == "uq_tax_return_estimates_share"

    with pytest.raises(IntegrityError) as refused:
        db.session.execute(sa.text("UPDATE budget.tax_return_estimates SET refund = 'NaN'"))
    db.session.rollback()
    assert constraint_name_from(refused.value) == "ck_tax_return_estimates_refund_is_a_number"


def test_each_change_is_in_the_audit_log(refund):
    """Kept with the payment, and gone with it when the payment is undone."""
    assert db.session.scalars(sa.text(_LOGGED)).all() == ["INSERT"]

    undo_payment(refund)

    assert db.session.query(TaxReturnEstimate).count() == 0
    assert db.session.scalars(sa.text(_LOGGED)).all() == ["INSERT", "DELETE"]


def test_the_way_down_refuses_while_one_is_held(refund):
    """It names the payment and its day, and the estimate is still there."""
    with pytest.raises(RuntimeError, match=r"1 payment.*Federal refund on 2027-03-15"):
        run_migration_callable(_MIGRATION.downgrade, db.session)
    db.session.rollback()

    assert db.session.query(TaxReturnEstimate.refund).scalar() == FEDERAL_2026
    assert refund.is_deleted is False


def test_with_none_held_the_table_goes_and_comes_back_the_same():
    """Its columns, its constraints and its audit trigger, then nothing, then the same."""
    every_part = _parts()
    assert "audit_tax_return_estimates" in every_part

    run_migration_callable(_MIGRATION.downgrade, db.session)
    assert _parts() == EMPTY_LIST

    run_migration_callable(_MIGRATION.upgrade, db.session)
    assert _parts() == every_part
