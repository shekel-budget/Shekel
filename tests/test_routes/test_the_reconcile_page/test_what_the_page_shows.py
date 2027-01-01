"""The page as it is opened: one sentence, the lines that need him by what they need, and Done.

step#7759, ruling#7757.  Which list a line is in, and what each says, are the service's own cases
(``tests/test_services/test_statement_match/test_page``).  These hold what the page draws of them.
"""

import re
from datetime import timedelta

import pytest

from app.extensions import db
from app.services.statement_match import skip_line
from tests._empty import EMPTY_LIST
from tests._filed_lines import an_envelope
from tests._made_transfers import a_card, a_savings, a_transfer_line, make_transfer
from tests._plans import a_plan
from tests._statement_rows import CARD_PAYMENT, a_rule
from tests._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import (
    POSTED,
    POSTED_SAID,
    a_bank_balance,
    a_bill_and_its_line,
    a_line,
    a_purchase_the_bank_has_at,
)


def _headings(page):
    """Return the heading of each list the page shows, in order."""
    lists = ("together", "alone", "unanswered", "pays_another", "done")
    shown = [page.named(f"bank-{name}") for name in lists]
    return [
        heading.text() for one in shown if "hidden" not in one.attributes
        for heading in one.children[0].children if heading.tag == "h2"
    ]


class TestTheTopOfThePage:
    """How many lines need him, and how far apart the bank and Shekel are."""

    def test_counts_the_lines_that_need_him(self, auth_client, seed_user):
        """One line, then two."""
        a_line(seed_user, "La Cocina", "-31.34")
        one = BankPage.opened(auth_client, seed_user["account"])
        a_line(seed_user, "Publix", "-12.00")
        two = BankPage.opened(auth_client, seed_user["account"])

        assert "1 line needs you" in one.named("bank-sums").text()
        assert "2 lines need you" in two.named("bank-sums").text()

    def test_says_no_day_can_be_compared_until_an_import_gives_a_balance(
        self, auth_client, seed_user,
    ):
        """No line waits either, and that alone is not *All caught up*."""
        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.named("bank-sums").text() == (
            "No lines need you No day can be compared with your bank yet. Import a statement that "
            "says your balance."
        )

    def test_says_both_balances_where_they_differ(self, auth_client, seed_user):
        """The seeded books open at $1,000.00 and the bank says $968.66: 1,000.00 - 968.66 is
        $31.34 apart."""
        a_bank_balance(seed_user, "968.66")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.named("bank-sums").text() == (
            f"No lines need you $31.34 apart on {POSTED_SAID}. Your bank has $968.66, "
            "Shekel $1,000.00."
        )

    def test_says_all_caught_up_where_they_agree(self, auth_client, seed_user):
        """No line waits, and both say $1,000.00."""
        a_bank_balance(seed_user, "1000.00")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.named("bank-sums").text() == (
            f"All caught up Checking matches your bank, $1,000.00 on {POSTED_SAID}"
        )

    def test_leads_to_the_other_bank_pages_from_its_menu(self, auth_client, seed_user):
        """The four pages behind Reconcile, each one press away, and an import on its own
        button."""
        page = BankPage.opened(auth_client, seed_user["account"])
        base = f"/accounts/{seed_user['account'].id}/statements"

        links = [
            (one.text(), one.attributes["href"]) for one in page.tree.inside("dropdown-item")
            if one.attributes.get("href", "").startswith(base)
        ]

        assert links == [
            ("Stores you have rules for", f"{base}/merchants"),
            ("Compare day by day", f"{base}/agreement"),
            ("Past imports", base),
            ("Skipped lines", f"{base}/reconcile?skipped=1"),
        ]
        assert f'href="{base}" aria-label="Import a statement"' in page.html


class TestTheDayAPurchaseWasMade:
    """The bank gives the day it took the money, and often the day he spent it."""

    def _the_line(self, auth_client, seed_user, made_on):
        """One line of Jan 7 the bank says was made *made_on*, on the page."""
        line = a_line(seed_user, "La Cocina", "-31.34", transaction_on=made_on)
        return line, BankPage.opened(auth_client, seed_user["account"])

    def test_is_said_where_it_is_another_day(self, auth_client, seed_user):
        """Bought Jan 5 and posted Jan 7: the purchase is dated the 5th, in that day's
        paycheck."""
        an_envelope(seed_user, name="Dining")
        line, page = self._the_line(auth_client, seed_user, POSTED - timedelta(days=2))

        assert page.row(line.id).count("made Jan 5, 2024") == 1
        answer = page.press("Dining", line.id)
        assert answer.ids("done") == [line.id]
        assert answer.row(line.id).count("made Jan 5, 2024") == 1

    def test_is_said_beside_what_the_line_is_matched_to(self, auth_client, seed_user):
        """Both in the small print under the name."""
        a_plan(seed_user, "Electricity", "180.00")
        line = a_line(
            seed_user, "Duke Energy", "-180.00", transaction_on=POSTED - timedelta(days=2),
        )

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "made Jan 5, 2024 · your Electricity" in page.row(line.id)

    @pytest.mark.parametrize("made_on", [None, POSTED])
    def test_is_not_said_where_it_is_the_same_or_the_bank_gives_none(
        self, auth_client, seed_user, made_on,
    ):
        """The day at the front of the line is the only one there is."""
        line, page = self._the_line(auth_client, seed_user, made_on)

        assert "made" not in page.says(line.id)


def test_an_opened_line_gives_the_banks_own_words_and_category(auth_client, seed_user):
    """The category is after the words; a file that gives none leaves nothing behind."""
    said = a_line(seed_user, "Publix", "-12.00", source_category="Groceries")
    silent = a_line(seed_user, "La Cocina", "-31.34")

    page = BankPage.opened(auth_client, seed_user["account"])

    raw = [
        words.text() for one in (said, silent) for words in page.line(one.id).inside("bank-raw")
    ]
    assert raw == [
        "POINT OF SALE DEBIT (Publix) · Groceries", "POINT OF SALE DEBIT (La Cocina)",
    ]


class TestTheLists:
    """Each line under the heading that says what it needs."""

    def test_each_line_is_in_the_list_for_what_it_needs(self, auth_client, seed_user):
        """A bill at its amount shares the Yes; a purchase at another has its own; a store with
        nothing planned has neither."""
        _bill, together = a_bill_and_its_line(seed_user)
        _bought, alone = a_purchase_the_bank_has_at(seed_user, an_envelope(seed_user), "50.13")
        unanswered = a_line(seed_user, "La Cocina", "-31.34")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert [page.ids(name) for name in ("together", "alone", "unanswered", "done")] == [
            [together.id], [alone.id], [unanswered.id], EMPTY_LIST,
        ]

    def test_a_list_is_headed_for_one_line_or_several_and_folded_away_for_none(
        self, auth_client, seed_user,
    ):
        """One bill and one store, then a second of each."""
        a_bill_and_its_line(seed_user)
        a_line(seed_user, "La Cocina", "-31.34")
        one = BankPage.opened(auth_client, seed_user["account"])
        a_bill_and_its_line(seed_user, "Water", "City Water", "61.00")
        a_line(seed_user, "Publix", "-12.00")
        two = BankPage.opened(auth_client, seed_user["account"])

        assert _headings(one) == ["Is this right?", "What was this?"]
        assert _headings(two) == ["Are these right?", "What were these?"]
        assert "Yes, all 2" in two.named("bank-together").text()

    def test_only_one_line_has_a_yes_of_its_own_and_no_shared_button(
        self, auth_client, seed_user,
    ):
        """The one bill's Yes stands on its line."""
        _bill, line = a_bill_and_its_line(seed_user)

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.buttons(line.id)[0] == "Yes"
        assert "Yes, all" not in page.html

    def test_a_payment_to_his_card_waits_apart(self, auth_client, seed_user):
        """The bank files it under card payments, and no transfer of his accounts for it."""
        a_card(seed_user)
        line = a_line(seed_user, "Capital One", "-120.00", source_category=CARD_PAYMENT)

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.ids("pays_another") == [line.id]
        assert _headings(page) == ["Paid to another account of yours"]

    def test_a_line_says_its_day_store_and_amount(self, auth_client, seed_user):
        """Money out has no sign, and money in has a plus."""
        out = a_line(seed_user, "La Cocina", "-31.34")
        into = a_line(seed_user, "Employer", "2500.00")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.row(out.id) == f"{POSTED_SAID} La Cocina {POSTED_SAID} $31.34"
        assert page.row(into.id) == f"{POSTED_SAID} Employer {POSTED_SAID} +$2,500.00"

    def test_a_match_says_which_item_and_what_yes_would_change(self, auth_client, seed_user):
        """He typed $50.00 and the bank took $50.13."""
        _bought, line = a_purchase_the_bank_has_at(seed_user, an_envelope(seed_user), "50.13")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert "the one you put in Groceries" in page.row(line.id)
        (changes,) = page.line(line.id).inside("bank-changes")
        assert changes.text() == "Yes changes your amount from $50.00 to $50.13."

    def test_a_line_may_be_put_in_an_envelope_moved_or_skipped(self, auth_client, seed_user):
        """What each envelope of its paycheck has left is on its button, and the bank's own
        words are under the choices."""
        a_savings(seed_user)
        an_envelope(seed_user)
        line = a_line(seed_user, "La Cocina", "-31.34")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.buttons(line.id) == ["Groceries", "Make it", "Transfer", "Skip"]
        assert "Groceries$500.00 left" in page.says(line.id)
        assert page.says(line.id).endswith("POINT OF SALE DEBIT (La Cocina)")


    def test_a_store_he_said_is_never_a_purchase_says_so(self, auth_client, seed_user):
        """Nothing adds it, an item on his grid could still be it, and what he said about the
        store is one press away (ruling **bank_import:R-JH**)."""
        an_envelope(seed_user)
        a_plan(seed_user, "Donation", "5.00")
        line = a_line(seed_user, "Foundation Donation", "-4.00")
        a_rule(seed_user, "Foundation Donation")
        db.session.commit()

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.ids("unanswered") == [line.id]
        assert page.buttons(line.id) == ["Skip"]
        said = page.says(line.id)
        assert "You have said Foundation Donation is never a purchase" in said
        assert "On my grid already" in said
        (link,) = [
            one for one in re.findall(r'<a href="([^"]+)">([^<]+)</a>', page.html)
            if "what you have said about Foundation Donation" in one[1]
        ]
        assert link[0] == f"/accounts/{seed_user['account'].id}/statements/merchants"


class TestDone:
    """What has an answer, and where each went."""

    @pytest.fixture(name="answered")
    def _answered(self, seed_user):
        """A line moved to Rainy Day and a line skipped, as ``(moved, skipped)``."""
        moved = a_transfer_line(seed_user, merchant="Online Transfer")
        make_transfer(seed_user, moved, a_savings(seed_user))
        db.session.commit()
        skipped = a_line(seed_user, "Fee Refund", "3.00")
        skip_line(skipped.id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()
        return moved, skipped

    def test_lists_each_answer_with_its_undo(self, auth_client, seed_user, answered):
        """The newest first."""
        moved, skipped = answered

        page = BankPage.opened(auth_client, seed_user["account"], all=1)

        assert page.ids("done") == [skipped.id, moved.id]
        assert "Fee Refund skipped" in page.row(skipped.id)
        assert "Transfer to Rainy Day" in page.row(moved.id)
        assert [page.buttons(one.id) for one in answered] == [["Undo"], ["Undo"]]

    def test_lists_only_what_was_answered_since_the_last_import(
        self, auth_client, seed_user, answered,
    ):
        """Both were answered after the last of the two imports ran; a newer import leaves
        neither, and offers them."""
        a_line(seed_user, "La Cocina", "-31.34")

        page = BankPage.opened(auth_client, seed_user["account"])

        assert page.ids("done") == EMPTY_LIST
        assert f"({len(answered)} more)" in page.html
        assert (
            f"/accounts/{seed_user['account'].id}/statements/reconcile?all=1#bank-done"
            in page.html
        )

    def test_the_skipped_lines_have_a_view_of_their_own(self, auth_client, seed_user, answered):
        """Nothing is asked there, and only what he skipped is listed."""
        _moved, skipped = answered
        a_line(seed_user, "La Cocina", "-31.34")

        page = BankPage.opened(auth_client, seed_user["account"], skipped=1)

        assert page.ids("done") == [skipped.id]
        assert "1 skipped line" in page.html
        assert "What was this?" not in page.html

    def test_lists_no_other_owners_answers(self, auth_client, seed_user, second_user, answered):
        """The other owner skipped one of theirs."""
        theirs = a_line(second_user, "Someone Elses Shop", "-9.00")
        skip_line(theirs.id, second_user["user"].id, second_user["account"].id)
        db.session.commit()

        for view in ({"all": 1}, {"skipped": 1}):
            page = BankPage.opened(auth_client, seed_user["account"], **view)
            assert set(page.ids("done")) <= {one.id for one in answered}
            assert page.ids("done") != EMPTY_LIST
            assert "Someone Elses Shop" not in page.html

    def test_the_view_of_skipped_lines_says_when_there_are_none(self, auth_client, seed_user):
        """He has skipped nothing."""
        page = BankPage.opened(auth_client, seed_user["account"], skipped=1)

        assert "No skipped lines" in page.html


def test_another_owners_account_is_not_found(auth_client, second_auth_client, seed_user):
    """The security response rule, beside the same address answering its owner."""
    theirs = BankPage.opened(second_auth_client, seed_user["account"])
    his = BankPage.opened(auth_client, seed_user["account"])

    assert (theirs.status, his.status) == (404, 200)


def test_an_address_that_opens_no_line_at_all_is_not_found(auth_client, seed_user):
    """No page writes such an address; one naming a line that has gone opens nothing."""
    unreadable = BankPage.opened(auth_client, seed_user["account"], open="x")
    gone = BankPage.opened(auth_client, seed_user["account"], open=999)

    assert (unreadable.status, gone.status) == (404, 200)
