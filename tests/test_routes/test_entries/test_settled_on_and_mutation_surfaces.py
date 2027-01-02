"""Transaction entry route tests: settled_on on the entry edit form, and the host parameter's
grid-cell refresh after each mutation.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.routes._mobile_card import THE_CARD_PRESSED
from app.utils.dates import display_today

from tests._cards import add_card
from tests._events import bought, event, in_balance
from tests._grid_reads import cell_id
from tests._popups import bills_popup
from tests._test_helpers import append_balance_assertion, settle_instant_on
from tests._two_factor_sign_in import sign_in_seed_companion

from ._helpers import (
    _PURCHASED_ON,
    _ASSERTED_ON,
    _add_entry,
    _create_visible_tracked_txn,
    _create_other_user_txn,
)


def _the_cell_out_of_band(txn):
    """How the answer opens the grid cell of *txn* that it swaps in beside the list."""
    return f'<div id="{cell_id(txn)}" hx-swap-oob="true"'


class TestTheSettledOnEditPath:
    """``settled_on`` on the entry edit form -- the fact the toggle stood in for.

    The write door a user has for "when did my bank actually take this",
    replacing the toggle (plan step S1-c).  It is on the EDIT form and
    deliberately not on the ADD form: at the moment a purchase is recorded
    there is nothing to have observed, and a value typed then would be a
    forecast in a fact column.
    """

    def test_flipping_a_ticked_purchase_to_card_releases_its_link(
        self, app, auth_client, seed_user, seed_entry_template,
    ):
        """A reproducible unhandled 500, found by X-f3b's trace 2026-08-15.

        A CHECK of the table purchases had then (plan step
        X-f3a-1) refused a purchase that is BOTH flagged for a card and linked
        to a statement, and the edit door's flag flip once left the link
        standing, an ``IntegrityError`` no handler caught (reproduced on a
        production clone against entry 87).  Since task#3142 the
        tick MOVES the purchase onto the card instead of flagging it, and the
        link is a checking statement's, which never showed money on the card,
        so the move releases it (``money_writer.move_account``,
        ``fk_financial_event_sides_in_balance`` its storage half).  The
        posting day was checking's, so it goes with the old account
        (``entry_service._details.settle_day_after_move``).  Asserted on the
        account, the balance and the day -- a fix that swallowed the move would
        satisfy a status check alone.
        """
        with app.app_context():
            visa = add_card(seed_user, "Visa")
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger", purchased_on=_PURCHASED_ON)
            statement = append_balance_assertion(
                db.session, seed_user["account"],
                Decimal("1000.00"), settle_instant_on(_ASSERTED_ON),
            )
            in_balance(statement, entry)
            db.session.commit()

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"is_credit": "true", "tick_drawn": "true"},
            )

            assert resp.status_code == 200
            db.session.expire_all()
            moved = event(entry.ref).side
            assert moved.account_id == visa.id
            assert moved.in_balance_id is None, (
                "a checking statement never showed money on the card, so the "
                "statement it named is released rather than left to violate "
                "the key"
            )
            assert moved.bank_day is None

    def test_the_edit_form_records_a_posting_day(self, app, auth_client, seed_entry_template):
        """PATCHing ``settled_on`` stores it and fires ``balanceChanged``.

        The trigger matters as much as the column: recording a posting day can
        move every rendered projection (it is what lets the reservation stop
        holding the purchase back), so a surface showing a balance must
        recompute.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger", purchased_on=date(2026, 1, 5))
            assert entry.side.bank_day is None

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"settled_on": "2026-01-07"},
            )
            assert resp.status_code == 200
            assert resp.headers.get("HX-Trigger") == "balanceChanged"

            db.session.expire_all()
            assert event(entry.ref).side.bank_day.day == date(2026, 1, 7)

    def test_an_empty_value_clears_the_posting_day(self, app, auth_client, seed_entry_template):
        """An emptied date input puts the purchase back among the outstanding.

        This is a real user action -- "I marked this posted and my statement
        does not actually show it" -- and it is the reason the schema field
        carries ``allow_none``: without it an empty input would be dropped as
        "not provided" and the wrong observation would be unretractable
        through the UI.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(
                txn, "50.00", "Kroger", purchased_on=date(2026, 1, 5),
                bank_day=date(2026, 1, 7),
            )

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"settled_on": ""},
            )
            assert resp.status_code == 200

            db.session.expire_all()
            assert event(entry.ref).side.bank_day is None

    def test_a_posting_day_before_the_purchase_is_refused(
        self, app, auth_client, seed_entry_template,
    ):
        """Money cannot leave the account before it was spent.

        The door's own check (``entry_service._reject_settled_before_purchase``)
        so the user gets a message naming both dates rather than a 500 from the
        ``ck_financial_events_spent_by_its_stated_day`` IntegrityError.

        400, not 422: the date parses and the SCHEMA is satisfied, so this is
        the service refusing a semantically impossible pair rather than the
        form failing validation -- the same split every other entries route
        makes.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger", purchased_on=date(2026, 1, 5))

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"settled_on": "2026-01-04"},
            )

            assert resp.status_code == 400
            assert b"before you make it" in resp.data
            db.session.expire_all()
            assert event(entry.ref).side.bank_day is None

    def test_a_posting_day_after_today_is_refused(self, app, auth_client, seed_entry_template):
        """The upper bound plan step X-f3b added, and why it inverted.

        **This test asserted the OPPOSITE until X-f3b** (ruling **R-FM**), on a
        reason that was true then: a forward posting day was the conservative
        direction, because no assertion closed over it, so the purchase stayed
        outstanding and its whole budget stayed reserved.  A recorded posting
        day is now the moment the money leaves the book, so a forward one
        RELEASES the reservation today and books the cash later -- already-spent
        money back in today's projection, which is exactly what
        ``status_seam.reject_future_settle_day`` refuses on a transaction and
        why the two columns' rationales no longer differ.

        Nothing expressible is lost: "I bought this and my bank has not taken it
        yet" is ``settled_on`` LEFT EMPTY, which is what that state has always
        meant and which holds the whole budget back.  Measured before the bound
        was added: ZERO of 91 production purchases carried a forward day.

        The refusal must also leave the stored value ALONE -- a guard that
        refuses and writes anyway is worse than no guard.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger", purchased_on=date(2026, 1, 5))
            forward = display_today() + timedelta(days=3)

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"settled_on": forward.isoformat()},
            )

            assert resp.status_code == 400
            assert b"cannot be in the future" in resp.data
            db.session.expire_all()
            assert event(entry.ref).side.bank_day is None

    @pytest.mark.usefixtures("auth_client", "seed_entry_template")
    def test_another_users_entry_cannot_be_dated(self, app, auth_client):
        """PATCHing another user's entry returns 404 and writes nothing.

        Carried over from the retired toggle class: the ownership guard is the
        same one on the same shape of door, and dropping the toggle must not
        drop its IDOR coverage.
        """
        with app.app_context():
            other = _create_other_user_txn()
            other_entry = bought(
                other["transaction"], Decimal("50.00"), date(2026, 1, 5), description="Other",
            )
            db.session.commit()

            resp = auth_client.patch(
                f"/transactions/{other['transaction'].id}"
                f"/entries/{other_entry.ref}",
                data={"settled_on": "2026-01-07"},
            )
            assert resp.status_code == 404

            db.session.expire_all()
            assert event(other_entry.ref).side.bank_day is None

    def test_a_cross_transaction_entry_id_cannot_be_dated(
        self, app, auth_client, seed_user, seed_periods,
        seed_entry_template,
    ):
        """The parameter-confusion guard, carried over from the toggle class.

        An entry id that does not belong to the transaction in the URL is 404,
        so a companion cannot reach a non-visible transaction's entries by
        pairing them with a visible transaction's id.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger")
            other_txn = _create_visible_tracked_txn(
                seed_user, seed_periods, name="Lunch",
            )["transaction"]

            resp = auth_client.patch(
                f"/transactions/{other_txn.id}/entries/{entry.ref}",
                data={"settled_on": "2026-01-07"},
            )
            assert resp.status_code == 404

            db.session.expire_all()
            assert event(entry.ref).side.bank_day is None


# ---- Surface routing: host param + desktop OOB cell refresh -------------

class TestEntryMutationSurfaces:
    """The ``host`` query param and the desktop OOB grid-cell refresh.

    The owner's window asks with no ``host`` and is answered with itself, beside
    an out-of-band re-render of the parent transaction's grid cell: a purchase
    changes the envelope's "spent / budget" there, and without the fragment the
    cell stays stale until a full page reload (the 2026-06-11 grid-bug fix
    batch).  Every control of a companion's list (``grid/_transaction_entries.html``)
    sends ``?host=<prefix>``, so the answer draws again the ids the page has: the
    whole card for a change, the list for a press that opens a purchase.  Whose
    page asks is decided by who is signed in, never by ``host`` (step#7758).
    """

    def test_create_carries_oob_cell_with_updated_progress(
        self, app, auth_client, seed_entry_template,
    ):
        """A popover-surface create returns the OOB cell with new progress.

        The envelope budget is $500 (seed_entry_template) and the new
        entry is $50, so the re-rendered cell's progress display must
        read ``$50 / $500`` (entry total / estimated).

        **It read ``50 / 500`` until plan step ``bank_import:X-gj-2b-3``**
        (developer ruling 2026-09-01).  The cell formatted these two figures
        with a raw ``"{:,.0f}".format`` rather than the ``money`` macro gate
        B7 makes the one currency formatter; the raw spelling could not show a
        sign while every purchase was positive, and ruling
        **bank_import:R-II** made a refund a NEGATIVE purchase.  The macro is
        what the mobile card beside it has always used for the same two
        numbers.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            resp = auth_client.post(
                f"/transactions/{txn.id}/entries",
                data={
                    "amount": "50.00",
                    "description": "Kroger",
                    "purchased_on": "2026-01-05",
                },
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            # Primary swap body: the popover's bare entry-list id.
            assert f'id="entry-list-{txn.id}"' in html
            # OOB fragment: the grid cell wrapper rides along...
            assert _the_cell_out_of_band(txn) in html
            # ...carrying the refreshed spent/budget progress display.
            assert "$50 / $500" in html

    def test_update_carries_oob_cell(self, app, auth_client, seed_entry_template):
        """A popover-surface amount update returns the OOB cell.

        $50 entry updated to $75 against the $500 budget -> the cell
        progress must read ``$75 / $500`` -- through the ``money`` macro since
        plan step ``bank_import:X-gj-2b-3``, for the reason
        :meth:`test_create_carries_oob_cell_with_updated_progress` states.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger")

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"amount": "75.00", "direction": "charge"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert _the_cell_out_of_band(txn) in html
            assert "$75 / $500" in html

    def test_delete_carries_oob_cell(self, app, auth_client, seed_entry_template):
        """A popover-surface delete returns the OOB cell.

        Deleting the only $50 entry leaves zero spent; with no entries
        the cell drops the progress display and shows the estimated
        amount (``500``) again.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger")

            resp = auth_client.delete(
                f"/transactions/{txn.id}/entries/{entry.ref}",
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert _the_cell_out_of_band(txn) in html
            assert "50 / 500" not in html

    def test_recording_a_posting_day_carries_oob_cell(self, app, auth_client, seed_entry_template):
        """A popover-surface posting-day edit returns the OOB cell.

        Successor to the cleared-toggle case (plan step S1-c): the toggle
        route is deleted and ``settled_on`` on the edit form is the door that
        records the same fact.  It needs the OOB cell for the same reason the
        toggle did -- recording a posting day changes what the envelope holds
        back, so the on-grid "spent / budget" figure behind the popover goes
        stale without it.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger", purchased_on=date(2026, 1, 5))

            resp = auth_client.patch(
                f"/transactions/{txn.id}/entries/{entry.ref}",
                data={"settled_on": "2026-01-07"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert _the_cell_out_of_band(txn) in html

    def test_a_companions_purchase_is_answered_with_their_card(
        self, companion_client, seed_entry_template,
    ):
        """``?host=tp`` draws again the card the page has, under its prefixed ids.

        Its list keeps the prefix in its own id and in what each of its
        controls asks for, and it carries no desktop cell: their page has
        none to swap one into.
        """
        txn = seed_entry_template["transaction"]
        txn.template.companion_visible = True
        db.session.commit()
        resp = companion_client.post(
            f"/transactions/{txn.id}/entries?host=tp",
            data={
                "amount": "50.00",
                "description": "Kroger",
                "purchased_on": "2026-01-05",
            },
        )
        assert resp.status_code == 200
        assert resp.headers["HX-Retarget"] == THE_CARD_PRESSED
        html = resp.data.decode()
        assert f'id="card-tp-{txn.id}"' in html
        assert f'id="entry-list-tp-{txn.id}"' in html
        assert f'id="entry-list-{txn.id}"' not in html
        assert f"/transactions/{txn.id}/entries?host=tp" in html
        assert 'id="txn-cell-' not in html

    @pytest.mark.parametrize("host", ["tp", "NOT%20a%20token!"])
    def test_an_owner_is_answered_with_the_window_whatever_host_says(
        self, app, auth_client, seed_entry_template, host,
    ):
        """The window and the cell, for a card's prefix and for words that are no prefix.

        No page of the owner's sends either; what one says must not be echoed
        into a DOM id.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            resp = auth_client.post(
                f"/transactions/{txn.id}/entries?host={host}",
                data={
                    "amount": "50.00",
                    "description": "Kroger",
                    "purchased_on": "2026-01-05",
                },
            )
            assert resp.status_code == 200
            assert "HX-Retarget" not in resp.headers
            html = resp.data.decode()
            assert f'id="txn-full-edit-{txn.id}"' in html
            assert f'id="entry-list-{txn.id}"' in html
            assert "entry-list-tp-" not in html
            assert "NOT a token" not in html
            assert _the_cell_out_of_band(txn) in html

    def test_a_companions_list_keeps_its_ids(self, companion_client, seed_entry_template):
        """What a press on their purchase asks for is the list under the prefix it stands in."""
        txn = seed_entry_template["transaction"]
        txn.template.companion_visible = True
        db.session.commit()
        resp = companion_client.get(
            f"/transactions/{txn.id}/entries?host=tp",
        )
        assert resp.status_code == 200
        html = resp.data.decode()
        assert f'id="entry-list-tp-{txn.id}"' in html
        assert f'id="entry-list-{txn.id}"' not in html

    def test_a_press_on_a_purchase_draws_the_list_in_its_place(
        self, app, auth_client, seed_entry_template,
    ):
        """The window comes with its list, and what a press on one asks for replaces that list.

        The answer's ROOT element is another div with the same ``entry-list-<id>`` id, so an
        innerHTML swap would nest two of one id.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]
            entry = _add_entry(txn, "50.00", "Kroger")
            html = bills_popup(auth_client, txn)
            assert html.count(f'<div id="entry-list-{txn.id}">') == 1
            start = html.index(f'id="purchase-{entry.ref}"')
            tag = html[start:html.index(">", start)]
            assert f'hx-target="#entry-list-{txn.id}" hx-swap="outerHTML"' in tag
            asked = re.search(r'hx-get="([^"]*)"', tag).group(1)

            answer = auth_client.get(asked).data.decode()

            assert answer.strip().startswith(f'<div id="entry-list-{txn.id}">')

    @pytest.mark.usefixtures("auth_client", "seed_periods", "seed_companion")
    def test_companion_never_receives_oob_cell(self, app, seed_user, seed_periods):
        """A companion stripping ``host`` must not get the owner's cell.

        The OOB fragment is the OWNER's desktop-grid cell, whose
        aria-label/title markup includes ``txn.notes`` -- a field no
        companion-reachable surface renders.  ``host`` is
        client-controlled, so the gate must be ownership, not the
        param: a companion request without ``host`` gets the entry
        list only.
        """
        with app.app_context():
            data = _create_visible_tracked_txn(seed_user, seed_periods)
            txn = data["transaction"]
            txn.notes = "owner-private-note"
            db.session.commit()

            comp = sign_in_seed_companion(app)
            resp = comp.post(
                f"/transactions/{txn.id}/entries",
                data={
                    "amount": "45.00",
                    "description": "Aldi",
                    "purchased_on": "2026-01-05",
                },
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            # Entry list still returned (the mutation itself is allowed)...
            assert f'id="entry-list-{txn.id}"' in html
            # ...but no owner-only OOB cell, and no notes leak.
            assert 'id="txn-cell-' not in html
            assert "owner-private-note" not in html
