"""The stub's year-to-date column (step#2637, task#5252): its CHECKs, and its migration both ways.

Migration ``59ed0a8d3ea0`` adds ``salary.pay_stubs.ytd_gross`` and
``salary.pay_stub_withholdings.ytd_amount``, each nullable for the stubs saved
before it, each with one CHECK: never below the row's own figure, which the
year to date includes.

* :class:`TestTheChecks` -- each CHECK refuses one cent below its bound by
  name, and admits the bound itself and ``NULL``.
* :class:`TestTheRoundTrip` -- the downgrade drops both columns and both
  CHECKs and keeps the stub; the upgrade restores each as the chain made it.
  The downgrade refuses while any stub records a figure, before sending any
  write, whichever table holds it.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.enums import WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from tests._empty import EMPTY_LIST

from ._helpers import (
    _BASE_PAY,
    _YTD_MIGRATION,
    _profile,
    _refused,
    _run,
    _scalar,
    _statements_sent,
    _stub,
    _withholding,
    _writes,
)

#: Each new column beside its table, and the CHECK that bounds it.
_COLUMNS = {
    ("pay_stubs", "ytd_gross"): "ck_pay_stubs_ytd_gross_covers_base_pay",
    ("pay_stub_withholdings", "ytd_amount"): "ck_pay_stub_withholdings_ytd_covers_amount",
}

#: The Medicare row every case writes, and its figure.
_MEDICARE = Decimal("45.53")


def _catalogue():
    """``{(table, column): (is_nullable, CHECK definition)}`` as PostgreSQL reads them.

    A column that does not exist reads ``None`` for both halves; a CHECK
    that does not exist reads ``None`` for its own.
    """
    found = {}
    for (table, column), check in _COLUMNS.items():
        nullable = _scalar(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_schema = 'salary' AND table_name = :table "
            "AND column_name = :column",
            table=table, column=column,
        )
        definition = _scalar(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name",
            name=check,
        )
        found[(table, column)] = (nullable, definition)
    return found


def _stub_with_medicare(profile, *, ytd_gross=None, ytd_amount=None):
    """A flushed stub of *profile* holding one Medicare row, with the named year to date."""
    stub = _stub(profile)
    stub.ytd_gross = ytd_gross
    medicare = _withholding(WithholdingKindEnum.MEDICARE, _MEDICARE)
    medicare.ytd_amount = ytd_amount
    stub.withholdings.append(medicare)
    db.session.flush()
    return stub


class TestTheChecks:
    """Each CHECK refuses one cent below its bound, by name, and admits the rest."""

    def test_the_bound_and_null_are_admitted(self, app, seed_user):
        """A year to date EQUAL to the row's own figure is stored, and so is none.

        The bound is the first paycheck of a year, whose year to date is its
        own figure.  Without this, a CHECK written one step too tight
        (``ytd_gross > base_pay``) would pass every refusal case below.
        ``NULL`` is a stub saved before the column existed.
        """
        with app.app_context():
            profile = _profile(seed_user)
            first = _stub_with_medicare(
                profile, ytd_gross=_BASE_PAY, ytd_amount=_MEDICARE,
            )
            db.session.commit()
            db.session.expire_all()

            stored = db.session.get(PayStub, first.id)
            assert stored.ytd_gross == _BASE_PAY
            assert [w.ytd_amount for w in stored.withholdings] == [_MEDICARE]

            stored.ytd_gross = None
            stored.withholdings[0].ytd_amount = None
            db.session.commit()
            db.session.expire_all()
            stored = db.session.get(PayStub, first.id)
            assert stored.ytd_gross is None
            assert [w.ytd_amount for w in stored.withholdings] == [None]

    @pytest.mark.parametrize("case, check_name", [
        ("gross", "ck_pay_stubs_ytd_gross_covers_base_pay"),
        ("tax", "ck_pay_stub_withholdings_ytd_covers_amount"),
    ])
    def test_a_cent_below_the_rows_own_figure_is_refused_by_name(
        self, app, seed_user, case, check_name,
    ):
        """A year to date one cent below the figure it includes fails *check_name*.

        The refusal must NAME the constraint: a bare integrity error could be
        any of the tables' other constraints.  Below the gross's bound is
        ``$3,631.69`` against a base pay of ``$3,631.70``; below the tax's,
        ``$45.52`` against a Medicare figure of ``$45.53``.
        """
        cent = Decimal("0.01")
        with app.app_context():
            profile = _profile(seed_user)
            with pytest.raises(IntegrityError) as excinfo:
                if case == "gross":
                    _stub_with_medicare(profile, ytd_gross=_BASE_PAY - cent)
                else:
                    _stub_with_medicare(profile, ytd_amount=_MEDICARE - cent)
            db.session.rollback()
            assert check_name in _refused(excinfo)


class TestTheRoundTrip:
    """``59ed0a8d3ea0``'s two steps, driven over this test's own clone."""

    def test_down_drops_both_columns_and_up_restores_them(self, app, seed_user):
        """Down: both columns and CHECKs gone, the stub kept.  Up: each back as the chain made it.

        The stub holds no year-to-date figure, so the downgrade has nothing to
        refuse; after the upgrade it reads ``NULL`` in both columns, as a stub
        saved before the column does.  Each CHECK is compared by definition,
        not by name, against the one the template's chain installed.
        """
        with app.app_context():
            installed = _catalogue()
            assert installed == {
                ("pay_stubs", "ytd_gross"): (
                    "YES", "CHECK ((ytd_gross >= base_pay))",
                ),
                ("pay_stub_withholdings", "ytd_amount"): (
                    "YES", "CHECK ((ytd_amount >= amount))",
                ),
            }
            stub_id = _stub_with_medicare(_profile(seed_user)).id
            db.session.commit()

            _run(_YTD_MIGRATION.downgrade)
            db.session.commit()
            assert set(_catalogue().values()) == {(None, None)}
            assert _scalar(
                "SELECT COUNT(*) FROM salary.pay_stub_withholdings WHERE pay_stub_id = :id",
                id=stub_id,
            ) == 1

            _run(_YTD_MIGRATION.upgrade)
            db.session.commit()
            assert _catalogue() == installed
            assert _scalar(
                "SELECT ytd_gross FROM salary.pay_stubs WHERE id = :id", id=stub_id,
            ) is None
            assert _scalar(
                "SELECT ytd_amount FROM salary.pay_stub_withholdings "
                "WHERE pay_stub_id = :id",
                id=stub_id,
            ) is None

    @pytest.mark.parametrize("held_on", ["gross", "tax"])
    def test_the_downgrade_refuses_while_a_figure_is_recorded(
        self, app, seed_user, held_on,
    ):
        """One stub recording a figure in either table stops the downgrade, naming the count.

        The downgrade would destroy what the owner typed.  The refusal comes
        before any DDL, read off the connection -- it sends nothing but a
        ``SELECT`` -- since the rollback after it would restore a dropped
        column either way.  The stub holding only a tax's figure, its
        year-to-date gross ``NULL``, is the case the count's second arm
        exists for.
        """
        with app.app_context():
            profile = _profile(seed_user)
            if held_on == "gross":
                _stub_with_medicare(profile, ytd_gross=Decimal("21790.20"))
            else:
                _stub_with_medicare(profile, ytd_amount=Decimal("273.18"))
            db.session.commit()
            before = _catalogue()
            with _statements_sent() as sent, pytest.raises(
                RuntimeError, match=r"^1 pay stub\(s\) record year-to-date figures",
            ):
                _run(_YTD_MIGRATION.downgrade)
            db.session.rollback()
            assert _writes(sent) == EMPTY_LIST
            assert _catalogue() == before

    def test_the_revision_hangs_off_the_head_it_was_written_against(self):
        """``59ed0a8d3ea0`` revises ``a7c4e9b2d6f1``, the last of step#1033's card migrations.

        It was written against ``e7b4a91d05c2``.  Step#2682 landed in dev a
        revision off that parent first (``d1d2e5807413``, its NC-4 columns),
        then step#1033 five off ``d1d2e5807413``, so each merge of dev
        re-pointed this one past them and the chain keeps one head.
        """
        assert _YTD_MIGRATION.revision == "59ed0a8d3ea0"
        assert _YTD_MIGRATION.down_revision == "a7c4e9b2d6f1"
