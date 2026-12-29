"""Plan step ``credit_card:CC-5-4a-5b``: the purchase list's X, and the lock in its place.

A purchase a bank line is matched to is not deleted until its match is undone (**ruling#563**):
where its X would be stands a lock, which on a computer leads its owner to the match
(**ruling#7558**), and what a lock means is said once for the list (ruling#7345).  A page
drawn before the match still shows the X, and pressing it is refused.  Until step#7253 the X
took the purchase and freed the line in one press, naming it first (rulings **R-CC80** and
**R-CC127**).

Ruling **R-CC132** (2026-10-04, "Refuse, shown first") for a companion: *"On the companion
page a matched purchase has no X; in its place: 'Matched to the bank statement: only the
account owner can delete it.' A page drawn before the match still shows the X; pressing it is
refused: 'Kroger is matched to a line on the bank statement, so only the
account owner can delete it.'"*  No page of hers names the owner's bank line (**R-CC130**).

What is graded is what each control POSTS -- read off the rendered page (the
X's address, the edit form's controls), never a hand-picked payload -- and what
the door does with it, read back after a commit.  What a phone's list draws is
``test_a_purchase_opens_at_a_tap``'s, and the edit form's boxes
``test_a_matched_items_boxes_are_locked``'s.
"""

from __future__ import annotations

import html as html_lib
import re
from decimal import Decimal
from urllib.parse import parse_qsl

from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service
from tests._cards import add_card
from tests._events import event, match_on, matched, purchases_of, undone_by, unmatched
from tests._popup_presses import committed, refused
from tests._statement_forms import ReconcileFormReader
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import generate_row_of, make_expense_template, typed
from tests.test_routes._undo_button import said
from tests.test_routes.test_cc5_4a3_captions import (
    _claimed,
    _day,
)

#: The bank's own words for the Kroger line -- distinct from the purchase's
#: description, so a page that leaked the line would be caught naming it.
_KROGER_LINE = "KROGER #4471 ATLANTA GA"
#: What a companion's list says of its locks, once (ruling#7345, answer 6A).
_LOCK_NOTE = "A lock means the bank has it, so only the account owner can delete it."


def _groceries(seed_user, *, companion_visible=False):
    """A Projected $300.00 Groceries envelope on checking."""
    template = make_expense_template(
        db.session, seed_user, amount="300.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
        companion_visible=companion_visible,
    )
    txn = generate_row_of(template, seed_user["bootstrap_period"])
    db.session.commit()
    return txn


def _purchase(seed_user, txn, amount, description):
    """Record a purchase on *txn* through the add door."""
    entry = entry_service.create_entry(
        txn.id, seed_user["user"].id, entry_service.EntryDetails(
            figure=typed(Decimal(amount)), description=description,
            purchased_on=_day(seed_user),
        ),
    )
    db.session.commit()
    return event(entry.side.id)


def _matched_kroger(seed_user, *, companion_visible=False):
    """Groceries holding a $12.34 Kroger purchase matched to the bank's -$12.34 line."""
    txn = _groceries(seed_user, companion_visible=companion_visible)
    kroger = _purchase(seed_user, txn, "12.34", "Kroger")
    return txn, kroger, _match_kroger(seed_user, kroger)


def _match_kroger(seed_user, kroger):
    """Match checking's -$12.34 line to the purchase, as the Reconcile page does; return it."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-12.34",
        posted_on=_day(seed_user), description=_KROGER_LINE,
    )
    db.session.commit()
    matched(line, kroger)
    db.session.commit()
    return line


def _list(client, txn_id, *, editing=None):
    """The purchase list as the popover and the phone card draw it."""
    query = {"editing": editing} if editing is not None else {}
    response = client.get(
        f"/transactions/{txn_id}/entries", query_string=query,
    )
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _x(page, txn_id, entry_id):
    """The X button's tag for *entry_id*, or ``None`` when the list draws none."""
    tag = re.search(
        rf'<button[^>]*hx-delete="[^"]*/transactions/{txn_id}/entries/'
        rf'{entry_id}(?:\?[^"]*)?"[^>]*>',
        page, re.S,
    )
    return tag.group(0) if tag else None


def _x_press(page, txn_id, entry_id):
    """What pressing the X sends: its path and its query (``?host=``), and nothing beside."""
    tag = _x(page, txn_id, entry_id)
    assert tag is not None, "the list draws no X for this purchase"
    assert "hx-vals" not in tag
    url = html_lib.unescape(re.search(r'hx-delete="([^"]*)"', tag).group(1))
    path, _sep, query = url.partition("?")
    return path, dict(parse_qsl(query, keep_blank_values=True))


def _lock(page, name):
    """Where the lock on the purchase called *name* leads, or ``None`` where it has none."""
    found = re.search(
        rf'<a [^>]*href="([^"]*)"[^>]*aria-label="{name} is matched to a bank line: '
        r'undo the match"', page, re.S,
    )
    return html_lib.unescape(found.group(1)) if found else None


def _confirm(tag):
    """The sentence the X's browser confirm asks."""
    return html_lib.unescape(re.search(r'hx-confirm="([^"]*)"', tag).group(1))


def _edit_form(page):
    """What a browser submits for the inline edit form, control by control."""
    start = page.index("<form hx-patch")
    reader = ReconcileFormReader()
    reader.feed(page[start:page.index("</form>", start)])
    return list(reader.fields), re.search(
        r'hx-patch="([^"]*)"', page[start:],
    ).group(1)


def _add_form(page, txn_id):
    """The add-purchase form's controls as rendered, and its URL."""
    start = page.index(f'hx-post="/transactions/{txn_id}/entries')
    start = page.rindex("<form", 0, start)
    reader = ReconcileFormReader()
    reader.feed(page[start:page.index("</form>", start)])
    url = html_lib.unescape(re.search(r'hx-post="([^"]*)"', page[start:]).group(1))
    return list(reader.fields), reader.offerable, url


class TestTheOwnersX:
    """The owner's list, on a computer: an X on each purchase, and a lock on a matched one."""

    def test_a_matched_purchase_has_a_lock_that_leads_to_its_match(
        self, app, auth_client, seed_user,
    ):
        """In the X's place, and what a lock means is said once, below the list."""
        with app.app_context():
            txn, kroger, line = _matched_kroger(seed_user)
            publix = _purchase(seed_user, txn, "8.00", "Publix")

            page = _list(auth_client, txn.id)

            assert _x(page, txn.id, kroger.ref) is None
            assert _lock(page, "Kroger") == (
                f"/accounts/{seed_user['account'].id}/statements/reconcile"
                f"?tab=explained&all=1#act-{undone_by(match_on(line.id))}"
            )
            assert _x(page, txn.id, publix.ref) is not None, "an unmatched one keeps its X"
            assert _lock(page, "Publix") is None
            assert said(page).count(
                "Matched to a bank line. To delete one, undo its match first: press its lock.",
            ) == 1

    def test_with_a_card_to_put_it_on_the_sentence_says_that_too(
        self, app, auth_client, seed_user,
    ):
        """The CC box goes with the X, so the one sentence answers for both."""
        with app.app_context():
            add_card(seed_user, "Visa")
            txn, _kroger, _line = _matched_kroger(seed_user)

            assert (
                "Matched to a bank line. To delete one or put it on a card, undo its match first:"
            ) in said(_list(auth_client, txn.id))

    def test_an_unmatched_purchase_asks_and_is_deleted(self, app, auth_client, seed_user):
        """A purchase no match names: "Delete this entry?", and the press goes ahead."""
        with app.app_context():
            txn = _groceries(seed_user)
            plain = _purchase(seed_user, txn, "8.00", "Publix")

            page = _list(auth_client, txn.id)
            assert _confirm(_x(page, txn.id, plain.ref)) == "Delete this entry?"
            assert "Matched to" not in said(page)
            path, query = _x_press(page, txn.id, plain.ref)

            assert auth_client.delete(path, query_string=query).status_code == 200
            committed()
            assert event(plain.ref) is None

    def test_a_list_drawn_before_the_match_is_refused_and_drawn_again(
        self, app, auth_client, seed_user,
    ):
        """The X read before another tab matched Kroger: refused, with its lock drawn now.

        Once the match is undone its X is back and deletes it.
        """
        with app.app_context():
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            path, query = _x_press(_list(auth_client, txn.id), txn.id, kroger.ref)
            line = _match_kroger(seed_user, kroger)

            answer = auth_client.delete(path, query_string=query)

            assert answer.headers["Shekel-Designed-Fragment"] == "1"
            body = answer.get_data(as_text=True)
            assert _x(body, txn.id, kroger.ref) is None
            assert _lock(body, "Kroger") is not None
            refused(
                answer, "this is matched to a line on the bank statement, so it cannot be "
                "removed or moved to another account. To do that, undo the match first.",
            )
            assert event(kroger.ref) is not None
            assert _claimed(seed_user, line)

            unmatched(match_on(line.id))
            committed()
            path, query = _x_press(_list(auth_client, txn.id), txn.id, kroger.ref)
            assert auth_client.delete(path, query_string=query).status_code == 200
            committed()
            assert event(kroger.ref) is None


class TestACompanionIsNeverShownTheOwnersLines:
    """Ruling R-CC132 ("Refuse, shown first"), and R-CC130 before it."""

    def test_a_matched_purchase_has_no_x_and_says_why(
        self, app, companion_client, seed_user,
    ):
        """No X over Kroger, a note saying why below the list, and the line named nowhere.

        The note's words are ruling#7345's, said once for the list.
        """
        with app.app_context():
            txn, kroger, _line = _matched_kroger(
                seed_user, companion_visible=True,
            )
            publix = _purchase(seed_user, txn, "8.00", "Publix")

            page = companion_client.get(
                f"/companion/period/{txn.pay_period_id}",
            ).get_data(as_text=True)

            assert _x(page, txn.id, kroger.ref) is None
            assert _LOCK_NOTE in " ".join(page.split())
            assert _KROGER_LINE not in page
            assert "undo" not in said(page)
            plain = _x(page, txn.id, publix.ref)
            assert plain is not None, "an unmatched purchase keeps its X"
            assert _confirm(plain) == "Delete this entry?"

    def test_a_companions_x_is_refused_with_the_rulings_sentence(
        self, app, companion_client, seed_user,
    ):
        """A page drawn before the match still shows the X: the press is refused.

        It says who can, and not to undo a match she is never shown.
        """
        with app.app_context():
            txn = _groceries(seed_user, companion_visible=True)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            page = companion_client.get(
                f"/companion/period/{txn.pay_period_id}",
            ).get_data(as_text=True)
            path, query = _x_press(page, txn.id, kroger.ref)
            line = _match_kroger(seed_user, kroger)

            answer = companion_client.delete(path, query_string=query)

            body = answer.get_data(as_text=True)
            assert _KROGER_LINE not in body
            assert "undo the match" not in body
            refused(
                answer, "Kroger is matched to a line on the bank statement, so only the "
                "account owner can change or delete it.",
            )
            assert event(kroger.ref) is not None
            assert _claimed(seed_user, line)

    def test_a_companions_card_refund_goes_on_the_owners_card(
        self, app, companion_client, seed_user,
    ):
        """A companion's card refund, posted from the rendered form, goes on the owner's card.

        It was refused (R-CC132) while the add form's card refund could bring
        an old flagged line's card total to zero and delete the payback whose
        payment a match named.  Since task#2930 the form files the refund ON
        the owner's card (ruling#2888), a credit on the card: by the CC tick
        until step#7082, whose Decision gives a phone's form one "Paid with"
        that posts the account.  The old line and its payback went at
        step#1034, so the envelope here holds one plain $60.00 purchase beside
        it.
        """
        with app.app_context():
            txn = _groceries(seed_user, companion_visible=True)
            card = _purchase(seed_user, txn, "60.00", "Kroger")
            visa = add_card(seed_user, "Visa")
            db.session.commit()
            page = companion_client.get(
                f"/companion/period/{txn.pay_period_id}",
            ).get_data(as_text=True)
            fields, offerable, url = _add_form(page, txn.id)
            assert ("account_id", str(visa.id)) in offerable
            posted = dict(fields)
            posted.update(
                amount="60.00", direction="refund", description="Return",
                account_id=str(visa.id),
            )

            admitted = companion_client.post(url, data=posted)

            assert admitted.status_code == 200
            committed()
            refund = next(
                one for one in purchases_of(db.session.get(Transaction, txn.id))
                if one.ref != card.ref
            )
            assert (refund.side.account_id, refund.amount) == (
                visa.id, Decimal("-60.00"),
            )

    def test_a_crafted_phone_card_draws_no_line_for_a_companion(
        self, app, companion_client, seed_user,
    ):
        """The phone card's ``can_edit`` comes back from the browser; it decides nothing here.

        A companion's Mark Paid crafted with ``can_edit=1`` and a bad figure
        answers the re-drawn phone card (422).  Its purchase list is drawn
        for the SESSION's user, so its lock is hers and no line is named
        (rulings R-CC130 / R-CC132).
        """
        with app.app_context():
            txn, kroger, _line = _matched_kroger(
                seed_user, companion_visible=True,
            )

            response = companion_client.post(
                f"/transactions/{txn.id}/mark-done",
                data={
                    "render": "mobile_card", "card_prefix": "tp",
                    "can_edit": "1", "settled_amount": "-5",
                },
            )

            assert response.status_code == 422
            body = response.get_data(as_text=True)
            assert "Kroger" in body, "the card and its purchase list are drawn"
            assert _x(body, txn.id, kroger.ref) is None
            assert _LOCK_NOTE in " ".join(body.split())
            assert "undo" not in said(body)
            assert _KROGER_LINE not in body
