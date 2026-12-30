"""A stub's pre-tax deductions' year to date (step#7663): the two CHECKs, and the migration.

Migration ``3c7f0e5b91ad`` adds ``ytd_amount`` to
``salary.pay_stub_line_amounts`` and to ``salary.pay_stub_one_offs``, each
nullable for the rows saved before it and for a row of no pre-tax kind, and
each with one CHECK: never below the row's own figure, which the year to date
includes.  ``test_the_year_to_date_column.py`` grades the gross's and the
taxes', which came first.

* :class:`TestTheChecks` -- each CHECK refuses one cent below its bound by
  name, and admits the bound itself, ``NULL``, and a year to date beside a
  figure of ``$0.00``.
* :class:`TestTheRoundTrip` -- the downgrade drops both columns and both
  CHECKs and keeps the rows; the upgrade restores each as the chain made it.
  The downgrade refuses while any stub records one, before sending any write,
  whichever table holds it.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.pay_stub import PayStub
from tests._empty import EMPTY_LIST

from ._helpers import (
    _DEDUCTIONS_YTD_MIGRATION,
    _amount,
    _line,
    _one_off,
    _profile,
    _refused,
    _run,
    _scalar,
    _statements_sent,
    _stub,
    _writes,
)

#: Each table's new CHECK.
_CHECK_OF = {
    "pay_stub_line_amounts": "ck_pay_stub_line_amounts_ytd_covers_amount",
    "pay_stub_one_offs": "ck_pay_stub_one_offs_ytd_covers_amount",
}

#: The two rows every case writes: a pre-tax line's figure and a one-off's.
_HEALTH = Decimal("310.00")
_RETRO = Decimal("120.00")


def _catalogue():
    """``{table: (is_nullable, CHECK definition)}`` of each ``ytd_amount``, as PostgreSQL reads it.

    A column that does not exist reads ``None``, and so does a CHECK.
    """
    return {
        table: (
            _scalar(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'salary' AND table_name = :table "
                "AND column_name = 'ytd_amount'",
                table=table,
            ),
            _scalar(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name",
                name=check,
            ),
        )
        for table, check in _CHECK_OF.items()
    }


def _stub_with_both(profile, *, line_ytd=None, one_off_ytd=None, line_amount=_HEALTH):
    """A flushed stub of *profile*: one line row and one one-off, with the named year to date."""
    stub = _stub(profile)
    health = _amount(_line(profile, "Health"), line_amount)
    health.ytd_amount = line_ytd
    stub.line_amounts.append(health)
    retro = _one_off(amount=_RETRO)
    retro.ytd_amount = one_off_ytd
    stub.one_offs.append(retro)
    db.session.flush()
    return stub


def _stored(stub_id):
    """The stub's ``(line's year to date, one-off's year to date)``, freshly read."""
    db.session.expire_all()
    stub = db.session.get(PayStub, stub_id)
    return stub.line_amounts[0].ytd_amount, stub.one_offs[0].ytd_amount


class TestTheChecks:
    """Each CHECK refuses one cent below its bound, by name, and admits the rest."""

    @pytest.mark.parametrize("ytds", [(_HEALTH, _RETRO), (None, None)])
    def test_the_bound_and_null_are_admitted(self, app, seed_user, ytds):
        """A year to date EQUAL to the row's own figure is stored, and so is none.

        The bound is the year's first paycheck, whose year to date is its own
        figure: a CHECK one step too tight (``ytd_amount > amount``) would
        pass every refusal below.
        """
        with app.app_context():
            stub = _stub_with_both(
                _profile(seed_user), line_ytd=ytds[0], one_off_ytd=ytds[1],
            )
            db.session.commit()
            assert _stored(stub.id) == ytds

    def test_a_deduction_not_taken_this_paycheck_keeps_its_year_to_date(self, app, seed_user):
        """``$0.00`` this paycheck beside ``$5,270.00`` for the year (17 x 310.00): stored."""
        with app.app_context():
            stub = _stub_with_both(
                _profile(seed_user), line_amount=Decimal("0.00"), line_ytd=Decimal("5270.00"),
            )
            db.session.commit()
            assert _stored(stub.id) == (Decimal("5270.00"), None)

    @pytest.mark.parametrize("figures, table", [
        ({"line_ytd": Decimal("309.99")}, "pay_stub_line_amounts"),
        ({"one_off_ytd": Decimal("119.99")}, "pay_stub_one_offs"),
    ])
    def test_a_cent_below_the_rows_own_figure_is_refused_by_name(
        self, app, seed_user, figures, table,
    ):
        """``$309.99`` against a line's ``$310.00``; ``$119.99`` against a one-off's ``$120``."""
        with app.app_context():
            profile = _profile(seed_user)
            with pytest.raises(IntegrityError) as excinfo:
                _stub_with_both(profile, **figures)
            db.session.rollback()
            assert _CHECK_OF[table] in _refused(excinfo)


class TestTheRoundTrip:
    """``3c7f0e5b91ad``'s two steps, driven over this test's own clone."""

    def test_down_drops_both_columns_and_up_restores_them(self, app, seed_user):
        """Down: both columns and CHECKs gone, the rows kept.  Up: each back as the chain made it.

        The stub holds neither figure, so the downgrade has nothing to
        refuse; after the upgrade both read ``NULL``, as a stub saved before
        the columns does.  Each CHECK is compared by definition, not by name.
        """
        with app.app_context():
            installed = _catalogue()
            assert installed == {
                table: ("YES", "CHECK ((ytd_amount >= amount))") for table in _CHECK_OF
            }
            stub_id = _stub_with_both(_profile(seed_user)).id
            db.session.commit()

            _run(_DEDUCTIONS_YTD_MIGRATION.downgrade)
            db.session.commit()
            assert _catalogue() == {table: (None, None) for table in _CHECK_OF}
            assert [
                _scalar("SELECT amount FROM salary.pay_stub_line_amounts"),
                _scalar("SELECT amount FROM salary.pay_stub_one_offs"),
            ] == [_HEALTH, _RETRO]

            _run(_DEDUCTIONS_YTD_MIGRATION.upgrade)
            db.session.commit()
            assert _catalogue() == installed
            assert _stored(stub_id) == (None, None)

    @pytest.mark.parametrize("figures", [
        {"line_ytd": Decimal("2170.00")}, {"one_off_ytd": Decimal("120.00")},
    ])
    def test_the_downgrade_refuses_while_a_figure_is_recorded(self, app, seed_user, figures):
        """One stub recording one in either table stops the downgrade, naming the count.

        Dropping the columns would destroy what the owner typed.  The refusal
        comes before any DDL, read off the connection: it sends nothing but a
        ``SELECT``.
        """
        with app.app_context():
            stub_id = _stub_with_both(_profile(seed_user), **figures).id
            db.session.commit()
            before = _catalogue()
            with _statements_sent() as sent, pytest.raises(
                RuntimeError, match=r"^1 pay stub\(s\) record a deduction's year to date",
            ):
                _run(_DEDUCTIONS_YTD_MIGRATION.downgrade)
            db.session.rollback()
            assert _writes(sent) == EMPTY_LIST
            assert _catalogue() == before
            assert _stored(stub_id) == (figures.get("line_ytd"), figures.get("one_off_ytd"))

    def test_the_revision_hangs_off_the_head_it_was_written_against(self):
        """``3c7f0e5b91ad`` revises ``e4a91c6d7f38``, so the chain keeps one head."""
        assert _DEDUCTIONS_YTD_MIGRATION.revision == "3c7f0e5b91ad"
        assert _DEDUCTIONS_YTD_MIGRATION.down_revision == "e4a91c6d7f38"
