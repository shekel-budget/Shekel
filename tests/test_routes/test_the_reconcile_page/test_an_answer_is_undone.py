"""Undo beside each answered line: a match asks first, and a skipped line goes straight back.

step#7759.  What Undo of a match asks and does is graded in
``tests/test_routes/test_an_undo_asks_first``.  These hold that the page's own button reaches it,
and where he is afterwards.
"""

from flask import url_for

from app.extensions import db
from app.models.statement_line_skip import StatementLineSkip
from app.services.statement_match import accept_match, release_match, skip_line
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import all_events, match_on, matches, purchases_of
from tests._filed_lines import an_envelope
from tests._made_transfers import MOVED, a_savings, a_transfer_line, make_transfer, transfers_of
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._undo_question import Asked, press
from tests._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import a_line


def test_a_match_asks_and_then_goes_back(auth_client, seed_user):
    """The purchase its answer made is removed with it, and the line waits again."""
    groceries = an_envelope(seed_user)
    line = a_line(seed_user, "La Cocina", "-31.34")
    answered = BankPage.opened(auth_client, seed_user["account"]).press("Groceries", line.id)

    asked = Asked(answered.press("Undo", line.id).html)

    assert match_on(line.id) is not None, "asking undoes nothing"
    after = BankPage.answering(auth_client, press(auth_client, asked))
    assert (matches(), purchases_of(groceries)) == (EMPTY_TUPLE, EMPTY_TUPLE)
    assert (after.ids("unanswered"), after.ids("done")) == ([line.id], EMPTY_LIST)
    assert "line needs you again." in after.html


def test_a_skipped_line_goes_straight_back(auth_client, seed_user):
    """It had recorded no money, so there is nothing to list."""
    line = a_line(seed_user, "Fee Refund", "3.00")
    BankPage.opened(auth_client, seed_user["account"]).press("Skip", line.id)
    skipped = BankPage.opened(auth_client, seed_user["account"], skipped=1)
    door, fields = skipped.sent("Undo", line.id, script=False)

    after = BankPage.answering(
        auth_client, auth_client.post(door, data=dict(fields), follow_redirects=True),
    )

    assert "No skipped lines" in after.html, "he is still where he pressed it"
    assert "The line is back in the list." in after.html
    waiting = BankPage.opened(auth_client, seed_user["account"])
    assert waiting.ids("unanswered") == [line.id]
    assert all_events() == EMPTY_TUPLE


def test_another_owners_skip_stays_skipped(auth_client, seed_user, second_user):
    """No page of his names it, so the press is written by hand, on his own account."""
    theirs = a_line(second_user, "Someone Elses Shop", "-9.00")
    recorded = skip_line(theirs.id, second_user["user"].id, second_user["account"].id)
    db.session.commit()

    answer = auth_client.post(
        url_for("accounts.unskip_from_reconcile", account_id=seed_user["account"].id),
        data={"skip_id": recorded.skip_id},
    )

    db.session.expire_all()
    assert answer.status_code == 302
    assert db.session.get(StatementLineSkip, recorded.skip_id) is not None


def test_the_last_line_that_shows_a_transfer_takes_it_away(auth_client, seed_user):
    """Checking's line made it and Rainy Day's was matched to it; Checking's is undone, so the
    transfer is Rainy Day's line's to take away, and its question says so (ruling#5259)."""
    savings = a_savings(seed_user)
    line = a_transfer_line(seed_user, merchant="Online Transfer")
    made = make_transfer(seed_user, line, savings)
    db.session.commit()
    (transfer,) = transfers_of(seed_user)
    theirs = a_line(seed_user, "Online Transfer", str(MOVED), account=savings)
    scope = a_scope(seed_user, savings)
    accept_match(
        a_submission(scope, line=theirs, transfers=[transfer]), scope, filed_at_import=False,
    )
    db.session.commit()
    release_match(made.match_id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()

    asked = Asked(
        BankPage.opened(auth_client, savings, all=1).press("Undo", theirs.id).html,
    )

    assert asked.groups == {"Removed": [(
        "Transfer from Checking", "$500.00",
        "The Transfer button made it and no other bank line shows it, so it goes from both "
        "accounts.",
    )]}
    told = " ".join(press(auth_client, asked).get_data(as_text=True).split())
    db.session.expire_all()
    assert "Match undone. Transfer from Checking ($500.00) is removed." in told
    assert (transfers_of(seed_user), matches()) == (EMPTY_LIST, EMPTY_TUPLE)
