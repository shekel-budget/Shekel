"""Undo beside each answered line: a match asks first, and a skipped line goes straight back.

step#7759.  What Undo of a match asks and does is graded in
``tests/test_routes/test_an_undo_asks_first``.  These hold that the page's own button reaches it,
and where he is afterwards.
"""

from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import all_events, match_on, matches, purchases_of
from tests._filed_lines import an_envelope
from tests._undo_question import Asked, press
from tests.test_routes._bank_page import BankPage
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
