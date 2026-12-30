"""The page of one day's recorded lines, and the Remove door it posts to.

step#1241, finding#1458, ruling#5281.  The route's own subjects, none of which
the service tests can see: ownership and the account KIND on a destructive
act, the day argument, the validated line id, the unit of work, the
question asked before it (step#7253), and the flash and the event that report
what the act did.
"""

from datetime import date, timedelta
from decimal import Decimal
import logging

from app.extensions import db
from app.models.merchant import Merchant
from app.models.ref import AccountType
from app.models.statement_import import BankStatementLine, StatementImport
from app.services import account_service, statement_match
from app.utils.dates import day_with_year_if_not_this
from app.utils.log_events import EVT_STATEMENT_LINE_REMOVED

from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import all_events
from tests._undo_outcomes import a_match_that_may_not_be_undone
from tests.test_routes._statement_upload import upload_statement
from ._helpers import (
    _a_loan_account,
    _ask_to_remove,
    _form_for,
    _line_on,
    _payload,
    _record_in_a_new_envelope,
    _remove,
    _remove_forms,
    _toasts,
)

#: Two lines on 03-02 and one on 03-03, oldest first as the builder chains.
_DAY_OF_TWO = [
    (date(2026, 3, 2), "-25.00", "POINT OF SALE DEBIT L340 COFFEE"),
    (date(2026, 3, 2), "-12.00", "POINT OF SALE DEBIT L340 BAKERY"),
    (date(2026, 3, 3), "1500.00", "ACH DEPOSIT TOWN OF CLAYTON  PAYROLL"),
]


def _page(client, account_id, day):
    """GET the page of *day*'s lines."""
    return client.get(f"/accounts/{account_id}/statements/lines?day={day}")


class TestTheDaysPage:
    """Every line recorded on one day, each with its imports and its Remove."""

    def test_it_lists_every_line_of_the_day_with_the_imports_that_show_it(
        self, auth_client, seed_user,
    ):
        """Two imports showed the two 03-02 lines; 03-03's is not on the page.

        Each line names both files, and each has one Remove form whose ACTION
        carries the day and which carries its own CSRF token and line id.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO),
                         filename="again.csv")

        response = _page(auth_client, account_id, "2026-03-02")

        assert response.status_code == 200
        body = response.get_data(as_text=True)
        assert "Posted on <span class=\"font-mono\">2026-03-02</span>" in body
        assert "2 line(s) recorded" in body
        assert "POINT OF SALE DEBIT L340 COFFEE" in body
        assert "POINT OF SALE DEBIT L340 BAKERY" in body
        assert "-$25.00" in body
        assert "-$12.00" in body
        assert "PAYROLL" not in body
        assert body.count("statement.csv") == 2
        assert body.count("again.csv") == 2
        forms = _remove_forms(body)
        assert len(forms) == 2
        for form in forms:
            assert (
                f'action="/accounts/{account_id}/statements/lines/remove'
                f'?day=2026-03-02"'
            ) in form
            assert 'name="csrf_token"' in form
        coffee = _line_on(date(2026, 3, 2), "-25.00")
        assert _form_for(body, coffee.id)

    def test_a_day_with_nothing_recorded_says_so(self, auth_client, seed_user):
        """A date, not a row: an empty day is a page, and offers no Remove."""
        upload_statement(auth_client, seed_user["account"].id, _payload(_DAY_OF_TWO))

        response = _page(auth_client, seed_user["account"].id, "2026-03-05")

        assert response.status_code == 200
        body = response.get_data(as_text=True)
        assert (
            "No bank line is recorded as posted on 2026-03-05 for this "
            "account." in body
        )
        assert _remove_forms(body) == EMPTY_LIST

    def test_a_day_that_is_not_a_day_answers_404(self, auth_client, seed_user):
        """Nothing composes this URL by hand, so a bad day is a 404."""
        account_id = seed_user["account"].id
        for query in ("", "?day=", "?day=2026-13-01", "?day=two"):
            response = auth_client.get(
                f"/accounts/{account_id}/statements/lines{query}",
            )
            assert response.status_code == 404, query

    def test_the_kind_gate_answers_404_for_a_loan(self, auth_client, seed_user):
        """A loan has no bank statement: no page, and no door."""
        loan = _a_loan_account(seed_user)
        db.session.commit()

        assert _page(auth_client, loan.id, "2026-03-02").status_code == 404
        assert auth_client.post(
            f"/accounts/{loan.id}/statements/lines/remove?day=2026-03-02",
            data={"line_id": "1"},
        ).status_code == 404

    def test_another_users_account_answers_404_and_their_line_stays(
        self, auth_client, second_auth_client, seed_second_user,
    ):
        """FIRING CONTROL against an IDOR on the read and on the destroy.

        The second user has a real line on 03-03.  Their own client then
        reads it on this page's URL and removes it through this door's URL,
        so the two 404s before that are ownership: never a missing line, and
        never a URL that no longer routes.
        """
        theirs = seed_second_user["account"].id
        upload_statement(second_auth_client, theirs, _payload(_DAY_OF_TWO))
        their_line = _line_on(date(2026, 3, 3)).id

        assert _page(auth_client, theirs, "2026-03-03").status_code == 404
        attempt = auth_client.post(
            f"/accounts/{theirs}/statements/lines/remove?day=2026-03-03",
            data={"line_id": str(their_line)},
        )
        assert attempt.status_code == 404
        db.session.expire_all()
        assert db.session.get(BankStatementLine, their_line) is not None

        # The control: the same two URLs, from the line's owner.
        page = _page(second_auth_client, theirs, "2026-03-03")
        assert page.status_code == 200
        assert _form_for(page.get_data(as_text=True), their_line)
        removed = _remove(second_auth_client, theirs, their_line, "2026-03-03")
        assert [category for category, _ in _toasts(removed)] == ["info"]
        db.session.expire_all()
        assert db.session.get(BankStatementLine, their_line) is None

    def test_another_users_line_through_ones_own_account_is_refused_as_missing(
        self, auth_client, second_auth_client, seed_user, seed_second_user,
    ):
        """The stranger's line id, posted through the caller's own account.

        The account is the caller's, so the route lets them in; the door then
        refuses a line that is not on it in the very sentence an id naming no
        line gets, so the answer says nothing of the stranger's line, which
        stays.
        """
        theirs = seed_second_user["account"].id
        upload_statement(second_auth_client, theirs, _payload(_DAY_OF_TWO))
        their_line = _line_on(date(2026, 3, 3)).id
        no_line = max(
            line.id for line in db.session.query(BankStatementLine)
        ) + 1000
        mine = seed_user["account"].id

        stranger = _ask_to_remove(auth_client, mine, their_line, "2026-03-03")
        missing = _ask_to_remove(auth_client, mine, no_line, "2026-03-03")

        assert stranger.refusal == missing.refusal == (
            "Remove is refused: That bank line is no longer there. Reload the page; nothing "
            "was changed."
        )
        assert stranger.action is missing.action is None
        db.session.expire_all()
        assert db.session.get(BankStatementLine, their_line) is not None
        assert db.session.query(BankStatementLine).count() == 3

    def test_the_statements_page_links_each_recent_day_here(self, auth_client, seed_user):
        """The way in: the recent lines' posted days."""
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))

        body = auth_client.get(
            f"/accounts/{account_id}/statements",
        ).get_data(as_text=True)

        for day in ("2026-03-02", "2026-03-03"):
            assert (
                f'href="/accounts/{account_id}/statements/lines?day={day}"'
            ) in body


class TestTheRemoveDoor:
    """The press: what it removes, what it says, and what it refuses."""

    def test_it_removes_the_line_and_comes_back_to_its_day(self, auth_client, seed_user):
        """Both imports stand; the line and its two sightings go.

        The flash names the line, and the page it lands on is the day's,
        which still lists the 03-02 line the press did not name.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO),
                         filename="again.csv")
        doomed = _line_on(date(2026, 3, 2), "-25.00").id

        response = _remove(auth_client, account_id, doomed, "2026-03-02")

        assert response.status_code == 200
        assert response.request.path == (
            f"/accounts/{account_id}/statements/lines"
        )
        assert response.request.args["day"] == "2026-03-02"
        toasts = _toasts(response)
        assert [category for category, _ in toasts] == ["info"]
        assert toasts[0][1].startswith(
            "Removed the bank line 'POINT OF SALE DEBIT L340 COFFEE' of "
            "-25.00 posted on 2026-03-02.  The 2 import(s) that showed it "
            "stay, each one line fewer."
        )
        body = response.get_data(as_text=True)
        assert "1 line(s) recorded" in body
        assert "POINT OF SALE DEBIT L340 BAKERY" in body
        db.session.expire_all()
        assert db.session.get(BankStatementLine, doomed) is None
        assert db.session.query(BankStatementLine).count() == 2
        assert db.session.query(StatementImport).count() == 2

    def test_the_event_names_the_line_by_id_and_day_and_every_figure(
        self, auth_client, seed_user, caplog,
    ):
        """Emitted after the commit, with the act's own counts.

        One import placed its stated balance over 03-02..03-03, so removing
        the 03-02 line releases that one placement; nothing was matched,
        skipped or named a merchant.  **No wording and no amount**: the log
        has never held what the bank called a line.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        doomed = _line_on(date(2026, 3, 2), "-25.00").id

        with caplog.at_level(
            logging.INFO, logger="app.routes.accounts.statement_lines",
        ):
            _remove(auth_client, account_id, doomed, "2026-03-02")

        removed = [
            record for record in caplog.records
            if getattr(record, "event", None) == EVT_STATEMENT_LINE_REMOVED
        ]
        assert len(removed) == 1
        event = removed[0]
        assert (
            event.user_id, event.account_id, event.line_id, event.posted_on,
            event.imports, event.match_released, event.freed_lines,
            event.rows_removed, event.cash_removed, event.skip_forgotten,
            event.anchors_released, event.merchants_forgotten,
        ) == (
            seed_user["user"].id, account_id, doomed, "2026-03-02",
            1, False, 0, 0, "0.00", False, 1, 0,
        )
        assert not hasattr(event, "description")
        assert not hasattr(event, "amount")

    def test_it_destroys_what_the_review_created_and_both_say_so(self, auth_client, seed_user):
        """Ruling R-GG: the question first, then the receipt.

        The `-$25.00` coffee line is recorded as a purchase in a new
        envelope through the Reconcile door, which creates the purchase and
        the envelope holding it.  Removing the line undoes that match and takes
        both.
        """
        # Dated inside the owner's calendar: a line outside every saved
        # period is never offered as creatable.
        inside = seed_user["bootstrap_period"].start_date + timedelta(days=2)
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(entries=[
            (inside, "-25.00", "POINT OF SALE DEBIT L340 COFFEE"),
        ]))
        line = db.session.query(BankStatementLine).one()
        line_id = line.id
        _record_in_a_new_envelope(
            auth_client, account_id, line,
            seed_user["categories"]["Groceries"].id,
        )
        db.session.expire_all()
        assert len(all_events()) == 1

        day = day_with_year_if_not_this(inside)
        asked = _ask_to_remove(auth_client, account_id, line_id, inside)
        assert (asked.title, asked.button) == ("Remove this bank line?", "Remove the line")
        assert asked.facts == [
            f"This removes the bank's {day} -$25.00 line, POINT OF SALE DEBIT L340 COFFEE, and "
            f"undoes the match on it.",
        ]
        assert asked.groups == {"Removed": [
            ("Coffee: POINT OF SALE DEBIT L340 COFFEE", "$25.00", "This match made the purchase."),
            ("Coffee, its envelope", "", "This match made it, and nothing else is in it."),
        ]}
        assert asked.is_danger

        response = _remove(auth_client, account_id, line_id, inside)

        message = _toasts(response)[0][1]
        assert (
            "The accepted match naming it was undone.  Coffee: POINT OF SALE DEBIT L340 COFFEE "
            "($25.00) and the Coffee envelope are removed." in message
        )
        db.session.expire_all()
        assert not all_events()
        assert db.session.query(BankStatementLine).count() == 0

    def test_a_blocked_removal_is_refused_when_it_is_asked(
        self, auth_client, seed_user, seed_periods,
    ):
        """A match that may not be undone refuses the whole act.

        The $10.00 rent would be left waiting to be paid on books that open the day it is due.
        The press is answered with why, with no list and no button, and nothing is changed.
        """
        account, line, _, _ = a_match_that_may_not_be_undone(seed_user, seed_periods)
        line_id, posted_on = line.id, line.posted_on

        asked = _ask_to_remove(auth_client, account.id, line_id, posted_on)

        assert asked.title == "Nothing was changed"
        assert asked.refusal.startswith("Remove is refused: ")
        assert "would leave it unpaid, and that is refused" in asked.refusal
        assert (asked.groups, asked.action) == (EMPTY_DICT, None)
        db.session.expire_all()
        assert db.session.get(BankStatementLine, line_id) is not None
        assert len(all_events()) == 1

    def test_a_line_on_another_of_the_owners_accounts_is_refused(self, auth_client, seed_user):
        """Ownership of the ACCOUNT is not ownership of the LINE.

        The route proves the account in the URL; only the service can say
        the line is on THAT account.
        """
        checking_type = (
            db.session.query(AccountType).filter_by(name="Checking").one()
        )
        second = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=checking_type.id,
                name="Second Checking",
                anchor_balance=Decimal("0.00"),
                observed_on=seed_user["bootstrap_period"].start_date,
            )
        )
        db.session.commit()
        upload_statement(auth_client, seed_user["account"].id, _payload(_DAY_OF_TWO))
        mine = _line_on(date(2026, 3, 3)).id

        asked = _ask_to_remove(auth_client, second.id, mine, "2026-03-03")

        assert "That bank line is no longer there." in asked.refusal
        assert db.session.query(BankStatementLine).count() == 3

    def test_a_missing_or_non_row_id_is_refused_by_the_schema(self, auth_client, seed_user):
        """``RowId``: a padded id is the REAL one, refused rather than read."""
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        real = _line_on(date(2026, 3, 3)).id

        missing = auth_client.post(
            f"/accounts/{account_id}/statements/lines/remove?day=2026-03-03",
            data={}, follow_redirects=True,
        )
        padded = _ask_to_remove(auth_client, account_id, f" {real} ", "2026-03-03")

        assert "Which bank line do you want to remove?" in (
            missing.get_data(as_text=True)
        )
        assert padded.action is None and padded.refusal is not None
        assert db.session.query(BankStatementLine).count() == 3

    def test_a_missing_day_answers_404_and_removes_nothing(self, auth_client, seed_user):
        """The day is where every outcome lands, read before the act."""
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        real = _line_on(date(2026, 3, 3)).id

        response = auth_client.post(
            f"/accounts/{account_id}/statements/lines/remove",
            data={"line_id": str(real)},
        )

        assert response.status_code == 404
        assert db.session.query(BankStatementLine).count() == 3


class TestTheQuestionAndTheReceiptNameOnlyWhatGoes:
    """Each clause is the act's own count, PRESENT where it goes and ABSENT
    where it does not: a clause rendered unconditionally would read "0" on
    every press, and a presence-only assertion passes against that."""

    def test_a_skipped_line_says_its_answer_goes(self, auth_client, seed_user):
        """The skip goes with its line, and both say so."""
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        line_id = _line_on(date(2026, 3, 3)).id
        statement_match.skip_line(line_id, seed_user["user"].id, account_id)
        db.session.commit()

        asked = _ask_to_remove(auth_client, account_id, line_id, "2026-03-03")
        assert "You had skipped it, and that answer goes with it." in asked.also

        message = _toasts(
            _remove(auth_client, account_id, line_id, "2026-03-03"),
        )[0][1]
        assert "You had skipped it, and that answer went with it." in message

    def test_a_merchant_only_it_names_is_said_to_be_forgotten(self, auth_client, seed_user):
        """SECU names a merchant in parentheses; only the 03-02 line does."""
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload([
            (date(2026, 3, 2), "-25.00",
             "POINT OF SALE DEBIT L340 COFFEE (Big Cheese Clayton)"),
            (date(2026, 3, 3), "1500.00", "ACH DEPOSIT TOWN OF CLAYTON"),
        ]))
        assert db.session.query(Merchant).count() == 1
        line_id = _line_on(date(2026, 3, 2)).id

        asked = _ask_to_remove(auth_client, account_id, line_id, "2026-03-02")
        assert (
            "It also forgets 1 merchant only this line names and you have no rule for."
        ) in asked.also

        message = _toasts(
            _remove(auth_client, account_id, line_id, "2026-03-02"),
        )[0][1]
        assert (
            "1 merchant(s) were forgotten: nothing else named them and you "
            "had stated no rule for them." in message
        )
        assert db.session.query(Merchant).count() == 0

    def test_a_balance_worked_out_over_its_day_is_said_to_be_released(
        self, auth_client, seed_user,
    ):
        """The import's own balance, placed on 03-03, rests on 03-02's lines.

        The 03-02 line is the one removed, so a sentence naming the day the
        balance was PLACED would say 03-03, which is not the line's day: the
        sentence names the line's day as what it was worked out over.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        line_id = _line_on(date(2026, 3, 2), "-12.00").id

        asked = _ask_to_remove(auth_client, account_id, line_id, "2026-03-02")
        assert (
            "It also releases 1 checked balance worked out over that day's lines, so the "
            "account has no checked balance from them until a later import places one."
        ) in asked.also

        message = _toasts(
            _remove(auth_client, account_id, line_id, "2026-03-02"),
        )[0][1]
        assert (
            "1 checked balance(s) had been worked out over 2026-03-02's "
            "lines, so they were released" in message
        )

    def test_a_line_nothing_rests_on_says_none_of_them(self, auth_client, seed_user):
        """The ABSENT half of every clause above, and of the match's.

        The file's one placed balance rests on 03-02's lines, so removing the
        coffee line first releases it; nothing standing then rests on 03-03,
        and its line is unmatched, unskipped and names no merchant -- each
        asserted rather than assumed.
        """
        account_id = seed_user["account"].id
        upload_statement(auth_client, account_id, _payload(_DAY_OF_TWO))
        assert db.session.query(Merchant).count() == 0
        first = _toasts(_remove(
            auth_client, account_id,
            _line_on(date(2026, 3, 2), "-25.00").id, "2026-03-02",
        ))[0][1]
        assert "1 checked balance(s) had been worked out over" in first
        line_id = _line_on(date(2026, 3, 3)).id

        asked = _ask_to_remove(auth_client, account_id, line_id, "2026-03-03")
        message = _toasts(
            _remove(auth_client, account_id, line_id, "2026-03-03"),
        )[0][1]

        # The coverage sentence is in every question and receipt, since every
        # removal does it (ruling#5438).
        day = day_with_year_if_not_this(date(2026, 3, 3))
        assert (asked.facts, asked.groups, asked.also) == (
            [f"This removes the bank's {day} $1,500.00 line, ACH DEPOSIT TOWN OF CLAYTON "
             f"PAYROLL."],
            EMPTY_DICT,
            [f"The import that shows this line stays, one line shorter, and no longer covers "
             f"{day} until you import a file that does.",
             "To get the line back, import a file that shows it."],
        )
        for clause in ("accepted match", "removed with it", "skipped",
                       "checked balance", "merchant"):
            assert clause not in message, clause
        assert message == (
            "Removed the bank line 'ACH DEPOSIT TOWN OF CLAYTON  PAYROLL' of "
            "+1,500.00 posted on 2026-03-03.  The 1 import(s) that showed it "
            "stay, each one line fewer.  Each of them no longer covers "
            "2026-03-03 until you import a file that covers it, so none of "
            "them carries the bank's balance across that day."
        )
