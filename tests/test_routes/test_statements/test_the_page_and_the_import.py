"""The statements page and its import door: the page reads for its owner, another user's account is
refused, and the import POST.
"""

from datetime import date
from decimal import Decimal
from io import BytesIO
import re

import pytest

from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine, StatementImport
from app.models.user import User, UserSettings
from app.services import auth_service
from tests import _csv_builder as build, _ofx_builder as ofx
from tests._events import Plan, all_events, events_of, matches, undone_by
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_rule
from tests._test_helpers import create_account_of_type, create_custom_debt
from tests._undo_question import undo
from tests._bank_page import BankPage
from tests.test_routes._statement_upload import upload_statement

from ._helpers import _ENTRIES, _payload, _flash_toasts


def _statements_page(client, account_id):
    """Return the statements page of one account, which an import no longer lands on."""
    return client.get(f"/accounts/{account_id}/statements").get_data(as_text=True)


def _file_a_coffee(client, seed_user):
    """Import one $25.00 coffee whose store has a standing rule, and return the answer."""
    envelope = a_transaction(seed_user, name="Groceries", amount="500.00", is_envelope=True)
    a_rule(seed_user, "Coffee", template_id=envelope.template_id)
    db.session.commit()
    return upload_statement(client, seed_user["account"].id, _payload(entries=[
        (date(2024, 1, 8), "-25.00", "POINT OF SALE DEBIT L340 COFFEE HOUSE (Coffee)"),
    ]))


class TestThePageReadsForItsOwner:
    """The GET."""

    def test_it_renders_for_the_owner(self, auth_client, seed_user):
        """The ordinary case."""
        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )

        assert response.status_code == 200
        assert b"Import a statement" in response.data

    def test_it_says_which_of_the_two_things_it_does(
        self, auth_client, seed_user,
    ):
        """The page's own claim about itself, asserted rather than assumed.

        An import screen that looked like it reconciled would be READ as having
        reconciled, so the sentence saying so has always been part of the
        deliverable.  **Plan step ``bank_import:X-ge`` made HALF of it false**:
        recording still moves no figure, and a standing rule now files a new
        swipe as a purchase in the same request (ruling **R-GH**), so a page
        claiming only *it changes no balance* would be claiming the opposite of
        what happened to the owner's money.

        **Both halves are asserted, and the second is why this case was
        rewritten rather than left alone.**  The old assertion was
        ``b"changes no balance" in response.data``, and the replacement copy
        still contains that phrase -- about the RECORDING half -- so the case
        went on passing while the sentence it was written to grade had gone.
        A test that survives the change it exists to catch is not a test.

        **Step#7760 made the protective half false as it was worded** (ruling#7756): an import
        now matches a line to the item it is and marks that paid, so what is never done for him
        is a match that would change an amount or a date he typed.
        """
        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )
        body = " ".join(response.get_data(as_text=True).split())

        # The recording half, unchanged.
        assert "That part changes no balance" in body
        # ...and the half that MOVES money: a match, and since X-ge a rule.
        assert "does what needs no answer from you" in body
        assert (
            "is matched to it, and a bill, deposit or transfer not paid yet is marked paid."
        ) in body
        assert "standing" in body and "filed as a purchase" in body
        # ...and the protective half ruling#7756 keeps.
        assert (
            "A match that would change an amount or a date you typed is never made for you"
        ) in body

    def test_an_account_with_nothing_recorded_says_so(
        self, auth_client, seed_user,
    ):
        """The empty state is an answer, not a blank."""
        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )

        assert b"Nothing recorded yet" in response.data

    def test_it_offers_the_adapters_that_have_a_parser(
        self, auth_client, seed_user,
    ):
        """The form's options come from the registry, so an unusable source
        cannot be chosen."""
        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )

        assert b"secu_checking_csv" in response.data

    def test_a_cards_page_offers_the_cards_file_and_no_other(self, auth_client, seed_user):
        """The choice, the picker and the words under it are all the card's.

        ``.ofx`` is what lets the owner pick the file at all, and the note is
        what tells them which of Capital One's downloads to ask for.
        """
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()

        page = auth_client.get(
            f"/accounts/{card.id}/statements"
        ).get_data(as_text=True)

        assert re.findall(r'<option value="([^"]+)">([^<]+)</option>', page) == [
            ("capital_one_card_ofx", "Capital One card -- OFX download"),
        ]
        assert 'accept=".ofx"' in page
        assert "from Capital One as OFX, not CSV" in page
        assert "running-balance" not in page

    def test_a_checking_page_offers_the_csv_and_not_the_cards_file(
        self, auth_client, seed_user,
    ):
        """The other direction, with the picker the page has always had."""
        page = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        ).get_data(as_text=True)

        assert re.findall(r'<option value="([^"]+)">', page) == [
            "secu_checking_csv",
        ]
        assert 'accept=".csv,text/csv"' in page
        assert "Export your transactions as CSV" in page
        assert "Capital One" not in page

    def test_a_debt_that_is_no_card_has_no_upload_form(self, auth_client, seed_user):
        """Every file would be refused, so the page says so instead of asking."""
        debt = create_custom_debt(seed_user, db.session)
        db.session.commit()

        response = auth_client.get(f"/accounts/{debt.id}/statements")
        page = response.get_data(as_text=True)

        assert response.status_code == 200
        assert "There is no file to import for this account." in page
        assert 'name="statement_file"' not in page
        assert "Import a statement to give this" not in page

    def test_recorded_lines_are_rendered(self, auth_client, seed_user):
        """What the bank said, back on the page that recorded it."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        response = auth_client.get(
            f"/accounts/{seed_user['account'].id}/statements"
        )

        assert b"POINT OF SALE DEBIT L340 COFFEE" in response.data
        assert b"lines recorded" in response.data


class TestItRefusesAnotherUsersAccount:
    """Firing controls against an IDOR on a record of real bank activity."""

    @pytest.fixture()
    def other_users_account(self, seed_user):
        """Return an account id belonging to a DIFFERENT user."""
        stranger = User(
            email="stranger@shekel.local",
            password_hash=auth_service.hash_password("otherpass"),
            display_name="Stranger",
        )
        db.session.add(stranger)
        db.session.flush()
        db.session.add(UserSettings(user_id=stranger.id))
        db.session.flush()

        account = Account(
            user_id=stranger.id,
            account_type_id=seed_user["account"].account_type_id,
            name="Stranger Checking",
        )
        db.session.add(account)
        # COMMITTED, not flushed (plan step balance:X-i3): a query request
        # opens a transaction of its OWN, so a row this fixture only flushed is
        # one the request cannot see.  The 404 these tests assert must be the
        # OWNERSHIP gate refusing a real account of someone else's rather than
        # a missing row.
        db.session.commit()
        return account.id

    def test_the_page_answers_404(self, auth_client, other_users_account):
        """404 for both "not found" and "not yours" -- the security rule.

        A 403 would confirm the account exists, which is the disclosure the
        rule exists to prevent.
        """
        response = auth_client.get(
            f"/accounts/{other_users_account}/statements"
        )

        assert response.status_code == 404

    def test_the_import_answers_404(self, auth_client, other_users_account):
        """The write door is decorated independently of the read."""
        response = auth_client.post(
            f"/accounts/{other_users_account}/statements",
            data={
                "source": "secu_checking_csv",
                "statement_file": (BytesIO(_payload()), "s.csv"),
            },
            content_type="multipart/form-data",
        )

        assert response.status_code == 404
        assert db.session.query(BankStatementLine).count() == 0


class TestTheImportPost:
    """The write door, end to end through HTTP."""

    def test_a_cards_file_is_recorded_on_the_card(self, auth_client, seed_user):
        """The second source through the real request path.

        Two charges, 12.50 and 7.50, on a card that held 0.00: it holds -20.00,
        and the page shows what the bank said beside the store's full wording.
        """
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()

        response = upload_statement(
            auth_client, card.id,
            ofx.build([
                ofx.line(date(2026, 3, 9), "-7.50", "CORNER BOOKSHOP #0042"),
                ofx.line(date(2026, 3, 4), "-12.50", "GROCER 1234"),
            ], balance="-20.00"),
            source="capital_one_card_ofx", filename="card.ofx",
        )
        page = response.get_data(as_text=True)

        assert response.status_code == 200
        assert "Recorded 2 new line" in page
        assert "CORNER BOOKSHOP #0042" in page
        assert "-$20.00" in _statements_page(auth_client, card.id)
        assert {
            (line.account_id, line.amount)
            for line in db.session.query(BankStatementLine)
        } == {(card.id, Decimal("-7.50")), (card.id, Decimal("-12.50"))}

    def test_it_records_the_file_and_says_what_it_did(self, auth_client, seed_user):
        """The happy path, with the count in the flash."""
        response = upload_statement(auth_client, seed_user["account"].id, _payload())

        assert response.status_code == 200
        assert b"Recorded 2 new line" in response.data
        assert db.session.query(BankStatementLine).count() == 2

    def test_a_second_identical_upload_reports_nothing_new(self, auth_client, seed_user):
        """Idempotency, as the user experiences it."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        response = upload_statement(auth_client, seed_user["account"].id, _payload())

        assert b"Nothing new" in response.data
        assert db.session.query(BankStatementLine).count() == 2

    def test_the_import_is_committed_not_merely_staged(self, auth_client, seed_user):
        """The route owns the unit of work, so the rows survive the request."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        db.session.expire_all()
        assert db.session.query(StatementImport).count() == 1

    def test_a_rule_covered_swipe_is_filed_by_the_import_itself(self, auth_client, seed_user):
        """Ruling **R-GH** through the real door, and it MOVES MONEY.

        The whole point of the step: the owner stated once where Food Lion
        goes, uploads an export, and the swipe is a Groceries purchase before
        they have pressed anything else.  The receipt says so, names the
        figure, and the page lists the act with its undo.

        **The second line is a payroll DEPOSIT the same file carries**, so this
        cannot pass on a door that filed everything it saw: money coming in can
        never be a purchase.
        """
        with auth_client.application.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True,
            )
            a_rule(seed_user, "Coffee", template_id=envelope.template_id)
            envelope_id = envelope.id
            db.session.commit()

        response = upload_statement(
            auth_client, seed_user["account"].id,
            _payload(entries=[
                (date(2024, 1, 8), "-25.00",
                 "POINT OF SALE DEBIT L340 COFFEE HOUSE (Coffee)"),
                (date(2024, 1, 9), "1500.00",
                 "ACH DEPOSIT TOWN OF CLAYTON  PAYROLL"),
            ]),
        )

        assert response.status_code == 200
        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "filed 1 as purchases, -25.00 in total" in message
            for _, message in toasts
        ), toasts
        assert len(events_of(Plan(envelope_id))) == 1
        # ...and the act is on the page the import lands on, with the control that takes it back.
        landed = BankPage.answering(auth_client, response)
        (filed,) = landed.ids("done")
        assert "Groceries, by your rule" in landed.row(filed)
        assert landed.buttons(filed) == ["Undo"]

    def test_the_receipt_sends_the_owner_where_the_acts_actually_are(self, auth_client, seed_user):
        """The message, the statements page's button, and its list's caption each lead to them.

        The message is read on Reconcile, where the import lands (step#7759), so it names a
        place on that page.  The statements page lists the newest few, so its caption says where
        every one of them is; and its sentence about standing rules leads to the list of every
        store, answered or not (ruling **R-IC**).
        """
        account_id = seed_user["account"].id
        response = _file_a_coffee(auth_client, seed_user)
        landed = BankPage.answering(auth_client, response)

        messages = [message for _, message in _flash_toasts(landed.html)]

        assert any(
            "Each is under Done on this page, with an Undo." in " ".join(one.split())
            for one in messages
        ), messages
        assert len(landed.ids("done")) == 1
        page = _statements_page(auth_client, account_id)
        everything = f"/accounts/{account_id}/statements/reconcile?all=1#bank-done"
        assert page.count(f'href="{everything}"') == 2, "the button, and the caption"
        assert f'href="/accounts/{account_id}/statements/merchants#merchant-rules"' in page
        assert BankPage.opened(
            auth_client, seed_user["account"], all=1,
        ).ids("done") == landed.ids("done")

    def test_undoing_a_filed_act_leaves_the_owner_here(self, auth_client, seed_user):
        """Plan step ``bank_import:X-gf-2``: a door returns you where you were.

        The statements page lists up to twenty acts a standing rule performed, and an
        owner checking it is reading a list.  The undo posted to the review
        screen's own release door until this step and redirected THERE --
        a different page, mid-receipt, and after the split a page that lists no
        accepted match at all, so the redirect landed nowhere near the act.

        What is graded is the whole round trip through the real control: the
        receipt renders this page's own action, the press works, and the
        answer is this page carrying the undo's receipt.
        """
        _file_a_coffee(auth_client, seed_user)
        page = _statements_page(auth_client, seed_user["account"].id)

        # The RENDERED action, so this cannot pass against a receipt still
        # posting to the review screen's door.
        assert f"/accounts/{seed_user['account'].id}/statements/release" in (
            page
        )
        (filed,) = matches()

        response = undo(
            auth_client, f"/accounts/{seed_user['account'].id}/statements/release",
            match_id=undone_by(filed),
        )

        assert b"Match undone" in response.data
        # ...and it is THIS page that came back, not the review screen.
        assert b"Import a statement" in response.data
        assert b"What the bank has told us" in response.data
        db.session.expire_all()
        assert not matches()

    def test_an_import_whose_rules_file_nothing_says_nothing_about_them(
        self, auth_client, seed_user,
    ):
        """The control that stops the receipt sentence appearing always.

        An ordinary import for an owner who has stated no rule files nothing,
        and a receipt claiming a filing pass on every upload would be noise on
        the one screen whose sentences have to be read.
        """
        response = upload_statement(auth_client, seed_user["account"].id, _payload())

        toasts = _flash_toasts(response.get_data(as_text=True))
        assert toasts, "the import receipt itself is missing"
        assert not any(
            "your standing rules" in message.lower()
            for _, message in toasts
        ), toasts
        # The receipt CARD, which is a different surface from the banner's
        # explanation of what a rule would do.
        assert b'<i class="bi bi-signpost-split"></i> Filed at import' \
            not in response.data
        assert not all_events()

    def test_the_filing_is_committed_with_the_import(self, auth_client, seed_user):
        """ONE unit of work: the lines and the purchases land together.

        The route commits once, so an import whose filing died outside a
        designed refusal would leave neither -- which is what makes the receipt
        an account of what happened rather than a hope.
        """
        with auth_client.application.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True,
            )
            a_rule(seed_user, "Coffee", template_id=envelope.template_id)
            db.session.commit()

        upload_statement(
            auth_client, seed_user["account"].id,
            _payload(entries=[
                (date(2024, 1, 8), "-25.00",
                 "POINT OF SALE DEBIT L340 COFFEE HOUSE (Coffee)"),
            ]),
        )

        db.session.expire_all()
        assert db.session.query(StatementImport).count() == 1
        assert len(all_events()) == 1
        assert [match.filed_at_import for match in matches()].count(True) == 1

    def test_a_budget_the_app_cannot_derive_still_records_the_bank_s_lines(
        self, auth_client, seed_user,
    ):
        """Found by adversarial security review 2026-08-26.

        `ReviewScope.build` raises for two setup states -- `PayCalendarError`
        when the owner's paydays cannot define a calendar, and
        `BaselineMissingError` when no scenario can price a row.  **Nothing
        registers a handler for the first**, so before this arm existed a
        broken calendar reached the browser as a bare 500 AND rolled the whole
        unit of work back, losing the import.

        Recording what the bank said has no dependency on either.  The page's
        own GET proves it: `statements()` builds no scope at all and renders
        perfectly well.  So the lines land, the rules report that they could
        not run, and the owner is told what to fix.

        **The baseline arm is the one this drives**, because it is the one
        ordinary data can reach: `uq_pay_periods_user_start` makes two paydays
        on one day UNWRITABLE, so the calendar's own tie arm cannot be built
        through the schema.  Both are caught by the same `except`, on the same
        line, so the case that reaches one grades the arm for both.
        """
        with auth_client.application.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True,
            )
            a_rule(seed_user, "Coffee", template_id=envelope.template_id)
            # What `BaselineMissingError`'s own message calls "the data was
            # changed outside the app": the owner has scenarios and none of
            # them is the baseline.
            seed_user["scenario"].is_baseline = False
            db.session.commit()

        response = upload_statement(
            auth_client, seed_user["account"].id,
            _payload(entries=[
                (date(2024, 1, 8), "-25.00",
                 "POINT OF SALE DEBIT L340 COFFEE HOUSE (Coffee)"),
            ]),
        )

        assert response.status_code == 200
        toasts = _flash_toasts(response.get_data(as_text=True))
        assert any(
            "did not run" in message for _, message in toasts
        ), toasts
        # It sends nobody to a second import, whose lines would all be known (step#7760).
        assert not any("import the same file" in message for _, message in toasts), toasts
        assert any("wait for you on Reconcile" in message for _, message in toasts), toasts
        db.session.expire_all()
        # The BANK's lines are recorded...
        assert db.session.query(BankStatementLine).count() == 1
        assert db.session.query(StatementImport).count() == 1
        # ...and nothing was filed into the budget.
        assert not all_events()

    def test_a_missing_file_is_refused_without_a_500(self, auth_client, seed_user):
        """Submitting the form with no file chosen."""
        response = upload_statement(auth_client, seed_user["account"].id, None)

        assert response.status_code == 200
        assert b"Choose a file" in response.data
        assert db.session.query(StatementImport).count() == 0

    def test_an_unknown_source_is_refused(self, auth_client, seed_user):
        """A submitted source with no adapter, e.g. a tampered form."""
        response = upload_statement(
            auth_client, seed_user["account"].id, _payload(),
            source="not_a_real_source",
        )

        assert response.status_code == 200
        assert b"Must be one of" in response.data
        assert db.session.query(StatementImport).count() == 0

    def test_a_file_that_is_not_a_statement_shows_the_refusal(self, auth_client, seed_user):
        """The service's own sentence reaches the user, not a generic error."""
        response = upload_statement(
            auth_client, seed_user["account"].id, b"not,a,statement\r\n1,2,3\r\n",
        )

        assert response.status_code == 200
        assert b"not a SECU transaction export" in response.data
        assert db.session.query(StatementImport).count() == 0

    def test_a_file_that_contradicts_itself_shows_the_refusal(self, auth_client, seed_user):
        """The running-balance chain, refused through the real request path.

        Written by breaking the chain rather than by mocking the checker, so
        this test would fail if the route stopped calling it.
        """
        rows = build.chained("100.00", _ENTRIES)
        rows[0][10] = "9999.00"
        payload = build.build(rows)

        response = upload_statement(auth_client, seed_user["account"].id, payload)

        assert b"does not add up" in response.data
        assert db.session.query(BankStatementLine).count() == 0

    def test_a_refusal_after_a_good_import_leaves_the_good_one_intact(
        self, auth_client, seed_user,
    ):
        """The rollback must not take the previous request's work with it."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        upload_statement(
            auth_client, seed_user["account"].id,
            _payload(account_number="******9999"), filename="wrong.csv",
        )

        db.session.expire_all()
        assert db.session.query(BankStatementLine).count() == 2
        assert db.session.query(StatementImport).count() == 1

    def test_a_wrong_account_file_shows_the_refusal(self, auth_client, seed_user):
        """R-FP's mapping check, through HTTP."""
        upload_statement(auth_client, seed_user["account"].id, _payload())

        response = upload_statement(
            auth_client, seed_user["account"].id,
            _payload(account_number="******9999"), filename="wrong.csv",
        )

        assert b"has been imported from" in response.data


def _covering(page):
    """Return the days the page says are covered, one ``(first, last)`` a run."""
    [block] = re.findall(
        r"lines recorded</div>(.*?)covering</div>", page, re.S,
    )
    days = re.findall(r"\d{4}-\d{2}-\d{2}", block)
    return list(zip(days[::2], days[1::2]))


class TestWhichDaysThePageSaysAreCovered:
    """The days the files DECLARE, which is what the comparison compares.

    The card's file states the days it covers, so a quiet month is recorded with
    no line in it.  The page read its days off the lines, and said nothing was
    recorded above a table listing the file (task#5115).
    """

    @pytest.fixture(name="card_id")
    def _card_id(self, seed_user):
        """The owner's credit card, owing nothing."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        return card.id

    @staticmethod
    def _send(auth_client, card_id, name, lines, days):
        """Import one card file over *days* and return the page it answers with."""
        return upload_statement(
            auth_client, card_id,
            ofx.build(
                lines, start=days[0], end=days[1], balance="-100.00",
                as_of=f"{days[1]:%Y%m%d}160000.000",
            ),
            source="capital_one_card_ofx", filename=name,
        ).get_data(as_text=True)

    def test_a_file_with_no_line_is_recorded_and_says_so(self, auth_client, card_id):
        """Its days and its balance are what it brought, and both are said."""
        page = self._send(
            auth_client, card_id, "quiet.ofx", [],
            (date(2026, 3, 1), date(2026, 3, 19)),
        )

        [(category, message)] = _flash_toasts(page)
        message = " ".join(message.split())
        assert category == "success"
        assert message.startswith(
            "Recorded the days from 2026-03-01 to 2026-03-19. This file holds "
            "no lines, so your bank shows nothing posted on them."
        )
        assert "Nothing new" not in message
        assert "Nothing has confirmed its stated balance" in message
        assert db.session.query(StatementImport).count() == 1
        page = _statements_page(auth_client, card_id)
        assert "Nothing recorded yet" not in page
        assert _covering(page) == [("2026-03-01", "2026-03-19")]

    def test_quiet_days_at_either_end_are_covered(self, auth_client, card_id):
        """One line on 03-09 in a file of 03-01 to 03-19."""
        self._send(
            auth_client, card_id, "march.ofx",
            [ofx.line(date(2026, 3, 9), "-100.00", "GROCER")],
            (date(2026, 3, 1), date(2026, 3, 19)),
        )

        assert _covering(_statements_page(auth_client, card_id)) == [
            ("2026-03-01", "2026-03-19"),
        ]

    def test_days_between_two_files_are_not_called_covered(
        self, auth_client, card_id,
    ):
        """Nobody imported 02-11 to 02-28, so the page may not claim them."""
        self._send(
            auth_client, card_id, "winter.ofx",
            [ofx.line(date(2026, 2, 5), "-100.00", "GROCER")],
            (date(2026, 2, 1), date(2026, 2, 10)),
        )
        self._send(
            auth_client, card_id, "march.ofx", [],
            (date(2026, 3, 1), date(2026, 3, 19)),
        )

        assert _covering(_statements_page(auth_client, card_id)) == [
            ("2026-02-01", "2026-02-10"), ("2026-03-01", "2026-03-19"),
        ]
