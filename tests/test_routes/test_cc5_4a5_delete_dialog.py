"""Plan step ``credit_card:CC-5-4a-5``: a row's delete dialog posts the purchases it named.

Ruling **R-CC131** (developer 2026-10-04, "Refuse and redraw", fulfilling
ruling **R-CC96**'s clause), verbatim: *"The dialog also sends back the purchases it named. At
10:02 they differ, so nothing is deleted and the popover redraws under your
'Redraw all' ruling, its dialog now asking 'Delete Groceries and the 1
purchase under it?' with the $12.34 shown. You decide with it in view."*

A purchase a bank line is matched to is not deleted with its row until that match is undone
(**ruling#563**, **ruling#7558**).

Every request is read off the rendered card (the Delete button's
``hx-vals``), never a hand-picked payload; a refusal is graded by a commit and
a re-read.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service
from tests._events import Plan, event, events_of, match_on, matched, purchases_of, unmatched
from tests._popup_presses import committed, delete_values, refused
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import generate_row_of, make_expense_template
from tests.test_routes._undo_button import why_not
from tests.test_routes.test_cc5_4a3_captions import _claimed, _day, _popover


class TestAMatchedPurchaseHoldsTheDelete:
    """Groceries, its popup open in one tab while another matches a purchase under it.

    The item's own payment matched is ``test_an_undo_waits_for_its_match``'s.
    """

    def test_a_delete_drawn_before_the_match_is_refused(self, app, auth_client, seed_user):
        """Kroger is named by the question, and its bank line keeps it and the row."""
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            kroger = _kroger(seed_user, txn_id)
            stale = delete_values(_popover(auth_client, txn_id), txn_id)
            assert stale == {"shown_purchases": str(kroger)}
            line = _its_line(seed_user, kroger)

            refused(
                auth_client.delete(f"/transactions/{txn_id}", query_string=stale),
                "this is matched to a line on the bank statement, so it cannot be removed or "
                "moved to another account. To do that, undo the match first.",
            )

            row = db.session.get(Transaction, txn_id)
            assert not row.is_deleted
            assert [one.ref for one in purchases_of(row)] == [kroger]
            assert _claimed(seed_user, line)

    def test_it_is_deleted_once_the_match_is_undone(self, app, auth_client, seed_user):
        """The popup drawn then has its Delete back, and it takes the purchase too."""
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            line = _its_line(seed_user, _kroger(seed_user, txn_id))
            assert why_not(_popover(auth_client, txn_id), "Delete it") == (
                "Its purchase is matched to a bank line. Undo the match first."
            )
            unmatched(match_on(line.id))
            db.session.commit()

            response = auth_client.delete(
                f"/transactions/{txn_id}",
                query_string=delete_values(_popover(auth_client, txn_id), txn_id),
            )

            assert response.status_code == 200
            committed()
            assert db.session.get(Transaction, txn_id) is None
            assert not events_of(Plan(txn_id))


class TestTheDeleteDialogIsCheckedAgainstThePurchasesItNamed:
    """Ruling R-CC131 (developer 2026-10-04, "Refuse and redraw"), fulfilling R-CC96's clause."""

    def test_a_purchase_added_after_the_dialog_was_drawn_is_refused_and_redrawn(
        self, app, auth_client, seed_user,
    ):
        """R-CC131's own example: a dialog drawn at 10:00, a $12.34 purchase at 10:01, Delete.

        Nothing is deleted, the popover is redrawn with the purchase named
        above it, and the redrawn dialog -- now counting it -- goes ahead.
        """
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            stale = delete_values(_popover(auth_client, txn_id), txn_id)
            assert stale == {"shown_purchases": ""}
            kroger = _kroger(seed_user, txn_id)

            response = auth_client.delete(
                f"/transactions/{txn_id}", query_string=stale,
            )

            assert response.status_code == 400
            assert response.headers["HX-Retarget"] == f"#txn-full-edit-{txn_id}"
            assert response.headers["HX-Reswap"] == "outerHTML"
            html = response.get_data(as_text=True)
            day = _day(seed_user)
            assert (
                "Nothing was saved: this page was out of date. Groceries now "
                "holds 1 purchase the page did not name "
                f"(Kroger, {day.month}/{day.day})." in html
            )
            assert "Here it is as it is now; press again to go ahead." in html
            assert "and the 1 purchase under it?" in html, (
                "R-CC131's picked question, word for word"
            )
            # "... with the $12.34 shown".
            assert "$12.34" in _the_cards_purchase_list(auth_client, html, txn_id)
            committed()
            row = db.session.get(Transaction, txn_id)
            assert not row.is_deleted
            assert [one.ref for one in purchases_of(row)] == [kroger]

            fresh = delete_values(html, txn_id)
            assert fresh == {"shown_purchases": str(kroger)}
            again = auth_client.delete(
                f"/transactions/{txn_id}", query_string=fresh,
            )

            assert again.status_code == 200
            committed()
            assert db.session.get(Transaction, txn_id) is None
            assert not events_of(Plan(txn_id)), "and its purchase went with it, named"

    def test_a_purchase_named_and_since_removed_is_refused(
        self, app, auth_client, seed_user,
    ):
        """Equality both ways: the dialog counted a purchase another tab has since deleted."""
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            kroger = _kroger(seed_user, txn_id)
            stale = delete_values(_popover(auth_client, txn_id), txn_id)
            assert stale == {"shown_purchases": str(kroger)}
            entry_service.delete_entry(kroger, seed_user["user"].id)
            db.session.commit()

            response = auth_client.delete(
                f"/transactions/{txn_id}", query_string=stale,
            )

            assert response.status_code == 400
            body = response.get_data(as_text=True)
            assert (
                "1 purchase the page named is no longer under Groceries."
                in body
            )
            assert "the page did not name" not in body
            committed()
            assert not db.session.get(Transaction, txn_id).is_deleted

    def test_a_purchase_swapped_for_another_is_refused(
        self, app, auth_client, seed_user,
    ):
        """Equality, not a count: the named Kroger gone, a Costco added while the dialog is open.

        The second review's M2: a comparison of COUNTS survived every test, and
        would delete $300.00 no dialog named.
        """
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            kroger = _kroger(seed_user, txn_id)
            stale = delete_values(_popover(auth_client, txn_id), txn_id)
            assert stale == {"shown_purchases": str(kroger)}
            entry_service.delete_entry(kroger, seed_user["user"].id)
            costco = _bought(seed_user, txn_id, "Costco", "300.00")

            response = auth_client.delete(
                f"/transactions/{txn_id}", query_string=stale,
            )

            assert response.status_code == 400
            day = _day(seed_user)
            body = response.get_data(as_text=True)
            assert (
                "Groceries now holds 1 purchase the page did not name "
                f"(Costco, {day.month}/{day.day}). 1 purchase the page named "
                "is no longer under Groceries." in body
            )
            committed()
            row = db.session.get(Transaction, txn_id)
            assert not row.is_deleted
            assert [one.ref for one in purchases_of(row)] == [costco]

    def test_a_delete_without_the_field_over_a_purchase_is_refused(
        self, app, auth_client, seed_user,
    ):
        """No dialog posts this; a request naming no purchase does not delete one."""
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            kroger = _kroger(seed_user, txn_id)

            response = auth_client.delete(f"/transactions/{txn_id}")

            assert response.status_code == 400
            assert "HX-Retarget" not in response.headers
            committed()
            row = db.session.get(Transaction, txn_id)
            assert not row.is_deleted
            assert [one.ref for one in purchases_of(row)] == [kroger]


class TestTheRefusalSaysWhatChanged:
    """The refusal's sentence: only what the page did not name, then what is gone."""

    def test_a_named_purchase_still_there_is_not_listed(
        self, app, auth_client, seed_user,
    ):
        """The dialog named Kroger; Aldi was added: only Aldi is listed, nothing is gone."""
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            _kroger(seed_user, txn_id)
            stale = delete_values(_popover(auth_client, txn_id), txn_id)
            _bought(seed_user, txn_id, "Aldi", "8.00")

            response = auth_client.delete(
                f"/transactions/{txn_id}", query_string=stale,
            )

            assert response.status_code == 400
            body = response.get_data(as_text=True)
            day = _day(seed_user)
            assert (
                "Groceries now holds 1 purchase the page did not name "
                f"(Aldi, {day.month}/{day.day})." in body
            )
            assert "Kroger" not in body.split("Here it is as it is now")[0]
            assert "no longer under" not in body

    def test_several_added_and_several_gone_are_counted_and_listed(
        self, app, auth_client, seed_user,
    ):
        """Two named purchases gone, two others added: the plural forms and the list."""
        with app.app_context():
            txn = _groceries(seed_user)
            txn_id = txn.id
            first = _kroger(seed_user, txn_id)
            second = _bought(seed_user, txn_id, "Aldi", "8.00")
            stale = delete_values(_popover(auth_client, txn_id), txn_id)
            assert stale["shown_purchases"] == ",".join(
                str(i) for i in sorted((first, second))
            )
            entry_service.delete_entry(first, seed_user["user"].id)
            entry_service.delete_entry(second, seed_user["user"].id)
            db.session.commit()
            # Two days, so the listed order is the purchases' own (entries
            # are ordered by the day bought), not an accident of a tie.
            later = _day(seed_user) + timedelta(days=1)
            _bought(seed_user, txn_id, "Target", "45.00", on=later)
            _bought(seed_user, txn_id, "Costco", "300.00")

            response = auth_client.delete(
                f"/transactions/{txn_id}", query_string=stale,
            )

            assert response.status_code == 400
            day = _day(seed_user)
            assert (
                "Groceries now holds 2 purchases the page did not name "
                f"(Costco, {day.month}/{day.day}; Target, {later.month}/"
                f"{later.day}). 2 purchases the page named are no longer under "
                "Groceries." in response.get_data(as_text=True)
            )
            committed()
            assert len(purchases_of(db.session.get(Transaction, txn_id))) == 2


def _the_cards_purchase_list(client, html, txn_id):
    """The purchase list a drawn card loads, fetched as htmx would fire its loader.

    The loader is read off the card itself (its ``hx-get`` on load), and the
    list prints each figure through the one ``money`` macro.
    """
    loader = re.search(
        rf'<div hx-get="([^"]+)"\s+hx-trigger="load"[^>]*'
        rf'id="entry-list-{txn_id}"', html,
    )
    assert loader is not None, "the card loads no purchase list"
    listed = client.get(loader.group(1))
    assert listed.status_code == 200
    return listed.get_data(as_text=True)


def _bought(seed_user, txn_id, description, amount, on=None):
    """A purchase of *amount* at *description* on *on* (default ``_day``) under *txn_id*."""
    entry = entry_service.create_entry(
        txn_id, seed_user["user"].id, entry_service.EntryDetails(
            figure=Decimal(amount), description=description,
            purchased_on=on or _day(seed_user),
        ),
    )
    db.session.commit()
    return entry.side.id


def _groceries(seed_user):
    """This period's recurring $300.00 Groceries envelope, holding no purchase."""
    template = make_expense_template(
        db.session, seed_user, amount="300.00", name="Groceries",
        category_key="Rent", is_envelope=True,
    )
    txn = generate_row_of(template, seed_user["bootstrap_period"])
    db.session.commit()
    return txn


def _its_line(seed_user, purchase_ref):
    """Match checking's -$12.34 line to the purchase, as another tab would; return the line."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-12.34", posted_on=_day(seed_user),
        description="KROGER #4471",
    )
    db.session.commit()
    matched(line, event(purchase_ref))
    db.session.commit()
    return line


def _kroger(seed_user, txn_id):
    """A $12.34 Kroger purchase added under *txn_id* -- the companion's, at 10:01."""
    return _bought(seed_user, txn_id, "Kroger", "12.34")
