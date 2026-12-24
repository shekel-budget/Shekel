"""Each import that showed a removed line stops covering its day.

step#1241, task#5440, **ruling#5438** (the adversarial review's H1).  Removing
one recorded line leaves every import that showed it standing, and each one's
window went on saying the day was fully described without the line, so a
balance placed before the day was walked across it: 34.19 on 03-04 read 29.19
on 03-06, where the bank says 19.19.  Each such import now stops covering the
day until a file whose window holds it is imported, which is what deleting the
import already did, one day at a time.

The checking cases go through the import and removal doors with two files::

    first    03-02 -25.00   03-04 -40.81   from 100.00, placing 34.19 on 03-04
    second   03-05 -10.00   03-06  -5.00   from  34.19, placing 19.19 on 03-06
"""

from datetime import date
from decimal import Decimal

from app.enums import StatementSourceEnum
from app.models.coverage_withdrawal import CoverageWithdrawal
from app.models.statement_import import BankStatementLine
from app.services.bank_file_coverage import covered_runs
from app.services.statement_import import (
    bank_record,
    delete_import,
    lines_posted_on,
    record_statement,
    remove_line,
)

from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    an_import,
)

from . import _csv_builder as build
from . import _ofx_builder as ofx
from ._placement_builder import _seed_import, _standing_placements
from .test_undo import _import


def _march(day):
    """Return a day of March 2026."""
    return date(2026, 3, day)


def _aug(day):
    """Return a day of August 2026."""
    return date(2026, 8, day)


def _second(description="POINT OF SALE DEBIT L340 PHARMACY"):
    """Return the second file, its 03-05 line worded *description*."""
    return build.build(build.chained("34.19", [
        (_march(5), "-10.00", description),
        (_march(6), "-5.00", "POINT OF SALE DEBIT L340 BAKERY"),
    ]))


def _line_on(db, account_id, day):
    """Return the one recorded line of *account_id* posted on *day*."""
    return db.session.query(BankStatementLine).filter(
        BankStatementLine.account_id == account_id,
        BankStatementLine.posted_on == day,
    ).one()


def _withdrawals(db):
    """Return every ``(import_id, uncovered_on)`` the database holds, sorted."""
    db.session.expire_all()
    return sorted(
        (row.import_id, row.uncovered_on)
        for row in db.session.query(CoverageWithdrawal).all()
    )


def _remove(db, owner_id, account_id, line_id):
    """Run the removal door, and return the withdrawals after it."""
    remove_line(line_id, owner_id, account_id)
    return _withdrawals(db)


def _bank_says(account_id, *days):
    """Return what the bank's side reads at the end of each of *days*."""
    balances = bank_record(account_id).sampled_at(days).balances
    return [balances.get(day) for day in days]


def _money(*figures):
    """Return each figure as money, ``None`` staying ``None``."""
    return [None if figure is None else Decimal(figure) for figure in figures]


class TestTheImportsThatShowedItStopCoveringItsDay:
    """The measured case, and what a later file does to it."""

    def test_the_day_and_the_days_after_it_read_no_bank_balance(
        self, app, db, seed_user,
    ):
        """Removing 03-05 leaves 03-04 at 34.19 and prices 03-05 and 03-06 at nothing.

        Before, the second file's window still covered 03-05, so 34.19 was
        walked over it without the line: 34.19 on 03-05, and 34.19 - 5.00 =
        29.19 on 03-06 where the bank says 19.19.  The second file's own 19.19
        rested on 03-05 and is withdrawn, so the stretch left after the gap,
        03-06 alone, holds no balance to walk from.
        """
        account_id = seed_user["account"].id
        _import(seed_user)
        second = _import(seed_user, _second(), file_name="second.csv")
        assert _bank_says(
            account_id, _march(4), _march(5), _march(6),
        ) == _money("34.19", "24.19", "19.19")

        withdrawn = _remove(
            db, seed_user["user"].id, account_id,
            _line_on(db, account_id, _march(5)).id,
        )

        assert withdrawn == [(second.import_id, _march(5))]
        assert covered_runs(account_id) == [
            (_march(2), _march(4)), (_march(6), _march(6)),
        ]
        assert _bank_says(
            account_id, _march(4), _march(5), _march(6),
        ) == _money("34.19", None, None)

    def test_a_file_with_the_new_wording_covers_the_day_again(
        self, app, db, seed_user,
    ):
        """The reworded file re-records 03-05 and the month reads as the bank does.

        Its window holds 03-05, so the run is 03-02..03-06 again, walked from
        its own 19.19: 19.19 + 5.00 = 24.19 on 03-05, and 24.19 + 10.00 =
        34.19 on 03-04.  The second file's withdrawal stays; the new file is
        what covers the day.
        """
        account_id = seed_user["account"].id
        _import(seed_user)
        second = _import(seed_user, _second(), file_name="second.csv")
        _remove(
            db, seed_user["user"].id, account_id,
            _line_on(db, account_id, _march(5)).id,
        )

        _import(seed_user, _second("SOMETHING ELSE ENTIRELY"),
                file_name="reworded.csv")

        assert covered_runs(account_id) == [(_march(2), _march(6))]
        assert _bank_says(
            account_id, _march(4), _march(5), _march(6),
        ) == _money("34.19", "24.19", "19.19")
        assert _withdrawals(db) == [(second.import_id, _march(5))]

    def test_an_import_that_covered_the_day_without_showing_the_line_still_covers_it(
        self, app, db, seed_user,
    ):
        """Only an import that SHOWED the line stops covering its day.

        Two imports declare 03-01..03-10; only ``showed`` shows the 03-05
        line.  After it goes, ``showed`` covers 03-01..03-04 and 03-06..03-10,
        and ``quiet`` still covers all ten days, so the run is unbroken.
        """
        account_id = seed_user["account"].id
        window = (_march(1), _march(10))
        showed = an_import(seed_user, declared=window)
        an_import(seed_user, declared=window)
        line = a_bank_line(seed_user, showed, posted_on=_march(5))

        withdrawn = _remove(db, seed_user["user"].id, account_id, line.id)

        assert withdrawn == [(showed.id, _march(5))]
        assert covered_runs(account_id) == [window]

    def test_two_lines_one_import_showed_on_one_day_withdraw_it_once(
        self, app, db, seed_user,
    ):
        """The second removal on a day finds the import already withdrawn there.

        One row per import and day, so the second removal writes nothing and
        is not refused.
        """
        account_id = seed_user["account"].id
        statement = an_import(seed_user, declared=(_march(1), _march(10)))
        first = a_bank_line(seed_user, statement, posted_on=_march(5))
        second = a_bank_line(
            seed_user, statement, posted_on=_march(5), amount="-7.00",
        )
        owner_id = seed_user["user"].id
        _remove(db, owner_id, account_id, first.id)

        withdrawn = _remove(db, owner_id, account_id, second.id)

        assert withdrawn == [(statement.id, _march(5))]
        assert covered_runs(account_id) == [
            (_march(1), _march(4)), (_march(6), _march(10)),
        ]


class TestABalanceWhoseFileStatesItsDay:
    """**ruling#5117**: such a balance is never withdrawn, so the gap is what holds it."""

    def test_a_balance_after_the_gap_prices_its_own_side_only(
        self, app, db, seed_user,
    ):
        """A card's two statements, and a reworded 08-06 charge removed.

        ``aug04`` states -63.70 owed on 08-04 (-40.00 and -23.70);
        ``aug10`` states -73.70 on 08-10 (-8.00 on 08-06, -2.00 on 08-08).
        Neither is withdrawn by the removal.  Before, one run spanned both and
        the later balance was walked back over 08-06 without its -8.00:
        -73.70 + 2.00 = -71.70 on 08-04, where ``aug04`` says -63.70.  Now
        08-06 splits them: 08-04 and 08-05 read -63.70 from ``aug04``, and
        08-06 reads -73.70 + 2.00 = -71.70 from ``aug10``, the balance at its
        end, its own line inside it.
        """
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        for name, lines, start, end, balance in (
            ("aug04", [
                ofx.line(_aug(3), "-23.70", "SHELL"),
                ofx.line(_aug(1), "-40.00", "FOOD LION"),
            ], _aug(1), _aug(4), "-63.70"),
            ("aug10", [
                ofx.line(_aug(8), "-2.00", "CVS"),
                ofx.line(_aug(6), "-8.00", "ACE"),
            ], _aug(5), _aug(10), "-73.70"),
        ):
            record_statement(
                account_id=card.id, user_id=card.user_id,
                source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
                file_name=name,
                payload=ofx.build(
                    lines, start=start, end=end, balance=balance,
                    as_of=f"{end:%Y%m%d}160000.000",
                ),
            )

        _remove(db, card.user_id, card.id, _line_on(db, card.id, _aug(6)).id)

        runs = bank_record(card.id).runs
        assert [
            (run.first_day, run.last_day, run.anchor.file_name)
            for run in runs
        ] == [
            (_aug(1), _aug(5), "aug04"), (_aug(7), _aug(10), "aug10"),
        ]
        assert _bank_says(
            card.id, _aug(4), _aug(5), _aug(6), _aug(10),
        ) == _money("-63.70", "-63.70", "-71.70", "-73.70")


class TestTheStretchABalanceRestsOn:
    """:func:`~app.services.statement_import._balance.placements_of` over a gap."""

    def test_a_balance_on_the_day_before_its_window_rests_on_nothing_when_its_first_day_goes(
        self, app, db, seed_user,
    ):
        """No run holds 03-04 once 03-05 is uncovered, and the stretch stays empty.

        The file covers 03-05..03-10 and places 100.00 on 03-04, the balance
        before its first line, so it rests on no line and stands when the
        03-05 line goes.  Every reader of the placements must still answer:
        the stretch ending at 03-04 starts on 03-05, empty, as it did while
        03-05 was covered.  The level reaches no run now, so it prices no day,
        its own included, and neither does 03-06..03-10, which holds no other.
        """
        account = seed_user["account"]
        _seed_import(
            db, account, stated="100.00", effective_on=_march(4),
            period=(_march(5), _march(10)),
            lines=[(_march(5), "-10.00"), (_march(8), "-5.00")],
        )

        _remove(
            db, seed_user["user"].id, account.id,
            _line_on(db, account.id, _march(5)).id,
        )

        assert [
            (placement.level.observed_on, placement.rests_from)
            for placement in _standing_placements(account.id)
        ] == [(_march(4), _march(5))]
        assert covered_runs(account.id) == [(_march(6), _march(10))]
        (recorded,) = lines_posted_on(
            seed_user["user"].id, account.id, _march(8),
        )
        assert recorded.removal.anchors == 0
        assert _bank_says(account.id, _march(4), _march(8)) == [None, None]


class TestDeletingAnImport:
    """The withdrawals go with the import whose window they narrowed."""

    def test_deleting_an_import_takes_its_withdrawals(self, app, db, seed_user):
        """The second file goes, and with it its window and its 03-05 row."""
        account_id = seed_user["account"].id
        _import(seed_user)
        second = _import(seed_user, _second(), file_name="second.csv")
        _remove(
            db, seed_user["user"].id, account_id,
            _line_on(db, account_id, _march(5)).id,
        )

        delete_import(second.import_id, seed_user["user"].id, account_id)

        assert _withdrawals(db) == []
        assert covered_runs(account_id) == [(_march(2), _march(4))]
