"""A transfer the button made, on the Reconcile page: whose line removes it, and what it says.

Undo the line whose Transfer press made a transfer while the other account's line is still
matched to it, and the record passes to that line's match (ruling#5259).  From then on that line
is the one whose Undo takes the transfer away, and its card says so in the words the press's own
card had (step#7253).  The case is ``test_transfer/test_a_handed_record``'s: $500.00 from
Checking to Savings.
"""

import re

from app.extensions import db
from app.services import statement_match
from tests._empty import EMPTY_LIST
from tests._events import matches
from tests._made_transfers import MOVED, a_savings, make_transfer, transfers_of
from tests._match_submission import a_submission
from tests._plans import day_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._reconcile_page import reconcile_url


def _note(cash):
    """What the card says its Undo removes, *cash* as the page writes it."""
    return f"Undo removes 1 item(s) made from a bank line, {cash} of recorded money: "


def _confirm(cash):
    """What pressing its Undo asks."""
    return (
        'data-confirm="Undo this match? It puts 1 statement line(s) back among '
        "the unexplained, and it REMOVES the 1 item(s) made from a bank line that no other "
        f"line shows, worth {cash} of money the app currently records. A row of your own goes "
        "back to the amount and days you had entered, and one that only the match said was "
        'paid is unpaid again, which can change a balance."'
    )


def _explained(auth_client, account):
    """Return *account*'s Explained tab, its whitespace collapsed to single spaces."""
    response = auth_client.get(reconcile_url(account.id, "explained"))
    assert response.status_code == 200, (
        f"the page did not render: {response.status_code}"
    )
    return " ".join(response.get_data(as_text=True).split())


def _pressed(seed_user):
    """Press TRANSFER on Checking's -$500.00 line, naming Savings.

    Returns:
        ``(savings, made)``.
    """
    savings = a_savings(seed_user)
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=str(-MOVED),
        posted_on=day_of(seed_user, 5), description="ONLINE TRANSFER",
    )
    made = make_transfer(seed_user, line, savings)
    db.session.commit()
    return savings, made


def _handed_to_savings(seed_user):
    """Press on Checking, match Savings' +$500.00 line, undo Checking's act.

    Returns:
        Savings, whose act now holds the record.
    """
    savings, made = _pressed(seed_user)
    (transfer,) = transfers_of(seed_user)
    theirs = a_bank_line(
        seed_user, an_import(seed_user, savings), amount=str(MOVED),
        posted_on=day_of(seed_user, 7), description="ONLINE TRANSFER",
    )
    scope = a_scope(seed_user, savings)
    statement_match.accept_match(
        a_submission(scope, lines=[theirs], transfers=[transfer]), scope,
    )
    db.session.commit()
    statement_match.release_match(
        made.match_id, seed_user["user"].id, seed_user["account"].id,
    )
    db.session.commit()
    return savings


class TestTheActThatMadeIt:
    """The control: the press's own act, before any other line shows the transfer."""

    def test_it_opens_on_transferred_and_says_what_its_undo_removes(self, auth_client, seed_user):
        """Its card, its Undo note and its confirmation, on Checking's page."""
        savings, _ = _pressed(seed_user)

        page = _explained(auth_client, seed_user["account"])

        assert '<span class="rec-ink-verb">Transferred</span>' in page
        assert f"{_note('-$500.00')}<div>Transfer to {savings.name}</div>" in page
        assert _confirm("-$500.00") in page


class TestTheActHandedIt:
    """Savings' act, which matched the transfer and is now the last line to show it."""

    def test_it_says_the_same_of_its_own(self, auth_client, seed_user):
        """Its card, its Undo note and its confirmation, on Savings' page."""
        savings = _handed_to_savings(seed_user)

        page = _explained(auth_client, savings)

        assert '<span class="rec-ink-verb">Transferred</span>' in page
        assert f"{_note('$500.00')}<div>Transfer from Checking</div>" in page
        assert _confirm("$500.00") in page

    def test_pressing_its_undo_says_what_went(self, auth_client, seed_user):
        """The page's own form, posted: the transfer goes and the receipt says so.

        Scraped rather than composed, as ``test_the_settled_tabs`` presses
        its Undo: the action carries the tab, and a case that rebuilt it
        would grade the route while the card pointed somewhere else.
        """
        savings = _handed_to_savings(seed_user)
        page = _explained(auth_client, savings)
        action, match_id = re.search(
            r'<form method="post" action="([^"]*release[^"]*)"'
            r'.*?name="match_id" value="(\d+)"',
            page,
        ).groups()

        response = auth_client.post(
            action.replace("&amp;", "&"),
            data={"csrf_token": "x", "match_id": match_id},
            follow_redirects=True,
        )
        db.session.expire_all()

        assert response.status_code == 200
        assert transfers_of(seed_user) == EMPTY_LIST
        assert not matches()
        receipt = " ".join(response.get_data(as_text=True).split())
        assert (
            "It also removed 1 item(s) made from a bank line, worth +500.00."
        ) in receipt
