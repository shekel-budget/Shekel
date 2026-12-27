"""A row its books already drop may not become unpaid again (ruling R-PC97).

Plan step ``pay_calendar:C18-a``, the round-4 review's H2.  Setting a paid,
received, credited or cancelled row back to Projected never asked the books
(an old Credit row's Undo CC was a third door, until step#1034 left no row in
Credit):
the database's boundary watches a row only while it carries a settle day, and
a revert clears it.  Measured before the fix through the real routes: a rent
row cancelled, the books restated onto its day (allowed -- a cancelled row is
not planned), then PATCHed back to Projected -- accepted, the row live and
unpaid ON the books, $10.00 off the forecast.  Josh ruled 2026-09-23, "Build
the stopgap": each row type's one status door refuses a revert whose
occurrence the books drop, until step#5221 stores no unpaid copy to revert.

Every door runs through its ROUTE, and every refusal is graded by re-reading
the rows after the request ended, so a write the route staged and a rollback
did not undo cannot pass for a refusal.
"""
import html as html_lib
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db as _db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import planned_rows_books, transfer_service
from app.services.balance_at import BalanceContext
from app.services.deleted_month_return import bring_back, months_to_bring_back
from app.services.recurrence import RecurrenceResolutionError
from tests._events import events_of, payment_of, side_on
from tests._test_helpers import months_deleted
from tests.test_routes._undo_button import said, undo_button
from tests.test_routes.test_archived_rows_bound_the_books import (
    _forecast,
    _monthly_save_into,
    _restate_directly,
    _transfers,
)
from tests.test_services.test_opening_restatement_planned_rows import (
    _ONE_DAY,
    _account_opened_early,
    _account_with_projected_rows,
)


class TestATransactionsRevert:
    """The status seam refuses it, at every transaction door that reverts."""

    def test_a_cancelled_row_on_its_books_stays_cancelled(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The review's measured path (probe P7), refused: $0.00 moves."""
        with app.app_context():
            account, first_id, first_due = _first_rent_row(seed_user, seed_periods)
            assert auth_client.post(
                f"/transactions/{first_id}/cancel",
            ).status_code == 200
            _restate_directly(account, first_due)
            forecast = _forecast(seed_user, account)

            resp = auth_client.patch(
                f"/transactions/{first_id}", data={"status_id": str(_projected())},
            )

            assert resp.status_code == 400
            assert _rendered(
                f'"Recurring rent" is due {first_due.isoformat()}, on or before '
                "Planned-rows account's books, which open "
                f"{first_due.isoformat()}, so it cannot be planned as unpaid."
            ) in resp.data
            _db.session.expire_all()
            row = _db.session.get(Transaction, first_id)
            assert row.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
            assert not row.is_deleted
            assert _forecast(seed_user, account) == forecast

    def test_a_paid_row_on_its_books_stays_paid(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Paid, settled after the books, due on them: the revert is refused too.

        The ruling's stated cost -- reverting is the only way to correct a
        paid row, so this row cannot be corrected while its books sit on or
        after its due day.
        """
        with app.app_context():
            account, first_id, first_due = _first_rent_row(seed_user, seed_periods)
            assert auth_client.post(
                f"/transactions/{first_id}/mark-done",
            ).status_code == 200
            _restate_directly(account, first_due)
            _db.session.expire_all()
            paid = _db.session.get(Transaction, first_id)
            settled_on, payment = paid.settled_on, payment_of(paid)
            assert settled_on == payment.happened_on > first_due, (
                "precondition: a movement after the books"
            )
            forecast = _forecast(seed_user, account)

            resp = auth_client.patch(
                f"/transactions/{first_id}", data={"status_id": str(_projected())},
            )

            assert resp.status_code == 400
            assert b"so it cannot be planned as unpaid." in resp.data
            _db.session.expire_all()
            row = _db.session.get(Transaction, first_id)
            assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert (row.settled_on, payment_of(row)) == (settled_on, payment)
            assert _forecast(seed_user, account) == forecast

    def test_the_day_before_its_books_the_revert_goes_through(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The other side of the boundary: books opening the day before hold nothing."""
        with app.app_context():
            account, first_id, first_due = _first_rent_row(seed_user, seed_periods)
            assert auth_client.post(
                f"/transactions/{first_id}/cancel",
            ).status_code == 200
            _restate_directly(account, first_due - _ONE_DAY)

            resp = auth_client.patch(
                f"/transactions/{first_id}", data={"status_id": str(_projected())},
            )

            assert resp.status_code == 200
            _db.session.expire_all()
            assert _db.session.get(Transaction, first_id).status_id == _projected()

    def test_a_schedule_that_cannot_be_walked_refuses(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """No walk, no telling whether the books hold the row: refused, not a 500."""
        with app.app_context():
            _account, first_id, _first_due = _first_rent_row(seed_user, seed_periods)
            assert auth_client.post(
                f"/transactions/{first_id}/cancel",
            ).status_code == 200

            def refusing(*_args, **_kwargs):
                raise RecurrenceResolutionError("a rule no door writes")

            monkeypatch.setattr(planned_rows_books, "resolved_with_books", refusing)

            resp = auth_client.patch(
                f"/transactions/{first_id}", data={"status_id": str(_projected())},
            )

            assert resp.status_code == 400
            assert b"cannot be read: repair its schedule first." in resp.data
            _db.session.expire_all()
            assert _db.session.get(Transaction, first_id).status_id == (
                ref_cache.status_id(StatusEnum.CANCELLED)
            )


class TestATransfersRevert:
    """The transfer's own status door refuses it before either side is written."""

    def test_a_paid_transfer_on_its_books_stays_paid_with_both_sides_dated(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Atomic: the transfer keeps its status and both sides their settle day.

        The transfer's status is the one status and each side's day is its
        payment RECORD's since plan step ``balance:X-bi-6-4d-2``; it read both
        shadows' status and day until then (ruling R-BAL167 class 1, plan step
        balance:X-bi-6-4d-2).
        """
        with app.app_context():
            savings = _account_opened_early(seed_user, name="Revert savings")
            template_id = _monthly_save_into(seed_user, seed_periods, savings).id
            first = min(_transfers(template_id), key=lambda row: row.due_date)
            first_id, first_due = first.id, first.due_date
            assert auth_client.post(
                f"/transfers/instance/{first_id}/mark-done",
            ).status_code == 200
            _restate_directly(savings, first_due)
            _db.session.expire_all()
            before = _transfer_and_sides(first_id)
            assert all(day is not None for _status, day in before[:2]), (
                "precondition: both sides dated by the Mark Paid"
            )
            forecast = _forecast(seed_user, savings)

            resp = auth_client.patch(
                f"/transfers/instance/{first_id}",
                data={"status_id": str(_projected())},
            )

            assert resp.status_code == 400
            assert _rendered(
                f'"Monthly save" is due {first_due.isoformat()}, on or before '
                "Revert savings's books"
            ) in resp.data
            _db.session.expire_all()
            assert _transfer_and_sides(first_id) == before
            done = ref_cache.status_id(StatusEnum.DONE)
            assert {status for status, _day in before} == {done}
            assert _forecast(seed_user, savings) == forecast

    def test_a_revert_that_moves_its_date_is_judged_on_the_new_one(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Due after its books open, set back to unpaid and dated the day they open.

        Refused for the day it would be planned on (step#6885).  Judged on the day being
        replaced, it was let through and stood unpaid inside the opening balance.  Asked of
        the service: no page sends both.
        """
        with app.app_context():
            savings = _account_opened_early(seed_user, name="Revert savings")
            template_id = _monthly_save_into(seed_user, seed_periods, savings).id
            first, second = sorted(
                _transfers(template_id), key=lambda row: row.due_date,
            )[:2]
            opens_on, second_id = first.due_date, second.id
            for row_id in (first.id, second_id):
                assert auth_client.post(
                    f"/transfers/instance/{row_id}/mark-done",
                ).status_code == 200
            _restate_directly(savings, opens_on)
            _db.session.expire_all()
            before = _transfer_and_sides(second_id)

            held = "on or before Revert savings's books"
            with pytest.raises(ValidationError, match=held):
                transfer_service.update_transfer(
                    second_id, seed_user["user"].id,
                    status_id=_projected(), due_date=opens_on,
                )
            _db.session.rollback()

            assert _transfer_and_sides(second_id) == before


class TestThePaidPageSaysSo:
    """The page draws the reason where its Undo button would stand (step#6229)."""

    def test_a_paid_bill_on_its_books(self, app, auth_client, seed_user, seed_periods):
        """No button, the refusal, and nothing sending the owner to an undo it refuses."""
        with app.app_context():
            account, first_id, first_due = _first_rent_row(seed_user, seed_periods)
            assert auth_client.post(
                f"/transactions/{first_id}/mark-done",
            ).status_code == 200
            page = f"/transactions/{first_id}/full-edit"
            assert undo_button(auth_client.get(page).get_data(as_text=True)) is not None, (
                "CONTROL: before its books reach it"
            )
            _restate_directly(account, first_due)
            _db.session.expire_all()

            _refused_in_place(
                auth_client, page, f"/transactions/{first_id}",
                _db.session.get(Transaction, first_id),
            )

            row = _db.session.get(Transaction, first_id)
            assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert payment_of(row) is not None

    def test_a_paid_transfer_on_its_books(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The transfer's page the same, both its sides standing after the press."""
        with app.app_context():
            savings = _account_opened_early(seed_user, name="Revert savings")
            template_id = _monthly_save_into(seed_user, seed_periods, savings).id
            first = min(_transfers(template_id), key=lambda row: row.due_date)
            first_id, first_due = first.id, first.due_date
            assert auth_client.post(
                f"/transfers/instance/{first_id}/mark-done",
            ).status_code == 200
            page = f"/transfers/{first_id}/full-edit"
            assert undo_button(auth_client.get(page).get_data(as_text=True)) is not None, (
                "CONTROL: before its books reach it"
            )
            _restate_directly(savings, first_due)
            _db.session.expire_all()
            before = _transfer_and_sides(first_id)

            _refused_in_place(
                auth_client, page, f"/transfers/instance/{first_id}",
                _db.session.get(Transfer, first_id),
            )

            assert _transfer_and_sides(first_id) == before


def _refused_in_place(client, page, door, item):
    """*item*'s page says why it may not be undone, and a press made by hand meets the same."""
    html = client.get(page).get_data(as_text=True)
    assert undo_button(html) is None
    assert "so it cannot be planned as unpaid." in said(html)
    assert "undo the payment first" not in said(html)

    response = client.patch(
        door, data={"act": "undo", "version_id": str(item.version_id), "shown_lines": ""},
    )

    assert response.status_code == 400
    assert b"so it cannot be planned as unpaid." in response.data
    _db.session.expire_all()


class TestTheCancelledCardSaysSo:
    """The reason stands where Undo cancel would (step#6583), a bill's card and a transfer's."""

    def test_a_cancelled_bill_on_its_books(self, app, auth_client, seed_user, seed_periods):
        """No button, no word of one, and a locked change is told why and not to undo."""
        with app.app_context():
            account, first_id, first_due = _first_rent_row(seed_user, seed_periods)
            door = f"/transactions/{first_id}"
            assert auth_client.post(f"{door}/cancel").status_code == 200
            _offers_its_undo_until(auth_client, f"{door}/full-edit", account, first_due)

            _locked_change_says_why(auth_client, door, {
                "estimated_amount": "11.00", "estimated_amount_as_rendered": "10.00",
            })

    def test_a_cancelled_transfer_on_its_books(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The transfer's card the same."""
        with app.app_context():
            savings = _account_opened_early(seed_user, name="Revert savings")
            template_id = _monthly_save_into(seed_user, seed_periods, savings).id
            first = min(_transfers(template_id), key=lambda row: row.due_date)
            first_id, first_due = first.id, first.due_date
            door = f"/transfers/instance/{first_id}"
            assert auth_client.post(f"{door}/cancel").status_code == 200
            _offers_its_undo_until(
                auth_client, f"/transfers/{first_id}/full-edit", savings, first_due,
            )

            _locked_change_says_why(auth_client, door, {
                "amount": "51.00", "amount_as_rendered": "50.00",
            })


def _offers_its_undo_until(client, page, account, books_open):
    """The cancelled card at *page* offers its undo until *account* opens on *books_open*."""
    assert "Undo cancel plans it again. " in said(
        client.get(page).get_data(as_text=True),
    ), "CONTROL: before its books reach it"
    _restate_directly(account, books_open)
    _db.session.expire_all()

    html = client.get(page).get_data(as_text=True)

    assert "so it cannot be planned as unpaid." in said(html)
    assert "is cancelled, so it counts for nothing." in said(html)
    assert "Undo cancel" not in html


def _locked_change_says_why(client, door, change):
    """*change*, posted by hand, is refused with the reason, and never told to undo first."""
    response = client.patch(door, data=change)

    assert response.status_code == 400
    refused = html_lib.unescape(response.get_data(as_text=True))
    assert "is cancelled, so its planned amount is locked." in refused
    assert "so it cannot be planned as unpaid." in refused
    assert "undo the cancel first" not in refused
    _db.session.expire_all()


class TestADeletedTransferIsNotAPlan:
    """A Paid transfer is deleted even on its books, and is brought back as a plan (R-BAL248).

    Developer 2026-10-09, narrowing R-PC97: the books' revert refusal does not reach a delete
    that takes a Paid transfer's payments off.  Measured before the ruling: the delete was
    refused with the sentence
    :meth:`TestATransfersRevert.test_a_paid_transfer_on_its_books_stays_paid_with_both_sides_dated`
    pins.  Since step#5217 the transfer's row goes with its payments and the item remembers the
    month, so none is left to come back but by the act that brings it back.
    """

    def test_a_paid_transfer_on_its_books_is_deleted(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The delete answers 200: its row and both $50.00 records off, its month remembered."""
        with app.app_context():
            _savings, template_id, first_id, _first_due = _paid_then_held(
                auth_client, seed_user, seed_periods,
            )
            checking = _forecast(seed_user, seed_user["account"])

            resp = auth_client.delete(f"/transfers/instance/{first_id}")

            assert resp.status_code == 200
            _db.session.expire_all()
            assert _db.session.get(Transfer, first_id) is None
            assert _db.session.query(TransactionEntry).count() == 0
            assert months_deleted(_db.session.get(TransferTemplate, template_id)) == [
                (1, None),
            ]
            assert _forecast(seed_user, seed_user["account"]) == (
                checking + Decimal("50.00")
            )

    def test_the_unarchive_leaves_it_deleted(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Archived and unarchived, it stays deleted, and no page has news of it."""
        with app.app_context():
            _savings, template_id, first_id, first_due = _paid_then_held(
                auth_client, seed_user, seed_periods,
            )
            others = {row.id for row in _transfers(template_id)} - {first_id}
            assert auth_client.delete(
                f"/transfers/instance/{first_id}",
            ).status_code == 200
            assert auth_client.post(
                f"/transfers/{template_id}/archive",
            ).status_code == 302

            resp = auth_client.post(
                f"/transfers/{template_id}/unarchive", follow_redirects=True,
            )

            assert resp.status_code == 200
            assert b"stays deleted" not in resp.data
            _db.session.expire_all()
            assert {row.id for row in _transfers(template_id)} == others
            template = _db.session.get(TransferTemplate, template_id)
            assert months_deleted(template) == [(1, None)]
            ctx = BalanceContext.build(seed_user["user"].id)
            assert not months_to_bring_back(template, ctx), (
                f"{first_due}'s would be counted a second time inside the books"
            )

    def test_above_its_books_it_comes_back_as_a_plan(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """No books hold it: brought back, it is live and empty."""
        with app.app_context():
            savings = _account_opened_early(seed_user, name="Revert savings")
            template_id = _monthly_save_into(seed_user, seed_periods, savings).id
            first = min(_transfers(template_id), key=lambda row: row.due_date)
            first_id, first_due = first.id, first.due_date
            assert auth_client.post(
                f"/transfers/instance/{first_id}/mark-done",
            ).status_code == 200
            assert auth_client.delete(
                f"/transfers/instance/{first_id}",
            ).status_code == 200
            template = _db.session.get(TransferTemplate, template_id)
            ctx = BalanceContext.build(seed_user["user"].id)
            (deleted,) = months_to_bring_back(template, ctx)

            bring_back(template, deleted.id, ctx)
            _db.session.commit()

            _db.session.expire_all()
            (back,) = (row for row in _transfers(template_id) if row.due_date == first_due)
            assert _transfer_and_sides(back.id) == [
                (_projected(), None), (_projected(), None), (_projected(), None),
            ]

    def test_a_removal_that_records_nothing_takes_it_off_the_books_too(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The hard arm removes the row: no set-back is asked of a row still live."""
        with app.app_context():
            _savings, _template_id, first_id, _first_due = _paid_then_held(
                auth_client, seed_user, seed_periods,
            )

            transfer_service.delete_transfer(
                first_id, seed_user["user"].id, soft=False,
            )
            _db.session.commit()

            assert _db.session.get(Transfer, first_id) is None


# ── helpers ──────────────────────────────────────────────────────────────


def _rendered(text):
    """*text* as the page renders it: autoescaped quotes and apostrophes."""
    return text.replace('"', "&#34;").replace("'", "&#39;").encode()


def _projected():
    """The Projected status id."""
    return ref_cache.status_id(StatusEnum.PROJECTED)


def _first_rent_row(seed_user, seed_periods):
    """An every-paycheck $10.00 rent on an early-opened account, and its first row.

    Returns:
        ``(account, first_id, first_due)``.
    """
    account, rows = _account_with_projected_rows(seed_user, seed_periods)
    _db.session.commit()
    first = min(rows, key=lambda row: row.due_date)
    return account, first.id, first.due_date


def _paid_then_held(auth_client, seed_user, seed_periods):
    """A $50.00 monthly save's first transfer, Paid, then due ON its books.

    Marked Paid through its route (both sides dated today), then the
    Savings books restated onto its due day: settled after its books, due on
    them -- the state R-PC97 refuses a revert of.

    Returns:
        ``(savings, template_id, first_id, first_due)``.
    """
    savings = _account_opened_early(seed_user, name="Revert savings")
    template_id = _monthly_save_into(seed_user, seed_periods, savings).id
    first = min(_transfers(template_id), key=lambda row: row.due_date)
    first_id, first_due = first.id, first.due_date
    assert auth_client.post(
        f"/transfers/instance/{first_id}/mark-done",
    ).status_code == 200
    _restate_directly(savings, first_due)
    _db.session.expire_all()
    assert _transfer_and_sides(first_id)[0][1] is not None, (
        "precondition: the Mark Paid dated the from-side"
    )
    return savings, template_id, first_id, first_due


def _transfer_and_sides(transfer_id):
    """``(status_id, bank day)`` of a transfer's two sides, then the parent's status.

    Each side's status is its TRANSFER's -- the one status -- and its day is
    the one its own account's money moved on; the two shadows' own status and
    day until plan step ``balance:X-bi-6-4d-2`` (ruling R-BAL167 class 4, plan
    step balance:X-bi-6-4d-2).  ``None`` where no money moved.
    """
    transfer = _db.session.get(Transfer, transfer_id)
    moved = events_of(transfer)
    return [
        (transfer.status_id, side_on(moved[0], account_id).bank_day if moved else None)
        for account_id in (transfer.from_account_id, transfer.to_account_id)
    ] + [(transfer.status_id, None)]
