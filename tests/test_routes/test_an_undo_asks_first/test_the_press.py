"""An undo's two presses: the first asks and changes nothing, the second does what was asked.

The question is the undo itself, done and taken back, and the second press is refused where it
would no longer do what the question listed (step#7253, Decisions 6606 and 6607).

The figures are made up.  Days are counted from the seeded paycheck's first day.
"""

import logging
import re
from contextlib import contextmanager
from decimal import Decimal

import pytest

from app.extensions import db
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_DOOR_REFUSED,
    EVT_STATEMENT_MATCH_RELEASED,
)
from tests._empty import EMPTY_LIST
from tests._events import (
    all_events,
    bought,
    match_on,
    matches,
    paid,
    shown,
    undone_by,
)
from tests._plans import a_plan, day_of
from tests._undo_outcomes import a_match_that_may_not_be_undone, an_envelope_filled_from
from tests._undo_question import ask, press
from tests.test_routes._reconcile_page import reconcile_url, release_url
from tests.test_routes._undo_a_match import (
    REMOVED,
    STAYS,
    UNPAID,
    ask_to_undo,
    said_day,
    told_by,
)

_OUT_OF_DATE = (
    "This has changed since you were asked, so nothing was done.  Press Undo again to see what "
    "it would do now."
)


@pytest.fixture(name="store_b")
def _store_b(seed_user):
    """Store B's envelope, made by two lines of $10.00 and $20.00, and each line's match."""
    envelope, _, lines = an_envelope_filled_from(seed_user, ("10.00", 1), ("20.00", 2))
    return envelope, [match_on(line.id) for line in lines]


def _on_the_books():
    """Everything recorded, and every match, as the database holds it now."""
    db.session.expire_all()
    return all_events(), matches()


@contextmanager
def _listening(caplog):
    """Hear what the press inside logs, and nothing the case's own staging did."""
    caplog.clear()
    with caplog.at_level(logging.INFO):
        yield


def _said(caplog):
    """The business events the request under test logged, by name."""
    return [
        record.event for record in caplog.records
        if getattr(record, "category", None) == BUSINESS
    ]


class TestAsking:
    """The first press."""

    @pytest.mark.parametrize("dialog", [True, False])
    def test_it_changes_nothing_and_says_nothing_happened(
        self, auth_client, store_b, caplog, dialog,
    ):
        """A purchase it would remove is still there, and no log says it was deleted."""
        _, [first, _] = store_b
        before = _on_the_books()

        with _listening(caplog):
            asked = ask_to_undo(auth_client, first, dialog=dialog)

        assert REMOVED in asked.groups
        assert _on_the_books() == before
        assert _said(caplog) == EMPTY_LIST

    def test_twice_it_asks_the_same(self, auth_client, store_b):
        """Nothing of the first is left for the second to read."""
        _, [first, _] = store_b

        assert ask_to_undo(auth_client, first).form["asked"] == (
            ask_to_undo(auth_client, first).form["asked"]
        )

    def test_one_that_is_refused_is_logged(self, auth_client, seed_user, seed_periods, caplog):
        """The reason is on the page, and one warning names its class."""
        account, line, _, _ = a_match_that_may_not_be_undone(seed_user, seed_periods)

        with _listening(caplog):
            asked = ask(
                auth_client, release_url(account.id), match_id=undone_by(match_on(line.id)),
            )

        assert asked.action is None and asked.refusal is not None
        assert _said(caplog) == [EVT_STATEMENT_DOOR_REFUSED]


class TestDoing:
    """The question's own button."""

    def test_the_receipt_says_what_the_question_listed(self, auth_client, seed_user, store_b):
        """$10.00 goes; the envelope stays, since the $20.00 is still in it."""
        _, [first, second] = store_b

        category, said = told_by(auth_client, ask_to_undo(auth_client, first))

        assert category == "info"
        assert said == (
            f"Match undone.  Store B: STORE B 10.00 ($10.00) is removed.  The Store B envelope "
            f"(closed {said_day(seed_user, 2)}) stays and still counts.  The bank's "
            f"{said_day(seed_user, 1)} line is back among the lines to explain."
        )
        recorded, standing = _on_the_books()
        assert [event.amount for event in recorded] == [Decimal("20.00")]
        assert standing == (second,)

    def test_an_unpaid_bill_is_told_with_its_plan(self, auth_client, seed_user):
        """Planned at $120.00, which only its match said was paid."""
        match = shown(
            a_plan(seed_user, "Dues", "120.00"), Decimal("-120.00"), day_of(seed_user, 3),
        )

        _, said = told_by(auth_client, ask_to_undo(auth_client, match))

        assert said == (
            f"Match undone.  Dues (planned $120.00) is unpaid again.  The bank's "
            f"{said_day(seed_user, 3)} line is back among the lines to explain."
        )

    def test_what_it_did_is_logged_once_it_is_saved(self, auth_client, store_b, caplog):
        """The purchase's removal and the undo, and nothing twice."""
        _, [first, _] = store_b
        asked = ask_to_undo(auth_client, first)

        with _listening(caplog):
            press(auth_client, asked, follow=False)

        logged = _said(caplog)
        assert logged.count(EVT_STATEMENT_MATCH_RELEASED) == 1
        assert len(logged) == len(set(logged)) > 1

    def test_a_press_that_was_asked_nothing_is_asked(self, auth_client, store_b):
        """A page open since before the question existed posts no code: it undoes nothing."""
        _, [first, _] = store_b
        asked = ask_to_undo(auth_client, first)
        before = _on_the_books()

        again = auth_client.post(asked.action, data={
            name: value for name, value in asked.form.items() if name != "asked"
        })

        assert again.status_code == 200
        assert "Undo this match?" in again.get_data(as_text=True)
        assert _on_the_books() == before


class TestAQuestionOutOfDate:
    """Something changed between the two presses, so nothing is done."""

    def _refused(self, client, asked, caplog):
        """Press *asked*'s button, and return what the page says; the books stand as they were."""
        before = _on_the_books()
        with _listening(caplog):
            said = told_by(client, asked)
        assert _on_the_books() == before
        assert _said(caplog) == [EVT_STATEMENT_DOOR_REFUSED]
        return said

    def test_an_item_that_would_now_stay(self, auth_client, seed_user, caplog):
        """Asked, the envelope goes; then he puts $4.00 of batteries in it."""
        envelope, _, [line] = an_envelope_filled_from(seed_user, ("10.00", 1))
        asked = ask_to_undo(auth_client, match_on(line.id))
        assert STAYS not in asked.groups
        bought(envelope, Decimal("4.00"), day_of(seed_user, 2), description="Batteries")
        db.session.commit()

        assert self._refused(auth_client, asked, caplog) == ("danger", _OUT_OF_DATE)

        assert STAYS in ask_to_undo(auth_client, match_on(line.id)).groups

    def test_a_figure_that_would_now_be_another(self, auth_client, seed_user, caplog):
        """Asked, the bill is planned at $120.00; then he prices it at $130.00."""
        bill = a_plan(seed_user, "Dues", "120.00")
        match = shown(bill, Decimal("-120.00"), day_of(seed_user, 3))
        asked = ask_to_undo(auth_client, match)
        [version] = bill.template.amount_versions
        version.amount = Decimal("130.00")
        db.session.commit()

        assert self._refused(auth_client, asked, caplog) == ("danger", _OUT_OF_DATE)

        assert ask_to_undo(auth_client, match).groups == {
            UNPAID: [("Dues", "planned $130.00", "Only this match said it was paid.")],
        }

    def test_one_undone_in_another_tab(self, auth_client, store_b, caplog):
        """The same question's button pressed in both."""
        _, [first, _] = store_b
        asked = ask_to_undo(auth_client, first)
        told_by(auth_client, asked)

        assert self._refused(auth_client, asked, caplog) == (
            "danger", "That match is no longer there.  Reload the page; nothing was changed.",
        )

    def test_the_question_of_another_match(self, auth_client, store_b, caplog):
        """The code of one question does not press another."""
        _, [first, second] = store_b
        asked = ask_to_undo(auth_client, first)
        asked.form["match_id"] = str(undone_by(second))

        assert self._refused(auth_client, asked, caplog) == ("danger", _OUT_OF_DATE)


class TestWithScriptingOff:
    """The same list, as a page of its own."""

    def test_the_page_asks_does_and_comes_back(self, auth_client, seed_user):
        """Pressed on the Explained tab: Cancel leads back there, and so does the undo."""
        payment = paid(a_plan(seed_user, "Dues", "115.00"), on=day_of(seed_user, 3))
        match = shown(payment, Decimal("-115.00"), day_of(seed_user, 3))
        db.session.commit()
        account_id, where = seed_user["account"].id, {"match_id": undone_by(match)}
        url = release_url(account_id, tab="explained")

        page = ask(auth_client, url, dialog=False, **where)
        dialog = ask(auth_client, url, **where)

        assert "<html" in page.body and "<html" not in dialog.body
        assert (page.title, page.lines, page.groups) == (
            dialog.title, dialog.lines, dialog.groups,
        )
        assert (page.form["asked"], page.action) == (dialog.form["asked"], dialog.action)
        back = reconcile_url(account_id, "explained")
        assert f'<a class="btn btn-secondary" href="{back}">Cancel</a>' in page.body
        assert press(auth_client, page, follow=False).headers["Location"] == back
        assert not matches()

    def test_a_refusal_has_the_way_back_and_no_button(
        self, auth_client, seed_user, seed_periods,
    ):
        """What the dialog says, over a link back."""
        account, line, _, _ = a_match_that_may_not_be_undone(seed_user, seed_periods)

        asked = ask(
            auth_client, release_url(account.id, tab="explained"), dialog=False,
            match_id=undone_by(match_on(line.id)),
        )

        assert asked.refusal.startswith("Undo is refused: ")
        assert asked.action is None
        assert re.search(
            rf'<a [^>]*href="{re.escape(reconcile_url(account.id, "explained"))}">Go back</a>',
            asked.body,
        )
