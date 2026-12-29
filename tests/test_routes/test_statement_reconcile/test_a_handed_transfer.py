"""An act handed a Transfer's record says so on the page: task#5650, finding#5644.

Undo the line whose Transfer press made a transfer while the other account's
line is still matched to it, and the record passes to that line's act
(ruling#5259).  That act only matched the transfer, so its Explained card
opens on *Matched*, and its Undo note and confirmation say the transfer was
made by a Transfer press and goes because this is the last line matched to
it, never that this match created it.  The act whose press made the transfer
keeps the words it had.  The case is ``test_transfer/test_a_handed_record``'s:
$500.00 from Checking to Savings.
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


#: What the press's own act says of the transfer it made: today's words.
_MADE_NOTE = (
    "Undo removes 1 row(s) this match created, -$500.00 of recorded money: "
)
_MADE_CONFIRM = (
    'data-confirm="Undo this match? It puts 1 statement line(s) back among '
    "the unexplained, and it REMOVES the 1 row(s) this match created, worth "
    "-$500.00 of money the app currently records. A row of your own goes back to the "
    "amount and days you had entered, which can change a balance. One a match marked "
    'Paid stays Paid, on the bank\'s day."'
)

#: What the act handed the record says of the same transfer.
_HANDED_NOTE = (
    "Undo removes 1 transfer(s) made by a Transfer press, since this is the "
    "last statement line still matched to each, $500.00 of recorded money: "
)
_HANDED_CONFIRM = (
    'data-confirm="Undo this match? It puts 1 statement line(s) back among '
    "the unexplained, and it REMOVES the 1 transfer(s) made by a Transfer "
    "press, since this is the last statement line still matched to each, "
    "worth $500.00 of money the app currently records. A row of your own goes back to the "
    "amount and days you had entered, which can change a balance. One a match marked "
    'Paid stays Paid, on the bank\'s day."'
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
    """The control: the press's own act keeps the words it had."""

    def test_it_opens_on_transferred_and_says_this_match_created_it(self, auth_client, seed_user):
        """Its card, its Undo note and its confirmation, on Checking's page."""
        _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)

        page = _explained(auth_client, seed_user["account"])

        assert '<span class="rec-ink-verb">Transferred</span>' in page
        assert f"{_MADE_NOTE}<div>{transfer.name}</div>" in page
        assert _MADE_CONFIRM in page
        assert "Transfer press" not in page


class TestTheActHandedIt:
    """Savings' act, holding the record now, only matched the transfer."""

    def test_it_opens_on_matched_and_says_a_press_made_it(self, auth_client, seed_user):
        """Its card, its Undo note and its confirmation, on Savings' page."""
        savings = _handed_to_savings(seed_user)
        (transfer,) = transfers_of(seed_user)

        page = _explained(auth_client, savings)

        assert '<span class="rec-ink-verb">Matched</span>' in page
        assert '<span class="rec-ink-verb">Transferred</span>' not in page
        assert f"{_HANDED_NOTE}<div>{transfer.name}</div>" in page
        assert _HANDED_CONFIRM in page
        assert "this match created" not in page

    def test_pressing_its_undo_says_what_went_and_who_made_it(self, auth_client, seed_user):
        """The page's own form, posted: the transfer goes and the receipt says a press made it.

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
            "It also removed the 1 transfer(s) made by a Transfer press, "
            "worth +500.00: that match was the last statement line still "
            "matched to each."
        ) in receipt
        assert "row(s) that match had created" not in receipt
