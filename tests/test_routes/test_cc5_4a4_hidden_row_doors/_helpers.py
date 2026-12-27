"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_cc5_4a4_hidden_row_doors.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

from app.extensions import db
from app.models.transaction import Transaction
from app.services import pay_period_gates
from app.services.pay_calendar import calendar_for
from app.services.pay_period_locks import PeriodLockReason, classify_schedule_locks
from app.services.transaction_service import settle_transaction
from app.utils.dates import display_today
from tests._events import Plan, events_of
from tests._test_helpers import an_entered_day, generate_row_of, make_expense_template
from tests.test_routes._statement_forms import ReconcileFormReader


def _occurrence(seed_user, period, *, name, amount, is_envelope):
    """A recurring definition's row in *period*, committed."""
    template = make_expense_template(
        db.session, seed_user, amount=amount, name=name,
        category_key="Groceries", is_envelope=is_envelope,
    )
    row = generate_row_of(template, period)
    db.session.commit()
    assert row.recurs is True
    return template, row


def _settle(row, day):
    """Mark *row* Paid on *day* through the settle verb (its payment record)."""
    settle_transaction(row, settle_day=an_entered_day(day))
    db.session.commit()


def _archived(auth_client, template):
    """Archive *template* by its button, which hides its unpaid rows."""
    assert auth_client.post(f"/templates/{template.id}/archive").status_code == 302
    db.session.expire_all()


def _popover_form(auth_client, row_id):
    """The fields the full-edit popover's PATCH form submits for *row_id*."""
    html = auth_client.get(f"/transactions/{row_id}/full-edit").data.decode()
    start = html.index("<form hx-patch")
    reader = ReconcileFormReader()
    reader.feed(html[start:html.index("</form>", start)])
    return dict(reader.fields)


def _is_gone_and_locks_nothing(row_id, period, user_id):
    """Assert a deleted month's state: *row_id* gone, its period free, Reset open."""
    db.session.expire_all()
    assert db.session.get(Transaction, row_id) is None
    _locks_nothing(row_id, period, user_id)


def _holds_nothing_and_locks_nothing(row_id, period, user_id):
    """Assert R-CC75's state: *row_id* hidden, empty, its period free, Reset open."""
    db.session.expire_all()
    assert db.session.get(Transaction, row_id).is_deleted is True
    _locks_nothing(row_id, period, user_id)


def _locks_nothing(row_id, period, user_id):
    """Assert no money is under *row_id*, its period is free and Reset is open."""
    assert not events_of(Plan(row_id))
    locks = classify_schedule_locks(
        calendar_for(user_id), as_of=period.start_date,
    )
    assert locks.get(period.id) is not PeriodLockReason.HOLDS_MOVEMENT
    assert pay_period_gates.can_reset_pay_periods(user_id) is True


def _is_the_deleted_cell(response, sentence, word="Deleted"):
    """Assert *response* is R-CC102's red cell, showing *word* and saying *sentence*.

    *word* is "Deleted", or "Archived" for a row whose recurring item is
    archived (ruling R-CC108).
    """
    body = response.get_data(as_text=True)
    assert response.status_code == 404
    assert response.headers.get("Shekel-Designed-Fragment") == "1"
    assert f'<span aria-hidden="true">{word}</span>' in body
    assert f'title="{sentence}"' in body
    assert f'<span class="visually-hidden">{sentence}</span>' in body
    # Nothing left to press: no opener, no checkmark.
    for control in ("txn-open", "data-txn-id", "paybtn", "hx-post"):
        assert control not in body


def _is_the_banner_card(response, row_id, sentence):
    """Assert *response* is the phone's banner-only card for *row_id* saying *sentence*."""
    body = response.get_data(as_text=True)
    assert response.status_code == 404
    assert response.headers.get("Shekel-Designed-Fragment") == "1"
    assert f'id="card-tp-{row_id}"' in body
    assert f"<span>{sentence}</span>" in body
    assert "mobile-txn-card" not in body


def _is_the_banner_list(response, root_id, sentence):
    """Assert *response* is R-CC103's purchase list: the banner alone, under *root_id*."""
    body = response.get_data(as_text=True)
    assert response.status_code == 404
    assert response.headers.get("Shekel-Designed-Fragment") == "1"
    assert f'id="{root_id}"' in body
    assert f"<span>{sentence}</span>" in body
    # No list and no Add form: nothing under a row that takes no purchase.
    for control in ("/entries", "Remaining", "<form"):
        assert control not in body


def _card_mark_paid(auth_client, row_id):
    """The phone card's Mark Paid on *row_id* (This Period's ``tp`` tab)."""
    return auth_client.post(
        f"/transactions/{row_id}/mark-done",
        data={"render": "mobile_card", "card_prefix": "tp", "can_edit": "1"},
    )


def _a_purchase_form():
    """What the add-purchase form posts: a made-up $12.34 charge today."""
    return {"amount": "12.34", "direction": "charge",
            "description": "Made-up store",
            "purchased_on": display_today().isoformat()}


#: The five places a gone row is answered (review 6, M2): Mark Paid on the
#: desktop cell and on the phone card, the popover's Save, and add purchase on
#: the popover's list and on the phone's (``?host=tp``).
_SURFACES = ("cell", "card", "save", "list", "list_tp")


def _press(client, surface, row_id):
    """Press *surface*'s door on *row_id* the way its control posts."""
    if surface == "cell":
        return client.post(f"/transactions/{row_id}/mark-done")
    if surface == "card":
        return _card_mark_paid(client, row_id)
    if surface == "save":
        return client.patch(
            f"/transactions/{row_id}", data={"estimated_amount": "1.00"},
        )
    host = "tp" if surface == "list_tp" else ""
    return client.post(
        f"/transactions/{row_id}/entries?host={host}", data=_a_purchase_form(),
    )


def _is_the_gone_answer(response, surface, row_id, sentence, word="Deleted"):
    """Assert *surface*'s gone-row answer saying *sentence*; the desktop cells show *word*."""
    if surface in ("cell", "save"):
        _is_the_deleted_cell(response, sentence, word)
    elif surface == "card":
        _is_the_banner_card(response, row_id, sentence)
    else:
        root = (
            f"entry-list-tp-{row_id}" if surface == "list_tp"
            else f"entry-list-{row_id}"
        )
        _is_the_banner_list(response, root, sentence)
