"""An import a recorded line stands in the way of leads to that line.

step#1241 (finding#1458, ruling#5281), spec 2.  The three refusals a recorded
line stands behind (``StatementLineConflict``, ``StatementLineIdMoved`` and
``StatementLineIdsShareALine``) send the owner to the page of that line's day,
where it has its own Remove, and their sentences say to remove it there rather
than to delete imports.  Each case is the whole repair through the real
doors: import, a reworded file refused onto the day, the Remove pressed, and
the same file imported again and recorded.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.line_source_id import LineSourceId
from app.models.statement_import import BankStatementLine, StatementImport
from tests import _ofx_builder as ofx
from tests._test_helpers import create_account_of_type
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _form_for, _line_on, _payload, _remove, _toasts

_MARCH_2 = date(2026, 3, 2)

#: The file the bank sent first: a coffee on 03-02, a payroll on 03-03.
_FIRST = [
    (_MARCH_2, "-25.00", "POINT OF SALE DEBIT L340 COFFEE"),
    (date(2026, 3, 3), "1500.00", "ACH DEPOSIT TOWN OF CLAYTON  PAYROLL"),
]

#: The same two lines, the coffee reworded by the bank.
_REWORDED = [
    (_MARCH_2, "-25.00", "POINT OF SALE DEBIT L340 COFFEE ROASTERS"),
    _FIRST[1],
]


def _day_page_path(account_id):
    """Return the path of the page of one day's recorded lines."""
    return f"/accounts/{account_id}/statements/lines"


def _assert_refused_onto(response, account_id, day):
    """Assert *response* is the day page of *day* carrying one refusal.

    Args:
        response: The import's response, redirects followed.
        account_id: The account imported into.
        day: The day the refusal must lead to, as ``YYYY-MM-DD``.

    Returns:
        The refusal's sentence, entities decoded.
    """
    assert response.status_code == 200
    assert response.request.path == _day_page_path(account_id)
    assert response.request.args["day"] == day
    toasts = _toasts(response)
    assert [category for category, _ in toasts] == ["danger"]
    return toasts[0][1]


class TestARestatementLeadsToItsLine:
    """``StatementLineConflict``: the bank reworded a line the app holds."""

    def test_refused_onto_its_day_then_removed_and_imported_again(self, auth_client, seed_user):
        """The whole repair, one import showing the line.

        The refusal lands on 03-02's page, which lists the recorded coffee
        with its Remove; removing it and importing the same file records the
        new wording beside the payroll, which stays.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_FIRST))
        recorded = _line_on(_MARCH_2)

        response = upload_statement(
            auth_client, account_id, _payload(_REWORDED),
            filename="reworded.csv",
        )

        assert _assert_refused_onto(response, account_id, "2026-03-02") == (
            "On 2026-03-02 this file states 'POINT OF SALE DEBIT L340 COFFEE "
            "ROASTERS' for -25.00, which this account does not hold -- while "
            "it holds 'POINT OF SALE DEBIT L340 COFFEE' for that day and "
            "amount, which this file does not state.  Nothing was imported.  "
            "A statement line is a record of what your bank showed, so the "
            "app will not overwrite one.  If the recorded line is the wrong "
            "one, remove it on the page of bank lines posted on 2026-03-02, "
            "then import this file again."
        )
        body = response.get_data(as_text=True)
        assert "1 line(s) recorded" in body
        assert _form_for(body, recorded.id)
        assert db.session.query(StatementImport).count() == 1

        _remove(auth_client, account_id, recorded.id, "2026-03-02")
        again = upload_statement(
            auth_client, account_id, _payload(_REWORDED),
            filename="reworded.csv",
        )

        assert again.request.path == f"/accounts/{account_id}/statements/reconcile"
        assert _toasts(again)[0][1].startswith("Recorded 1 new line(s) from ")
        db.session.expire_all()
        assert _line_on(_MARCH_2).description == (
            "POINT OF SALE DEBIT L340 COFFEE ROASTERS"
        )
        assert db.session.query(BankStatementLine).count() == 2
        assert db.session.query(StatementImport).count() == 2

    def test_a_line_shown_by_three_imports_is_one_remove(self, auth_client, seed_user):
        """Three imports show the coffee: one Remove clears the way.

        Deleting imports cleared it only with the last of the three, taking
        every line they alone held.  The day page names all three files on
        the one line; the Remove leaves all three imports standing, and the
        reworded file is then recorded.
        """
        account_id = seed_user["account"].id
        for name in ("first.csv", "second.csv", "third.csv"):
            upload_statement(auth_client, account_id, _payload(_FIRST), filename=name)
        recorded = _line_on(_MARCH_2)
        assert len(recorded.sightings) == 3

        response = upload_statement(
            auth_client, account_id, _payload(_REWORDED),
            filename="reworded.csv",
        )

        refusal = _assert_refused_onto(response, account_id, "2026-03-02")
        assert refusal.endswith(
            "If the recorded line is the wrong one, remove it on the page of "
            "bank lines posted on 2026-03-02, then import this file again."
        )
        assert "delete" not in refusal
        body = response.get_data(as_text=True)
        for name in ("first.csv", "second.csv", "third.csv"):
            assert body.count(name) == 1, name

        removed = _remove(auth_client, account_id, recorded.id, "2026-03-02")
        assert "The 3 import(s) that showed it stay, each one line fewer." in (
            _toasts(removed)[0][1]
        )
        upload_statement(
            auth_client, account_id, _payload(_REWORDED),
            filename="reworded.csv",
        )

        db.session.expire_all()
        assert db.session.query(StatementImport).count() == 4
        assert _line_on(_MARCH_2).description == (
            "POINT OF SALE DEBIT L340 COFFEE ROASTERS"
        )
        assert len(_line_on(_MARCH_2).sightings) == 1
        assert len(_line_on(date(2026, 3, 3)).sightings) == 4

    def test_two_lines_in_the_way_are_both_named_and_both_must_go(self, auth_client, seed_user):
        """Removing one of two leaves the file refused, naming the other.

        The app holds two same-day 4.75 lines the file no longer states, and
        the file states one it does not hold.  Either recorded line left
        beside it refuses the file, which is why the refusal names both.
        """
        account_id = seed_user["account"].id
        twins = [
            (_MARCH_2, "-4.75", "POINT OF SALE DEBIT L340 STARBUCKS"),
            (_MARCH_2, "-4.75", "POINT OF SALE DEBIT L340 DUNKIN"),
        ]
        upload_statement(auth_client, account_id, _payload(twins))
        restated = _payload([(_MARCH_2, "-4.75", "SOMETHING ELSE ENTIRELY")])

        first = _assert_refused_onto(
            upload_statement(auth_client, account_id, restated, filename="r.csv"),
            account_id, "2026-03-02",
        )
        assert (
            "while it holds 2 lines, 'POINT OF SALE DEBIT L340 STARBUCKS' "
            "and 'POINT OF SALE DEBIT L340 DUNKIN', for that day and amount"
        ) in first
        assert first.endswith(
            "If those 2 recorded lines are the wrong ones, remove all 2 on "
            "the page of bank lines posted on 2026-03-02, then import this "
            "file again."
        )

        [starbucks] = [
            line for line in db.session.query(BankStatementLine)
            if line.description == "POINT OF SALE DEBIT L340 STARBUCKS"
        ]
        _remove(auth_client, account_id, starbucks.id, "2026-03-02")
        second = _assert_refused_onto(
            upload_statement(auth_client, account_id, restated, filename="r.csv"),
            account_id, "2026-03-02",
        )
        assert (
            "while it holds 'POINT OF SALE DEBIT L340 DUNKIN' for that day"
        ) in second
        assert second.endswith(
            "If the recorded line is the wrong one, remove it on the page of "
            "bank lines posted on 2026-03-02, then import this file again."
        )

        _remove(
            auth_client, account_id, _line_on(_MARCH_2).id, "2026-03-02",
        )
        recorded = upload_statement(auth_client, account_id, restated, filename="r.csv")

        assert _toasts(recorded)[0][1].startswith("Recorded 1 new line(s) from ")
        db.session.expire_all()
        assert _line_on(_MARCH_2).description == "SOMETHING ELSE ENTIRELY"
        assert db.session.query(BankStatementLine).count() == 1


class TestAMovedIdLeadsToTheLineHoldingIt:
    """``StatementLineIdMoved``: a source's id now names another day."""

    def test_refused_onto_the_held_day_then_removed_and_imported_again(
        self, auth_client, seed_user,
    ):
        """The card's id ``TRN-881`` on 03-04, then the same id on 03-09.

        The refusal leads to 03-04, the day the id is held on, not 03-09,
        the day the file states it: that is where the line in the way is.
        Removing it takes the id with it, and the file then records the
        line on 03-09 under ``TRN-881``.
        """
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        held_on, stated_on = date(2026, 3, 4), date(2026, 3, 9)
        upload_statement(
            auth_client, card.id,
            ofx.build([ofx.line(held_on, "-12.50", "GROCER 1234",
                                line_id="TRN-881")]),
            source="capital_one_card_ofx", filename="first.ofx",
        )
        moved = ofx.build([
            ofx.line(stated_on, "-12.50", "GROCER 1234", line_id="TRN-881"),
        ])
        recorded = _line_on(held_on)

        response = upload_statement(
            auth_client, card.id, moved,
            source="capital_one_card_ofx", filename="moved.ofx",
        )

        assert _assert_refused_onto(response, card.id, "2026-03-04") == (
            "This file states line id 'TRN-881' on 2026-03-09 for -12.50, "
            "while this source has already shown that id on 2026-03-04 for "
            "-12.50.  Nothing was imported.  A source names one line per id, "
            "so while that line is recorded the app will not record a second "
            "under it.  If the recorded line is the wrong one, remove it on "
            "the page of bank lines posted on 2026-03-04, then import this "
            "file again."
        )
        assert _form_for(response.get_data(as_text=True), recorded.id)

        _remove(auth_client, card.id, recorded.id, "2026-03-04")
        upload_statement(
            auth_client, card.id, moved,
            source="capital_one_card_ofx", filename="moved.ofx",
        )

        db.session.expire_all()
        line = db.session.query(BankStatementLine).one()
        assert line.posted_on == stated_on
        assert [held.external_id for held in db.session.query(LineSourceId)
                .filter(LineSourceId.line_id == line.id)] == ["TRN-881"]


class TestEveryOtherRefusalStaysOnTheStatementsPage:
    """No recorded line stands behind it, so there is no day to lead to."""

    def test_a_wrong_account_file_comes_back_to_the_statements_page(self, auth_client, seed_user):
        """``StatementAccountMismatch`` is repaired on the statements page."""
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_FIRST))

        response = upload_statement(
            auth_client, account_id,
            _payload(_FIRST, account_number="******9999"), filename="w.csv",
        )

        assert response.request.path == f"/accounts/{account_id}/statements"
        toasts = _toasts(response)
        assert [category for category, _ in toasts] == ["danger"]
        assert "has been imported from" in toasts[0][1]
