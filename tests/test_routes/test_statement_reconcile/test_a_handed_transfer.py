"""A transfer the button made, on the Reconcile page: whose line removes it, and what it says.

Undo the line whose Transfer press made a transfer while the other account's line is still
matched to it, and the record passes to that line's match (ruling#5259).  From then on that line
is the one whose Undo takes the transfer away, and it says so in the words the press's own
Undo had (step#7253).  The case is ``test_transfer/test_a_handed_record``'s: $500.00 from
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
from tests._undo_question import ask, press
from tests.test_routes._reconcile_page import reconcile_url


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


def _undo_on(auth_client, account):
    """Return the one Undo on *account*'s Explained tab: ``(where it posts, the match)``.

    Scraped rather than composed, as ``test_the_settled_tabs`` presses its Undo: the action
    carries the tab, and a case that rebuilt it would grade the route while the card pointed
    somewhere else.
    """
    page = _explained(auth_client, account)
    assert '<span class="rec-ink-verb">Transferred</span>' in page
    ((action, match_id),) = re.findall(
        r'<form method="post" action="([^"]*release[^"]*)".*?name="match_id" value="(\d+)"', page,
    )
    return action.replace("&amp;", "&"), match_id


def _it_goes(name):
    """The question of an undo that takes the $500.00 transfer, called *name* there, away."""
    return {"Removed": [(
        name, "$500.00",
        "The Transfer button made it and no other bank line shows it, so it goes from both "
        "accounts.",
    )]}


def test_the_act_that_made_it_says_what_its_undo_removes(auth_client, seed_user):
    """The control: the press's own act, before any other line shows the transfer."""
    savings, _ = _pressed(seed_user)

    action, match_id = _undo_on(auth_client, seed_user["account"])

    assert ask(auth_client, action, match_id=match_id).groups == _it_goes(
        f"Transfer to {savings.name}",
    )


def test_the_act_handed_it_says_the_same_and_does_it(auth_client, seed_user):
    """Savings' act, which matched the transfer and is now the last line to show it."""
    savings = _handed_to_savings(seed_user)
    action, match_id = _undo_on(auth_client, savings)

    asked = ask(auth_client, action, match_id=match_id)
    assert asked.groups == _it_goes("Transfer from Checking")
    receipt = " ".join(press(auth_client, asked).get_data(as_text=True).split())
    db.session.expire_all()

    assert "Match undone. Transfer from Checking ($500.00) is removed." in receipt
    assert transfers_of(seed_user) == EMPTY_LIST
    assert not matches()
