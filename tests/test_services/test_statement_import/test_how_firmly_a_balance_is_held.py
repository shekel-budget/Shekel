"""How firmly each recorded balance is held, worked out from those that stand.

Two rulings (Josh 2026-12-21).  **ruling#5086**: it is never stored, so it cannot
outlive the balance it rested on (**finding#4894**).  **ruling#5087**: two
statements that agree to the cent, with at least one line between them, confirm
each other, even where neither file states a balance beside its lines.

Every case reads what the statements page reads
(:func:`~app.services.statement_import.import_history`), and the ones a file can
produce go through the upload door.

The worked figures, one account throughout: 1,000.00 before 03-01, then

    03-01 -20.00   980.00
    03-05 -10.00   970.00
    03-10  -5.00   965.00
    03-12  -3.00   962.00
    03-20  -7.00   955.00
"""

from datetime import date
from decimal import Decimal

from app.enums import StatementBalanceEvidenceEnum, StatementSourceEnum
from app.services.statement_import import (
    DayFinding,
    bank_record,
    delete_import,
    fold_bank_balances,
    import_history,
    record_statement,
)

from . import _csv_builder as build
from ._placement_builder import _seed_import

_FILE_CHAIN = StatementBalanceEvidenceEnum.FILE_CHAIN
_CORROBORATED = StatementBalanceEvidenceEnum.CORROBORATED
_UNCORROBORATED = StatementBalanceEvidenceEnum.UNCORROBORATED

_MARCH_1 = (date(2026, 3, 1), "-20.00", "POS DEBIT (Food Lion)")
_MARCH_5 = (date(2026, 3, 5), "-10.00", "POS DEBIT (Big Cheese)")
_MARCH_10 = (date(2026, 3, 10), "-5.00", "POS DEBIT (Shell)")
_MARCH_12 = (date(2026, 3, 12), "-3.00", "POS DEBIT (Lowes)")
_MARCH_20 = (date(2026, 3, 20), "-7.00", "POS DEBIT (Ace)")


def _upload(seed_user, name, entries, stated, *, proved_from=None):
    """Record a SECU export through the upload door and return its outcome.

    Its header is dated its last line's day.  *proved_from* is the balance before
    the first entry, for a file that carries the Running Balance column.
    """
    return record_statement(
        account_id=seed_user["account"].id,
        user_id=seed_user["user"].id,
        source=StatementSourceEnum.SECU_CHECKING_CSV,
        file_name=name,
        payload=build.build(
            build.chained(
                proved_from or "0.00", entries,
                with_running=proved_from is not None,
            ),
            stated_balance=stated,
            balance_as_of=entries[-1][0].strftime("%m/%d/%Y"),
        ),
    )


def _held(seed_user):
    """Return ``{file name: evidence}`` as the statements page shows it."""
    return {
        record.file_name: record.balance.evidence
        for record in import_history(
            seed_user["user"].id, seed_user["account"].id,
            bank_record(seed_user["account"].id),
        ).records
    }


def _delete(seed_user, outcome):
    """Delete one import through the undo door."""
    return delete_import(
        outcome.import_id, seed_user["user"].id, seed_user["account"].id,
    )


class TestTwoStatementsThatAgreeConfirmEachOther:
    """**ruling#5087**, and what it takes for agreement to mean anything."""

    def test_neither_file_proves_itself_and_a_line_lies_between(
        self, app, db, seed_user,
    ):
        """965.00 on 03-10 less the 3.00 of 03-12 is the 962.00 the second
        states.  The FIRST changes too, which no stored label could have."""
        _upload(seed_user, "one.csv", [_MARCH_5, _MARCH_10], "965.00")
        assert _held(seed_user) == {"one.csv": _UNCORROBORATED}

        second = _upload(
            seed_user, "two.csv", [_MARCH_10, _MARCH_12], "962.00",
        )

        assert second.balance.evidence is _CORROBORATED
        assert _held(seed_user) == {
            "one.csv": _CORROBORATED, "two.csv": _CORROBORATED,
        }

    def test_the_SAME_file_twice_confirms_nothing(self, app, db, seed_user):
        """An assumption checking itself, which an adversarial review
        reproduced in two clicks on 2026-08-23."""
        _upload(seed_user, "one.csv", [_MARCH_5, _MARCH_10], "965.00")

        again = _upload(seed_user, "again.csv", [_MARCH_5, _MARCH_10], "965.00")

        assert again.balance.is_anchored
        assert again.balance.evidence is _UNCORROBORATED
        assert _held(seed_user) == {
            "one.csv": _UNCORROBORATED, "again.csv": _UNCORROBORATED,
        }

    def test_two_DAYS_with_no_line_between_confirm_nothing(
        self, app, db, seed_user,
    ):
        """A card's file declares its own days, so the second can end later
        and still hold no new line: 965.00 on 03-10 and on 03-12 is one
        figure said twice."""
        _seed_import(
            db, seed_user["account"], stated="965.00",
            effective_on=date(2026, 3, 10), file_name="one.csv",
            lines=[(date(2026, 3, 5), "-10.00"), (date(2026, 3, 10), "-5.00")],
        )
        _seed_import(
            db, seed_user["account"], stated="965.00",
            effective_on=date(2026, 3, 12), file_name="quiet.csv",
            period=(date(2026, 3, 11), date(2026, 3, 12)),
        )

        assert _held(seed_user) == {
            "one.csv": _UNCORROBORATED, "quiet.csv": _UNCORROBORATED,
        }

    def test_one_CENT_apart_confirms_nothing(self, app, db, seed_user):
        """962.01 is a cent more than 965.00 less 3.00."""
        _seed_import(
            db, seed_user["account"], stated="965.00",
            effective_on=date(2026, 3, 10), file_name="one.csv",
            lines=[(date(2026, 3, 10), "-5.00")],
        )
        _seed_import(
            db, seed_user["account"], stated="962.01",
            effective_on=date(2026, 3, 12), file_name="two.csv",
            lines=[(date(2026, 3, 11), "-1.00"), (date(2026, 3, 12), "-2.00")],
        )

        assert _held(seed_user) == {
            "one.csv": _UNCORROBORATED, "two.csv": _UNCORROBORATED,
        }

    def test_agreement_ACROSS_A_GAP_confirms_nothing(self, app, db, seed_user):
        """965.00 on 03-10 less 7.00 on 03-20 is 958.00, and 03-11..03-19 were
        imported by nobody: whatever moved on them is in neither sum."""
        _seed_import(
            db, seed_user["account"], stated="965.00",
            effective_on=date(2026, 3, 10), file_name="one.csv",
            lines=[(date(2026, 3, 10), "-5.00")],
        )
        _seed_import(
            db, seed_user["account"], stated="958.00",
            effective_on=date(2026, 3, 20), file_name="two.csv",
            lines=[(date(2026, 3, 20), "-7.00")],
        )

        assert _held(seed_user) == {
            "one.csv": _UNCORROBORATED, "two.csv": _UNCORROBORATED,
        }

    def test_a_balance_its_file_PROVES_confirms_one_on_the_same_day(
        self, app, db, seed_user,
    ):
        """No line lies between the two, and none is needed: the 965.00 stands
        on its own file's lines, not on an assumption."""
        _upload(
            seed_user, "proved.csv", [_MARCH_5, _MARCH_10], "965.00",
            proved_from="980.00",
        )

        plain = _upload(seed_user, "plain.csv", [_MARCH_5, _MARCH_10], "965.00")

        assert plain.balance.evidence is _CORROBORATED
        assert _held(seed_user) == {
            "proved.csv": _FILE_CHAIN, "plain.csv": _CORROBORATED,
        }

    def test_the_run_is_walked_from_the_two_that_agree(
        self, app, db, seed_user,
    ):
        """965.00 on 03-10 and 962.00 on 03-12 agree; 900.00 on 03-20 agrees
        with neither (962.00 less 7.00 is 955.00).  The latest would win among
        equals, so what puts 03-12 first is that something confirms it."""
        for name, stated, line in (
            ("one.csv", "965.00", (date(2026, 3, 10), "-5.00")),
            ("two.csv", "962.00", (date(2026, 3, 12), "-3.00")),
            ("odd.csv", "900.00", (date(2026, 3, 20), "-7.00")),
        ):
            _seed_import(
                db, seed_user["account"], stated=stated, effective_on=line[0],
                file_name=name, lines=[line],
                period=(date(2026, 3, 5), date(2026, 3, 20)),
            )

        (run,) = fold_bank_balances(seed_user["account"].id, []).runs

        assert run.anchor.file_name == "two.csv"
        assert run.anchor.evidence is _CORROBORATED
        assert _held(seed_user)["odd.csv"] is _UNCORROBORATED


class TestItNeverOutlivesTheBalanceItRestedOn:
    """**finding#4894**: each case read *corroborated* with nothing left agreeing."""

    def test_the_LATER_proved_file_is_deleted(self, app, db, seed_user):
        """The older file's 962.00 was checked against 955.00 on 03-20."""
        later = _upload(
            seed_user, "later.csv",
            [_MARCH_5, _MARCH_10, _MARCH_12, _MARCH_20], "955.00",
            proved_from="980.00",
        )
        _upload(
            seed_user, "older.csv",
            [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12], "962.00",
        )
        assert _held(seed_user)["older.csv"] is _CORROBORATED

        _delete(seed_user, later)

        assert _held(seed_user) == {"older.csv": _UNCORROBORATED}

    def test_an_EARLIER_file_is_deleted_whose_lines_another_holds(
        self, app, db, seed_user,
    ):
        """No line goes with it, so nothing is withdrawn; only the balance the
        longer file agreed with is gone."""
        earlier = _upload(
            seed_user, "earlier.csv", [_MARCH_1, _MARCH_5], "970.00",
            proved_from="1000.00",
        )
        _upload(
            seed_user, "longer.csv",
            [_MARCH_1, _MARCH_5, _MARCH_10, _MARCH_12], "962.00",
        )
        assert _held(seed_user)["longer.csv"] is _CORROBORATED

        removal = _delete(seed_user, earlier)

        assert removal.lines_removed == 0
        assert _held(seed_user) == {"longer.csv": _UNCORROBORATED}

    def test_the_import_itself_withdraws_what_it_was_checked_against(
        self, app, db, seed_user,
    ):
        """The -6.00 on 03-08 is inside the days 965.00 was worked out over, so
        this import releases it, and its own receipt must not say the two
        agree: 1,000.00 - 20.00 - 10.00 - 6.00 - 5.00 - 3.00 = 956.00."""
        _upload(
            seed_user, "proved.csv", [_MARCH_5, _MARCH_10], "965.00",
            proved_from="980.00",
        )

        longer = _upload(
            seed_user, "longer.csv",
            [
                _MARCH_1, _MARCH_5,
                (date(2026, 3, 8), "-6.00", "POS DEBIT (Late)"),
                _MARCH_10, _MARCH_12,
            ],
            "956.00",
        )

        assert longer.anchors_released == 1
        assert longer.balance.effective_on == date(2026, 3, 12)
        assert longer.balance.finding is DayFinding.WORKED_OUT
        assert longer.balance.evidence is _UNCORROBORATED
        assert _held(seed_user) == {
            "proved.csv": None, "longer.csv": _UNCORROBORATED,
        }

    def test_one_of_two_that_agreed_is_deleted(self, app, db, seed_user):
        """The survivor is back where a first import is."""
        first = _upload(seed_user, "one.csv", [_MARCH_5, _MARCH_10], "965.00")
        _upload(
            seed_user, "two.csv", [_MARCH_5, _MARCH_10, _MARCH_12], "962.00",
        )
        assert _held(seed_user)["two.csv"] is _CORROBORATED

        _delete(seed_user, first)

        assert _held(seed_user) == {"two.csv": _UNCORROBORATED}


class TestTheWayOutOfAWrongFirstBalance:
    """A first import a cent out holds every right one back until it goes."""

    def test_deleting_it_and_importing_again_places_the_right_ones(
        self, app, db, seed_user,
    ):
        """965.01 is a cent out.  962.00 and 955.00 are right, and each is
        refused a place, a cent from it; then the receipt's own steps."""
        wrong = _upload(seed_user, "wrong.csv", [_MARCH_5, _MARCH_10], "965.01")
        assert wrong.balance.is_anchored
        right = [
            ("two.csv", [_MARCH_10, _MARCH_12], "962.00", "962.01"),
            ("three.csv", [_MARCH_12, _MARCH_20], "955.00", "955.01"),
        ]
        for name, entries, stated, comes_to in right:
            refused = _upload(seed_user, name, entries, stated).balance
            assert not refused.is_anchored
            assert refused.disagreement.recorded.file_name == "wrong.csv"
            assert refused.disagreement.comes_to == Decimal(comes_to)
            assert refused.disagreement.still_stands

        _delete(seed_user, wrong)
        for name, entries, stated, _comes_to in right[::-1]:
            placed = _upload(seed_user, f"again-{name}", entries, stated)
            assert placed.balance.is_anchored
        back = _upload(seed_user, "wrong-again.csv", [_MARCH_5, _MARCH_10], "965.01")

        # Its line on 03-05 is back, and now its own figure is the one refused.
        assert back.recorded_count == 1
        assert not back.balance.is_anchored
        assert back.balance.disagreement.recorded.file_name == "again-three.csv"
        assert back.balance.disagreement.comes_to == Decimal("965.00")
        held = _held(seed_user)
        assert held["again-two.csv"] is _CORROBORATED
        assert held["again-three.csv"] is _CORROBORATED
