"""Every day a file DECLARES is compared, whether or not a line posted on it.

**finding#1516** (task#5053).  Capital One's file states the days it
covers, and the comparison drew only the days from the first recorded line to
the last, so a quiet declared day at either end was imported and never
compared, and no span holding one could reconcile.  The checking file states no
range and declares its own first and last line, which is why no case built from
one could see it.

The services suite freezes today to 2026-03-20.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services import outstanding_difference as service
from app.services.balance_at import BalanceContext
from app.services.statement_match._hero import hero as statement_hero
from tests._dated_books import a_balance_typed_on, a_row_settled_on, an_account_opened_on
from tests._test_helpers import capture_sql_statements
from tests.test_services.test_statement_import._placement_builder import _seed_import

from ._helpers import _ZERO, _day, _agreement

#: The file's own days, with its lines well inside them.
_FIRST, _LAST = date(2026, 3, 2), date(2026, 3, 13)
_LINES = [(date(2026, 3, 5), "-50.00"), (date(2026, 3, 9), "-25.00")]


def _compared_with(account, seed_user):
    """Return *account*'s comparison."""
    return _agreement({**seed_user, "account": account})


def _a_file_quiet_at_both_ends(seed_user, seed_periods, db):
    """Books open Mar 1 at $500.00; the file covers Mar 2-13, its lines Mar 5 and 9.

    Each line has its row, and the file states ``$425.00`` for its last day:
    ``500.00 - 50.00 - 25.00``, which is what the books produce too.
    """
    account = an_account_opened_on(seed_user, date(2026, 3, 1))
    _seed_import(
        db, account, stated="425.00", effective_on=_LAST,
        proved=True, lines=_LINES, period=(_FIRST, _LAST),
    )
    for day, amount in _LINES:
        a_row_settled_on(
            seed_user, seed_periods[4], amount.lstrip("-"), day,
            account=account,
        )
    db.session.commit()
    return account


def test_the_banks_lines_are_summed_ONCE(
    app, seed_user, seed_periods, db,
):
    """What the lines moved and what the walk adds up are one read.

    Two reads could straddle an import committed between them, and price a day
    by lines the comparison beside it never drew.
    """
    with app.app_context():
        account = _a_file_quiet_at_both_ends(seed_user, seed_periods, db)

        agreement, statements = capture_sql_statements(
            lambda: _compared_with(account, seed_user),
        )

        assert _day(agreement, date(2026, 3, 5)).bank_lines == Decimal("-50.00")
        assert _day(agreement, date(2026, 3, 9)).bank_lines == Decimal("-25.00")
        summed = [
            said for said, _parameters in statements
            if said.startswith("SELECT budget.bank_statement_lines.posted_on")
            and "sum(budget.bank_statement_lines.amount)" in said
        ]
        assert len(summed) == 1


class TestAQuietDeclaredDayIsCompared:
    """The bank said nothing moved, which is a statement about the day."""

    def test_every_declared_day_is_drawn_and_compared(
        self, app, seed_user, seed_periods, db,
    ):
        """Mar 2 through Mar 13 is 12 days, and only two of them hold a line."""
        with app.app_context():
            account = _a_file_quiet_at_both_ends(seed_user, seed_periods, db)

            agreement = _compared_with(account, seed_user)

            assert (agreement.span.first_day, agreement.span.last_day) == (
                _FIRST, _LAST,
            )
            assert (
                agreement.span.recorded_from, agreement.span.recorded_through,
            ) == (_FIRST, _LAST)
            assert len(agreement.compared) == 12
            assert agreement.disagreeing == []
            assert _day(agreement, _FIRST).bank_lines == _ZERO
            assert _day(agreement, _LAST).bank_lines == _ZERO

    @pytest.mark.parametrize("day", [date(2026, 3, 3), date(2026, 3, 12)])
    def test_a_row_on_a_quiet_day_at_either_end_DISAGREES(
        self, app, seed_user, seed_periods, db, day,
    ):
        """``$10.00`` recorded on a day the file says nothing moved on.

        Mar 3 lies before the first line and Mar 12 after the last.  *Mar 3 was
        never drawn until the fix.  Mar 12 was, but only because the row on it
        was the books' last record* (finding **BAL-651**).
        """
        with app.app_context():
            account = _a_file_quiet_at_both_ends(seed_user, seed_periods, db)
            a_row_settled_on(seed_user, seed_periods[4], "10.00", day, account=account)
            db.session.commit()

            agreement = _compared_with(account, seed_user)

            assert [row.day for row in agreement.disagreeing] == [day]
            assert _day(agreement, day).residue == Decimal("-10.00")

    def test_a_span_holding_quiet_ends_RECONCILES(
        self, app, seed_user, seed_periods, db,
    ):
        """The finding's own cost: such a span could never reconcile.

        ``$425.00`` declared for Mar 13 is what the books produce, so the span
        is Mar 2-13 and nothing in it is unchecked.
        """
        with app.app_context():
            account = _a_file_quiet_at_both_ends(seed_user, seed_periods, db)
            a_balance_typed_on(seed_user, db, "425.00", _LAST, account=account)
            db.session.commit()

            resolved = service.outstanding_difference(
                account, BalanceContext.build(seed_user["user"].id),
            )

            assert resolved.difference.amount == _ZERO
            over = resolved.reconciliation
            assert (over.day_count, over.imported, over.compared) == (12, 12, 12)
            assert over.reconciles is True

    def test_a_file_holding_NO_line_is_a_record_and_is_compared(
        self, app, seed_user, seed_periods, db,
    ):
        """A quiet month: its days are answered for, and a row on one disagrees.

        The comparison answered "no statement" for this account while the
        statements page listed the file.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, stated="500.00", effective_on=_LAST,
                period=(_FIRST, _LAST),
            )
            a_row_settled_on(
                seed_user, seed_periods[4], "10.00", date(2026, 3, 6),
                account=account,
            )
            db.session.commit()

            agreement = _compared_with(account, seed_user)

            assert len(agreement.compared) == 12
            assert [row.day for row in agreement.disagreeing] == [
                date(2026, 3, 6),
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_only_the_days_between_two_files_are_left_out(
        self, app, seed_user, db,
    ):
        """Mar 2-5 and Mar 9-13 are declared; Mar 6-8 lie in no file.

        Each file's one line sits inside its days, so the edges Mar 5 and
        Mar 9 are quiet and still compared: ``4 + 5 = 9`` days.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, lines=[(date(2026, 3, 3), "-5.00")],
                period=(_FIRST, date(2026, 3, 5)), file_name="a.ofx",
            )
            _seed_import(
                db, account, lines=[(date(2026, 3, 11), "-6.00")],
                period=(date(2026, 3, 9), _LAST), file_name="b.ofx",
            )
            db.session.commit()

            agreement = _compared_with(account, seed_user)

            assert len(agreement.days) == 12
            assert len(agreement.compared) == 9
            assert [
                row.day for row in agreement.days if not row.compared
            ] == [date(2026, 3, 6), date(2026, 3, 7), date(2026, 3, 8)]


class TestWhereTheDrawnDaysStop:
    """The two bounds hold over declared days as they did over lines."""

    @pytest.mark.usefixtures("seed_periods")
    def test_declared_days_after_NOW_are_not_drawn(
        self, app, seed_user, db,
    ):
        """The file runs five days past today, its one line on Mar 5."""
        with app.app_context():
            today = BalanceContext.build(seed_user["user"].id).as_of
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, lines=[(date(2026, 3, 5), "-5.00")],
                period=(_FIRST, today + timedelta(days=5)),
            )
            db.session.commit()

            span = _compared_with(account, seed_user).span

            assert span.last_day == today
            assert span.bank_through == today
            assert span.recorded_through == today + timedelta(days=5)
            assert span.ends_early is True

    @pytest.mark.usefixtures("seed_periods")
    def test_the_TWO_YEAR_draw_counts_back_from_the_declared_end(
        self, app, seed_user, db,
    ):
        """2026-03-20 less 730 days is 2024-03-20 (no Feb 29 falls between).

        The one line sits on 2026-03-01; counted back from it, the draw would
        begin 2024-03-01.
        """
        with app.app_context():
            _seed_import(
                db, seed_user["account"],
                lines=[(date(2026, 3, 1), "-5.00")],
                period=(date(2024, 1, 10), date(2026, 3, 20)),
            )
            db.session.commit()

            agreement = _agreement(seed_user)

            assert agreement.span.first_day == date(2024, 3, 20)
            assert len(agreement.days) == 731
            assert agreement.span.starts_late is True


class TestTheLevelIsReadOnTheDeclaredEnd:
    """The day a file's own balance is for is its last, line or none."""

    def test_the_hero_stands_on_the_files_last_day(
        self, app, seed_user, seed_periods, db,
    ):
        """A row on Mar 12, a quiet declared day, is priced: nothing waits.

        The books close Mar 13 at ``425.00 - 10.00 = 415.00`` against the
        file's ``425.00``.  *The hero stood on Mar 9's line until the fix.*
        """
        with app.app_context():
            account = _a_file_quiet_at_both_ends(seed_user, seed_periods, db)
            a_row_settled_on(
                seed_user, seed_periods[4], "10.00", date(2026, 3, 12),
                account=account,
            )
            db.session.commit()

            agreement = _compared_with(account, seed_user)
            hero = statement_hero(agreement, 0)

            assert agreement.span.bank_through == _LAST
            assert agreement.standing_gap == Decimal("-10.00")
            assert hero.day == _LAST
            assert (hero.bank, hero.books) == (
                Decimal("425.00"), Decimal("415.00"),
            )
            assert (hero.unpriced_after, hero.records_through) == (0, None)

    @pytest.mark.usefixtures("seed_periods")
    def test_an_offset_over_days_on_which_NOTHING_moved_is_not_called_constant(
        self, app, seed_user, db,
    ):
        """A FIRING control: the books open Mar 9, the file's last line day.

        The bank states ``400.00`` for Mar 13 and the books hold ``500.00``
        from Mar 9, so every one of the five days the books state a balance
        for is out by ``100.00``, and nothing moved after the first.  That is
        one observation repeated, not evidence the movements are right.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 9))
            _seed_import(
                db, account, stated="400.00", effective_on=_LAST,
                proved=True, lines=_LINES, period=(_FIRST, _LAST),
            )
            db.session.commit()

            agreement = _compared_with(account, seed_user)

            assert [
                row.gap for row in agreement.days if row.gap is not None
            ] == [Decimal("100.00")] * 5
            assert agreement.constant_offset is None

    def test_a_quiet_end_does_not_hide_an_offset_that_IS_constant(
        self, app, seed_user, seed_periods, db,
    ):
        """The other side: both lines have their rows, and the level is out.

        The file states ``400.00`` where the books hold ``425.00``, on every
        day from Mar 2 through the quiet end.
        """
        with app.app_context():
            account = an_account_opened_on(seed_user, date(2026, 3, 1))
            _seed_import(
                db, account, stated="400.00", effective_on=_LAST,
                proved=True, lines=_LINES, period=(_FIRST, _LAST),
            )
            for day, amount in _LINES:
                a_row_settled_on(
                    seed_user, seed_periods[4], amount.lstrip("-"), day,
                    account=account,
                )
            db.session.commit()

            agreement = _compared_with(account, seed_user)

            assert agreement.constant_offset == Decimal("25.00")
            assert agreement.standing_gap == Decimal("25.00")
