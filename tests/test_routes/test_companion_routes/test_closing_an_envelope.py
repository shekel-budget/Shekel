"""A companion closes an envelope: the question asked first, and what the answer does.

step#7082, ruling#7349 (4B): "Close this envelope" stands at the foot of an open card,
asks before it closes, and says where the money left goes.  The owner's "Mark Paid",
and a bill's, are one press as they were (ruling#7345, 7A).

The money, worked by hand: Gas is planned at $80.00.  With $57.75 bought, $22.25 is
left, and closing it gives checking that $22.25 back.  With $80.00 bought nothing is
left, nor with $90.00.  With nothing bought the close records all $80.00 as spent, so
checking is where it was.
"""

import re
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._events import payment_of
from tests.test_routes._statement_forms import ReconcileFormReader

from ._helpers import checking_after, gas_with


def _foot(browser, row):
    """The part of *row*'s card that closes it, on the companion's page."""
    page = browser.get("/companion/").get_data(as_text=True)
    start = page.index('<div class="close-envelope', page.index(f'id="card-tp-{row.id}"'))
    return page[start:page.index("</form>", start)]


def _question(foot):
    """What the foot asks before it closes, as it is read."""
    return " ".join(unescape(re.search(r"<p[^>]*>(.*?)</p>", foot, re.S)[1]).split())


def _press_yes(browser, foot):
    """Send the question's own form, every control as the page drew it."""
    reader = ReconcileFormReader()
    reader.feed(foot[foot.index("<form"):])
    return browser.post(re.search(r'hx-post="([^"]+)"', foot)[1], data=dict(reader.fields))


class TestTheQuestion:
    """What is said before the press, off the figures the card shows."""

    @pytest.mark.parametrize(("spent", "asked"), [
        (("12.35", "45.40"), "Close Gas? The $22.25 left goes back to Checking."),
        (("80.00",), "Close Gas? Nothing is left in it."),
        (("90.00",), "Close Gas? Nothing is left in it."),
        ((), "Record the whole $80.00 as spent?"),
    ])
    def test_it_says_where_the_money_goes(self, companion_client, seed_user, now, spent, asked):
        """$22.25 left, none left, $10.00 over, and nothing bought at all."""
        foot = _foot(companion_client, gas_with(seed_user, spent, period=now))

        assert _question(foot) == asked
        link = "Close this envelope" if spent else "All spent, nothing to list"
        assert link in foot[:foot.index('class="collapse"')]

    def test_it_is_folded_until_the_link_is_pressed(self, companion_client, seed_user, now):
        """The press that closes is inside the fold, and "Keep it open" folds it again."""
        row = gas_with(seed_user, ("57.75",), period=now)
        foot = _foot(companion_client, row)
        shown, folded = foot.split('<div class="collapse" ')

        assert "submit" not in shown
        assert 'type="submit"' in folded
        target = f'data-bs-target="#card-close-tp-{row.id}"'
        assert shown.count(target) == 1
        assert re.search(rf"{re.escape(target)}[^>]*>Keep it open<", folded)


class TestTheAnswer:
    """What "Yes" does is what the question said."""

    def test_the_money_left_goes_back(self, companion_client, seed_user, now):
        """Checking ends the paycheck $22.25 higher, and the card offers the Undo."""
        row = gas_with(seed_user, ("12.35", "45.40"), period=now)
        before = checking_after(seed_user, now)

        answer = _press_yes(companion_client, _foot(companion_client, row))

        assert answer.status_code == 200
        assert checking_after(seed_user, now) == before + Decimal("22.25")
        card = answer.get_data(as_text=True)
        assert f'hx-post="/transactions/{row.id}/reopen"' in card
        assert "close-envelope" not in card

    def test_all_spent_records_the_whole_plan(self, companion_client, seed_user, now):
        """$80.00 is paid, checking is where it was, and it is theirs to undo."""
        row = gas_with(seed_user, period=now)
        before = checking_after(seed_user, now)

        answer = _press_yes(companion_client, _foot(companion_client, row))

        assert answer.status_code == 200
        assert payment_of(db.session.get(Transaction, row.id)).amount == Decimal("80.00")
        assert checking_after(seed_user, now) == before
        assert companion_client.post(f"/transactions/{row.id}/reopen", data={
            "card_prefix": "tp",
            "version_id": db.session.get(Transaction, row.id).version_id,
        }).status_code == 200
        db.session.expire_all()
        assert (
            db.session.get(Transaction, row.id).status_id
            == ref_cache.status_id(StatusEnum.PROJECTED)
        )


class TestWhoIsAsked:
    """The question is the companion's, over an envelope."""

    def test_a_bill_is_marked_paid(self, companion_client, seed_user, now):
        """A bill is paid, not closed: its one button is as it was."""
        row = gas_with(seed_user, period=now, track=False)
        page = companion_client.get("/companion/").get_data(as_text=True)

        assert f'id="card-tp-{row.id}"' in page
        assert "Mark Paid" in page
        assert "close-envelope" not in page

    def test_the_owners_phone_keeps_mark_paid(self, auth_client, seed_user, now):
        """His card says what is spent of it, what remains, and Mark Paid (7A)."""
        row = gas_with(seed_user, ("57.75",), period=now)
        page = auth_client.get("/grid").get_data(as_text=True)
        card = page[page.index(f'id="card-tp-{row.id}"'):]
        card = card[:card.index("Open Full")]

        assert "$58 / $80" in card
        assert "$22 left" in card
        assert "Remaining" in card
        assert "Mark Paid" in card
        assert "close-envelope" not in page
