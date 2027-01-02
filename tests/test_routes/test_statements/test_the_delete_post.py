"""The delete door, and no link on the page reaching the retiring queue."""

from datetime import date, timedelta
from decimal import Decimal
import logging
import re

from app.extensions import db
from app.models.account import Account
from app.models.merchant import Merchant
from app.models.ref import AccountType
from app.models.statement_import import AccountExternalIdentity, BankStatementLine, StatementImport
from app.models.transaction import Transaction
from app.models.user import User, UserSettings
from app.services import account_service, auth_service, statement_match
from app.services.balance_at import BalanceContext
from app.utils.dates import day_with_year_if_not_this
from app.utils.log_events import EVT_STATEMENT_IMPORT_DELETED
from tests import _csv_builder as build
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import all_events
from tests._filed_lines import an_envelope, an_unexplained_outflow, filed_by
from tests._match_submission import a_submission
from tests._statement_rows import a_rule
from tests._test_helpers import create_settled_cash_transaction
from tests._undo_outcomes import a_match_that_may_not_be_undone
from tests._undo_question import ask, press, undo
from tests.test_routes._statement_upload import upload_statement

from ._helpers import (
    _placed_on,
    _payload,
    _flash_toasts,
    _delete_form,
    _a_loan_account,
    _record_in_a_new_envelope,
)


class TestTheDeletePost:
    """The UNDO door, end to end through HTTP (plan step X-f6a-4).

    The route's own subjects, none of which the service test can see: OWNERSHIP
    on a DESTRUCTIVE act, the validated id, the unit of work, and the flash
    that reports what was actually removed.
    """

    def _ask(self, client, account_id, import_id):
        """Press Delete, and return the question it is answered with."""
        return ask(client, f"/accounts/{account_id}/statements/delete", import_id=import_id)

    def _delete(self, client, account_id, import_id):
        """Press Delete, then the question's own button."""
        return undo(client, f"/accounts/{account_id}/statements/delete", import_id=import_id)

    def test_it_deletes_the_import_and_reports_what_went(self, auth_client, seed_user):
        """The happy path, with the counts in the flash."""
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        assert response.status_code == 200
        body = response.get_data(as_text=True)
        assert "Deleted the import of" in body
        assert "2 bank line(s)" in body
        assert db.session.query(StatementImport).count() == 0
        assert db.session.query(BankStatementLine).count() == 0

    def test_the_flash_says_how_many_skips_went_with_the_lines(self, auth_client, seed_user):
        """Plan step ``bank_import:X-gj-4a``, ruling **bank_import:R-JG**.

        A skip goes with its line rather than refusing the delete, so what the
        owner loses is answers they already gave -- and re-importing the same
        span asks about those lines again.  **The service counting it is not
        enough**: ``ImportRemoval.anchors_released`` was computed, tested at
        the service tier and rendered by NO surface from 2026-08-23 until plan
        step ``bank_import:X-gi-4`` (finding **N-470**), while its own
        docstring said it was "reported rather than silent" -- exactly the
        state this case exists to keep the skip count out of, and the four
        cases below it now keep the other two figures out of as well.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()
        line = db.session.query(BankStatementLine).order_by(
            BankStatementLine.id,
        ).first()
        statement_match.skip_line(
            line.id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.commit()

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        # **Read out of the TOAST, not out of the page** (``_flash_toasts``).
        # The imports table renders each evidence sentence in a ``title``
        # attribute, so a bare ``in body`` has passed here against a receipt
        # that said nothing at all -- and the 2026-08-23 review measured that
        # flipping every category to ``success`` left all 32 cases of the one
        # file these parts were split from green.  Named by adversarial
        # test-quality review 2026-09-02.
        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "1 line(s) you had skipped went with them" in message
            for _, message in toasts
        )
        assert [category for category, _ in toasts] == ["info"]

    def test_the_flash_says_nothing_about_skips_when_none_went(self, auth_client, seed_user):
        """The clause is conditional, so an ordinary delete does not mention it.

        Paired with the case above deliberately: a sentence rendered
        unconditionally would read "0 line(s) you had skipped went with them"
        on every delete, which is the noise every other clause on this receipt
        is written to avoid.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert toasts, "the delete should still have flashed its receipt"
        assert not any("you had skipped" in message for _, message in toasts)

    def test_the_flash_says_how_many_placements_it_released(self, auth_client, seed_user):
        """Plan step ``bank_import:X-gi-4``, finding **N-470**.

        A later import, opening the day after the first ends, placed its
        stated balance at the end of a stretch of days that
        included the lines this delete removes, so that placement is released
        with them (``release_anchors_from``) and the account holds no checked
        balance from it.  ``ImportRemoval.anchors_released`` said of itself
        that it was "reported rather than silent" while no surface read it;
        this case is the surface.  The count is of OTHER imports: the deleted
        import's own placement goes with its row and is not among them, which
        is why one import alone (the case below) says nothing.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        first = db.session.query(StatementImport).one()
        upload_statement(
            auth_client, seed_user["account"].id,
            build.build(build.chained("1575.00", [
                (date(2026, 3, 4), "-10.00", "POINT OF SALE DEBIT L340 X"),
            ])),
            filename="later.csv",
        )
        later = db.session.query(StatementImport).filter(
            StatementImport.id != first.id,
        ).one()
        assert _placed_on(seed_user["account"].id, later.id) == date(2026, 3, 4)

        response = self._delete(
            auth_client, seed_user["account"].id, first.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "1 other import(s) had placed a stated balance on these lines"
            in message
            for _, message in toasts
        )
        assert [category for category, _ in toasts] == ["info"]
        db.session.expire_all()
        assert _placed_on(seed_user["account"].id, later.id) is None

    def test_the_flash_says_nothing_about_placements_when_none_went(self, auth_client, seed_user):
        """The clause is conditional: one import's delete releases no other.

        Paired with the case above for the reason the skip pair is: rendered
        unconditionally the receipt would read "0 other import(s) had placed"
        on every delete.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert toasts, "the delete should still have flashed its receipt"
        assert not any(
            "had placed a stated balance" in message for _, message in toasts
        )

    def test_the_flash_says_how_many_merchants_it_forgot(self, auth_client, seed_user):
        """Plan step ``bank_import:X-gi-4``, finding **N-470**.

        A merchant no surviving line names and no standing rule answers for
        is swept with the import (plan step ``bank_import:X-gd-1``), and the
        receipt says how many.  **One of the two is ANSWERED here**, so the
        sentence's figure is the sweep's own and not a count of the merchants
        the file named: a receipt reading the latter would say 2.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload([
            (date(2026, 3, 2), "-25.00",
             "POINT OF SALE DEBIT L340 COFFEE (Big Cheese Clayton)"),
            (date(2026, 3, 4), "-40.81",
             "POINT OF SALE DEBIT L340 FOOD LION (Food Lion)"),
        ]))
        recorded = db.session.query(StatementImport).one()
        assert db.session.query(Merchant).count() == 2
        a_rule(seed_user, "Food Lion")
        db.session.commit()

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "1 merchant(s) were forgotten: nothing else named them and you "
            "had stated no rule for them" in message
            for _, message in toasts
        )
        assert [category for category, _ in toasts] == ["info"]
        assert [row.name for row in db.session.query(Merchant).all()] == [
            "Food Lion",
        ]

    def test_the_flash_says_nothing_about_merchants_when_none_went(self, auth_client, seed_user):
        """The clause is conditional: a file naming no merchant forgets none.

        ``_payload``'s default lines carry no parenthesised merchant, which is
        how SECU names one, so the import records no merchant row and the
        delete has none to sweep -- asserted rather than assumed, because a
        fixture that quietly did name one would make this case pass for the
        wrong reason.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()
        assert db.session.query(Merchant).count() == 0

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert toasts, "the delete should still have flashed its receipt"
        assert not any(
            "were forgotten" in message for _, message in toasts
        )

    def test_the_event_carries_the_two_figures_the_receipt_gained(
        self, auth_client, seed_user, caplog,
    ):
        """The forensic record names both, and with the act's own values.

        **N-470** measured ``anchors_released`` and ``merchants_forgotten``
        absent from the door's ``log_event`` kwargs as well as from the flash,
        and the event is the record of the one act in this package that
        DESTROYS.  The world is the two-import one above -- one placement
        released, no merchant named -- so both values are graded, and a zero
        is graded as a zero rather than as an absence.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        first = db.session.query(StatementImport).one()
        upload_statement(
            auth_client, seed_user["account"].id,
            build.build(build.chained("1575.00", [
                (date(2026, 3, 4), "-10.00", "POINT OF SALE DEBIT L340 X"),
            ])),
            filename="later.csv",
        )

        with caplog.at_level(
            logging.INFO, logger="app.routes.accounts.statements",
        ):
            self._delete(auth_client, seed_user["account"].id, first.id)

        deleted = [
            record for record in caplog.records
            if getattr(record, "event", None) == EVT_STATEMENT_IMPORT_DELETED
        ]
        assert len(deleted) == 1
        assert deleted[0].anchors_released == 1
        assert deleted[0].merchants_forgotten == 0

    def test_the_question_says_the_placements_the_delete_releases(
        self, auth_client, seed_user,
    ):
        """Plan step ``bank_import:X-gr``, finding **BI-490**.

        The developer ruled 2026-09-11 that the question says the two
        figures the receipt reports.  Same world as the receipt case above:
        deleting the FIRST import releases the later one's placement, so the
        first's question says so and the later's -- whose delete releases
        nothing -- does not.  Then the delete runs and the receipt says the same.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        first = db.session.query(StatementImport).one()
        upload_statement(
            auth_client, seed_user["account"].id,
            build.build(build.chained("1575.00", [
                (date(2026, 3, 4), "-10.00", "POINT OF SALE DEBIT L340 X"),
            ])),
            filename="later.csv",
        )
        later = db.session.query(StatementImport).filter(
            StatementImport.id != first.id,
        ).one()

        released = (
            "It also releases the checked balance 1 other import had placed on these lines, so "
            "the account has no checked balance from them until a later import places one."
        )
        assert released in self._ask(auth_client, seed_user["account"].id, first.id).also
        assert not any(
            "checked balance" in said
            for said in self._ask(auth_client, seed_user["account"].id, later.id).also
        )

        response = self._delete(
            auth_client, seed_user["account"].id, first.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "1 other import(s) had placed a stated balance on these lines"
            in message
            for _, message in toasts
        )

    def test_the_question_says_the_merchants_the_delete_forgets(
        self, auth_client, seed_user,
    ):
        """The other figure, same ruling, same world as the receipt's case.

        Two merchants named, one answered for: the question says ONE, and
        the receipt afterwards says the same one.  A question counting the
        merchants the file named would say two.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload([
            (date(2026, 3, 2), "-25.00",
             "POINT OF SALE DEBIT L340 COFFEE (Big Cheese Clayton)"),
            (date(2026, 3, 4), "-40.81",
             "POINT OF SALE DEBIT L340 FOOD LION (Food Lion)"),
        ]))
        recorded = db.session.query(StatementImport).one()
        a_rule(seed_user, "Food Lion")
        db.session.commit()

        assert (
            "It also forgets 1 merchant nothing else names and you have no rule for."
        ) in self._ask(auth_client, seed_user["account"].id, recorded.id).also

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "1 merchant(s) were forgotten" in message for _, message in toasts
        )

    def test_the_question_says_nothing_about_either_when_neither_would_go(
        self, auth_client, seed_user,
    ):
        """Both clauses are conditional, paired with the two cases above.

        One import naming no merchant: its delete releases no other
        placement and forgets no merchant, so neither sentence is in its
        question -- written unconditionally each would promise a zero.  No match
        is on its lines, so nothing is listed and no undo is spoken of.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()
        assert db.session.query(Merchant).count() == 0

        asked = self._ask(auth_client, seed_user["account"].id, recorded.id)

        assert asked.title == "Delete the import of statement.csv?"
        assert asked.button == "Delete the import"
        assert asked.facts == ["This removes the 2 bank lines only this file shows."]
        assert asked.groups == EMPTY_DICT
        assert asked.also == [
            "This is the last import from that source, so the app also forgets which bank "
            "account it is, and the next import learns it again.",
            "To get the lines back, import the file again.",
        ]

    def test_a_re_imports_question_removes_nothing(self, auth_client, seed_user):
        """Two imports of one file: each question says no line goes.

        Plan step ``bank_import:X-f6b-1``, ruling **R-BI10**: both imports
        sighted both lines, so neither holds one alone and deleting either
        removes none.  The FIRST import's ``recorded_count`` is still 2 --
        which is what its confirmation printed before that step, and what
        the delete would not have done.  Found by adversarial review
        2026-09-18.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        upload_statement(
            auth_client, seed_user["account"].id, _payload(),
            filename="again.csv",
        )
        first, again = (
            db.session.query(StatementImport).order_by(StatementImport.id).all()
        )

        for doomed in (first, again):
            asked = self._ask(auth_client, seed_user["account"].id, doomed.id)
            assert asked.facts == [
                "Your other imports show every bank line in this file, so none is removed.",
            ]
            assert asked.also == EMPTY_LIST

    def test_the_page_offers_the_control_and_works_nothing_out_ahead(self, auth_client, seed_user):
        """The page has the button and no figure of its own: the press asks (step#7253)."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )

        body = response.get_data(as_text=True)
        assert "/statements/delete" in body
        assert "data-confirm" not in _delete_form(body)
        # **The CSRF token is asserted INSIDE THE DELETE FORM**, not merely
        # somewhere on the page.  The suite sets `WTF_CSRF_ENABLED` False, so
        # a form that lost its token passes every functional test here while
        # 400ing in production -- which is why the project asserts the markup
        # (`test_loan/`, `test_security_event_banner.py`).  A first version of
        # this assertion looked for the token anywhere in the body and PASSED
        # with the delete form's token deleted, because the upload form on the
        # same page carries one; measured by planting it 2026-08-20.
        assert 'name="csrf_token"' in _delete_form(body)

    def test_it_says_which_matches_it_would_undo(self, auth_client, seed_user):
        """How many end, and what the coffee he paid goes back to: the amount and day he gave."""
        upload_statement(auth_client, seed_user["account"].id, _payload())
        line = db.session.query(BankStatementLine).first()
        txn = create_settled_cash_transaction(
            seed_user, seed_user["bootstrap_period"],
            Decimal("25.00"), settled_on=line.posted_on, name="Coffee",
        )
        db.session.flush()
        scope = statement_match.ReviewScope.build(
            BalanceContext.build(seed_user["user"].id), seed_user["account"].id,
        )
        statement_match.accept_match(
            a_submission(scope, line=line, transactions=[txn]),
            scope, filed_at_import=False,
        )
        db.session.commit()

        recorded = db.session.query(StatementImport).one()
        asked = self._ask(auth_client, seed_user["account"].id, recorded.id)

        assert asked.facts == [
            "This removes the 2 bank lines only this file shows, and undoes the 1 match on them.",
        ]
        assert asked.groups == {"Back to what you entered": [(
            "Coffee", f"$25.00, paid {day_with_year_if_not_this(line.posted_on)}",
            "The same amount and day as the bank's line.",
        )]}

    def test_it_destroys_what_was_created_from_those_lines_and_says_so(
        self, auth_client, seed_user,
    ):
        """Plan step **bank_import:X-f6f**, ruling **R-GG**, amending R-GB.

        A row created from one of these lines exists only because that line
        did, so destroying the line while keeping it leaves a movement in
        the books that nothing accounts for.  It goes with the line -- which
        means this act MOVES MONEY where R-GB said it could not, and both
        the question and the receipt name it and its figure.

        Driven through the two real POSTs: import, record the `-$25.00` coffee
        line as a purchase in a new envelope, then delete the import.
        """
        # **Dated INSIDE the owner's own calendar**, unlike the module's
        # default fixture: recording a line as a purchase resolves the pay
        # period it is BUDGETED in, so a line outside every saved period is
        # never offered as creatable and this case would silently test nothing.
        inside = seed_user["bootstrap_period"].start_date + timedelta(days=2)
        upload_statement(auth_client, seed_user["account"].id, _payload(entries=[
            (inside, "-25.00", "POINT OF SALE DEBIT L340 COFFEE"),
            (inside + timedelta(days=1), "1500.00",
             "ACH DEPOSIT TOWN OF CLAYTON  PAYROLL"),
        ]))
        line = db.session.query(BankStatementLine).filter(
            BankStatementLine.amount < 0,
        ).one()
        _record_in_a_new_envelope(
            auth_client, seed_user["account"].id, line,
            seed_user["categories"]["Groceries"].id,
        )
        db.session.expire_all()
        assert len(all_events()) == 1, (
            "the recording must really have happened, or the delete below "
            "proves nothing"
        )

        # The QUESTION says it first.
        recorded = db.session.query(StatementImport).one()
        asked = self._ask(auth_client, seed_user["account"].id, recorded.id)
        assert asked.groups == {"Removed": [
            ("Coffee: POINT OF SALE DEBIT L340 COFFEE", "$25.00", "This match made the purchase."),
            ("Coffee, its envelope", "", "This match made it, and nothing else is in it."),
        ]}
        assert asked.is_danger

        response = press(auth_client, asked)

        [(_, receipt)] = _flash_toasts(response.get_data(as_text=True))
        assert (
            "Coffee: POINT OF SALE DEBIT L340 COFFEE ($25.00) and the Coffee envelope are removed."
        ) in receipt
        db.session.expire_all()
        assert not all_events()
        assert db.session.query(Transaction).filter(
            Transaction.name == "Coffee",
        ).count() == 0

    def test_a_blocked_delete_says_so_instead_of_naming_a_destruction(
        self, auth_client, seed_user, seed_periods,
    ):
        """Found by adversarial security review 2026-08-24, in one edit.

        One match that may not be undone takes the WHOLE import delete down, so
        an import holding one cannot be deleted at all: the press is answered
        with why, no list and no button.  Here undoing the $10.00 rent's match
        would leave it waiting to be paid on books that open the day it is due.
        """
        account, _, _, _ = a_match_that_may_not_be_undone(seed_user, seed_periods)

        recorded = db.session.query(StatementImport).one()

        asked = self._ask(auth_client, account.id, recorded.id)

        assert asked.title == "Nothing was changed"
        assert asked.refusal.startswith("Delete is refused: ")
        assert "would leave it unpaid, and that is refused" in asked.refusal
        assert (asked.groups, asked.action) == (EMPTY_DICT, None)
        db.session.expire_all()
        assert db.session.query(StatementImport).count() == 1

    def test_an_import_whose_review_created_nothing_says_nothing(self, auth_client, seed_user):
        """The control: the receipt speaks of no match and no item where none was undone."""
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()

        response = self._delete(auth_client, seed_user["account"].id, recorded.id)

        [(_, receipt)] = _flash_toasts(response.get_data(as_text=True))
        assert "undone" not in receipt and "removed" not in receipt

    def test_the_flash_names_the_matches_and_the_pairing_it_removed(self, auth_client, seed_user):
        """Both conditional arms of the report, which had no test.

        A destructive act whose report is one word leaves the owner unable to
        tell a no-op from a much larger removal -- and this one reaches past
        the import itself, releasing matches and clearing the bank pairing.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())
        recorded = db.session.query(StatementImport).one()

        response = self._delete(
            auth_client, seed_user["account"].id, recorded.id,
        )

        body = response.get_data(as_text=True)
        assert "This was the last import for this account from that source" in body
        assert "the app no longer records which bank account it is" in body

    def test_the_kind_gate_answers_404_for_a_loan(self, auth_client, seed_user):
        """A loan has no bank statement, so it has no import to delete.

        The gate is `load_cash_account_or_404`, and this project has already
        paid twice for a sibling route being written without it -- the GET and
        the import POST both assert it, and the door that DESTROYS was added
        without joining them.  Adversarial security review 2026-08-20.
        """
        loan = _a_loan_account(seed_user)

        response = auth_client.post(
            f"/accounts/{loan.id}/statements/delete",
            data={"import_id": "1"},
        )

        assert response.status_code == 404

    def test_another_users_import_answers_404(self, auth_client, seed_user):
        """FIRING CONTROL against an IDOR on a destructive act.

        The delete is decorated independently of the read and the import, so
        neither of those being right proves anything about this one -- and
        this is the door that DESTROYS.
        """
        stranger = User(
            email="stranger2@shekel.local",
            password_hash=auth_service.hash_password("otherpass"),
            display_name="Stranger Two",
        )
        db.session.add(stranger)
        db.session.flush()
        db.session.add(UserSettings(user_id=stranger.id))
        db.session.flush()

        theirs = Account(
            user_id=stranger.id,
            account_type_id=seed_user["account"].account_type_id,
            name="Stranger Checking Two",
        )
        db.session.add(theirs)
        db.session.flush()
        upload_statement(auth_client, seed_user["account"].id, _payload())
        mine = db.session.query(StatementImport).one()

        response = auth_client.post(
            f"/accounts/{theirs.id}/statements/delete",
            data={"import_id": str(mine.id)},
        )

        assert response.status_code == 404
        assert db.session.query(BankStatementLine).count() == 2

    def test_an_import_on_another_of_the_owners_accounts_is_refused(self, auth_client, seed_user):
        """Ownership of the ACCOUNT is not ownership of the IMPORT.

        The decorator proves the caller owns the account in the URL; only the
        service can say the import belongs to THAT account.  Without that arm a
        single owner could delete one account's statements through another
        account's door.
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
        db.session.flush()
        upload_statement(auth_client, seed_user["account"].id, _payload())
        mine = db.session.query(StatementImport).one()

        asked = self._ask(auth_client, second.id, mine.id)

        assert "no longer there" in asked.refusal
        assert db.session.query(BankStatementLine).count() == 2

    def test_a_missing_id_is_refused_by_the_schema(self, auth_client, seed_user):
        """The validated-input discipline, not a bare ``request.form.get``."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        response = auth_client.post(
            f"/accounts/{seed_user['account'].id}/statements/delete",
            data={},
            follow_redirects=True,
        )

        assert "Which import do you want to delete?" in response.get_data(
            as_text=True,
        )
        assert db.session.query(BankStatementLine).count() == 2

    def test_a_non_row_id_is_refused_rather_than_coerced(self, auth_client, seed_user):
        """``RowId``, not ``fields.Integer`` (finding N-141).

        ``Integer`` reads ``' 12 '``, ``'+12'``, ``'007'`` and ``'0'`` as ids,
        two of which name no row at all -- on a door that destroys.  The
        padded id is the REAL one, so this case cannot pass by naming a row
        that does not exist.
        """
        upload_statement(auth_client, seed_user["account"].id, _payload())

        recorded = db.session.query(StatementImport).one()
        asked = self._ask(
            auth_client, seed_user["account"].id, f" {recorded.id} ",
        )

        assert asked.action is None and asked.refusal is not None
        assert db.session.query(BankStatementLine).count() == 2

    def test_a_refused_delete_leaves_the_pairing_alone(self, auth_client, seed_user):
        """The unit of work is the request, asserted through a real one."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        assert self._ask(auth_client, seed_user["account"].id, 999999).refusal is not None

        assert db.session.query(AccountExternalIdentity).count() == 1
        assert db.session.query(BankStatementLine).count() == 2


class TestNoLinkHereReachesTheRetiringQueue:
    """Plan step ``bank_import:X-gi-1``.

    Three links on this page opened ``accounts.review_statements``, and plan
    step ``bank_import:X-gi-2`` deletes that endpoint.  **The URL is what is
    asserted and not the link TEXT**, because a repoint that left one
    ``url_for`` behind would raise ``BuildError`` at render time on the day
    that step lands -- a 500 on the import screen, found by a person rather
    than by this suite.

    **Asserted over a page with acts staged on it**, because two of the three
    links are inside sections that render only where the account has something
    to show: an absence assertion over a bare page is satisfied by rendering
    neither the link nor the section it lives in, which is why the first case
    here grades the staging.
    """

    def _a_page_with_the_filed_section_rendered(self, auth_client, seed_user):
        """Return the statements page with its rule-filed section populated.

        Returns:
            The rendered page, as text.
        """
        envelope = an_envelope(seed_user)
        line = an_unexplained_outflow(seed_user, merchant="Amazon")
        db.session.commit()
        filed_by(seed_user, line, envelope, by_rule=True)
        db.session.commit()

        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )
        assert response.status_code == 200
        return response.get_data(as_text=True)

    def test_the_rule_filed_section_really_rendered(self, auth_client, seed_user):
        """The staging the absence assertions below are quantified over."""
        page = self._a_page_with_the_filed_section_rendered(
            auth_client, seed_user,
        )

        assert "Undoing one removes the" in page, (
            "the rule-filed footer did not render, so this class's absence "
            "assertions would be quantified over a page without it"
        )

    def test_no_url_on_the_page_names_the_review_queue(self, auth_client, seed_user):
        """The repoint, read off the URLs the page actually emits."""
        page = self._a_page_with_the_filed_section_rendered(
            auth_client, seed_user,
        )
        queue = f"/accounts/{seed_user['account'].id}/statements/review"

        assert f'href="{queue}"' not in page, (
            "a link on the statements page still opens the review queue, "
            "which bank_import:X-gi-2 deletes"
        )

    def test_the_three_of_them_lead_to_the_reconcile_page(self, auth_client, seed_user):
        """Where they go now, and how many there are.

        The header's *Review matches* button was DELETED rather than
        repointed: the primary button beside it already opens the page that
        does the queue's job, so a repoint would have put two controls on one
        header leading to one URL.  The banner's *waits on ...
        for you to accept it* and the rule-filed footer's *puts the bank line
        back on ... to answer* are the two that were repointed.
        **A COUNT and not three presence checks**, because a presence check
        passes just as well against the duplicate button the deletion exists
        to prevent.
        """
        page = self._a_page_with_the_filed_section_rendered(
            auth_client, seed_user,
        )
        reconcile = f"/accounts/{seed_user['account'].id}/statements/reconcile"
        bare = page.count(f'href="{reconcile}"')

        assert bare == 3, (
            f"expected the Reconcile button and the two repointed sentences "
            f"pointing at the page itself; found {bare}"
        )
        assert re.search(
            r"Reconcile\s+page</a> for you to accept it", page,
        ), "the import banner's sentence does not lead to Reconcile"
        assert re.search(
            r"Reconcile\s+page</a> to answer; the Undo itself leaves you here", page,
        ), "the rule-filed footer's sentence does not lead to Reconcile"
