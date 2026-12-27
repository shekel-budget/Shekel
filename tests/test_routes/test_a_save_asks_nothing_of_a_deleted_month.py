"""A save of a repeating item asks nothing about a month its owner deleted, and leaves it deleted.

Step#5217's Decision "Saving a change to a bill no longer asks about months you deleted".  An
edit with an early "effective from" date once offered every deleted occurrence in its window, and
"use the template" brought back the one picked.  Until plan step ``balance:X-bi-6-4d-2`` it did
not ask the books either (ruling **R-BAL253**): a $50.00 every-paycheck transfer due on Savings'
opening day, marked Paid and then deleted, came back as a live plan INSIDE the books, its $50.00
counted a second time, and deleted bills had the same hole (ledger row **REC-535**).

A deletion is a record on the item now, which one act clears
(:mod:`app.services.deleted_month_return`), so a save has nothing to ask: neither of a month its
books hold, nor of one above them.  Every edit runs through its ROUTE and is graded by re-reading
what is stored after the request ended.
"""
from decimal import Decimal

import pytest

from app.extensions import db as _db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext, cash_balance_at
from tests._test_helpers import months_deleted, repriced_by_the_owner
from tests.test_routes.test_a_revert_below_the_books import _paid_then_held
from tests.test_routes.test_archived_rows_bound_the_books import (
    _fresh,
    _live_rows,
    _restate_directly,
    _transfers,
)
from tests.test_routes.test_definition_edit_strands_no_row import (
    _transaction_update_payload,
    _transfer_update_payload,
)
from tests.test_services.test_opening_restatement_planned_rows import (
    _account_with_projected_rows,
)


def test_a_transfer_its_books_hold(app, auth_client, seed_user, seed_periods):
    """The measured case: Paid, deleted, due on Savings' opening day.  Not counted again."""
    with app.app_context():
        savings, template_id, first_id, _first_due = _paid_then_held(
            auth_client, seed_user, seed_periods,
        )
        assert auth_client.delete(f"/transfers/instance/{first_id}").status_code == 200
        others = {row.id for row in _transfers(template_id)}
        # Nine live $50.00 transfers into Savings; Checking opened at
        # $1,000.00 pays them.
        assert len(others) == 9
        assert _on_the_last_saved_payday(
            seed_user, seed_periods, savings,
        ) == Decimal("450.00")
        assert _on_the_last_saved_payday(
            seed_user, seed_periods, seed_user["account"],
        ) == Decimal("550.00")

        _saved_at_once(auth_client, f"/transfers/{template_id}", _transfer_update_payload(
            _db.session.get(TransferTemplate, template_id),
            amount="60.00",
            effective_from=seed_periods[0].start_date.isoformat(),
            # The save has no category: its select posts the empty option.
            category_id="",
        ))

        assert {row.id for row in _transfers(template_id)} == others
        assert months_deleted(_db.session.get(TransferTemplate, template_id)) == [(1, None)]
        # The nine live transfers at the new $60.00 from the first
        # paycheck on, and nothing for the deleted one: 9 x $60.00.
        assert _on_the_last_saved_payday(
            seed_user, seed_periods, savings,
        ) == Decimal("540.00")
        assert _on_the_last_saved_payday(
            seed_user, seed_periods, seed_user["account"],
        ) == Decimal("460.00")


@pytest.mark.parametrize("is_priced_by_hand", [False, True])
def test_a_bill_its_books_hold(
    app, auth_client, seed_user, seed_periods, is_priced_by_hand,
):
    """A rent row deleted by hand, then the books moved onto its day.

    One the owner had typed $15.00 on first was offered as "Keep $15.00", though keeping it
    left it deleted (finding#1781).
    """
    with app.app_context():
        account, rows = _account_with_projected_rows(seed_user, seed_periods)
        first = min(rows, key=lambda row: row.due_date)
        if is_priced_by_hand:
            repriced_by_the_owner(first, "15.00")
        _db.session.commit()
        first_id, first_due, template_id = first.id, first.due_date, first.template_id
        others = {row.id for row in rows} - {first_id}
        assert auth_client.delete(f"/transactions/{first_id}").status_code == 200
        _restate_directly(account, first_due)

        _saved_at_once(auth_client, f"/templates/{template_id}", _transaction_update_payload(
            _db.session.get(TransactionTemplate, template_id),
            amount="12.00",
            effective_from=seed_periods[0].start_date.isoformat(),
        ))

        assert {row.id for row in _live_rows(template_id)} == others
        assert months_deleted(_db.session.get(TransactionTemplate, template_id)) == [(1, None)]
        # Every live rent row at the new $12.00, and nothing for the
        # deleted one; the account opened at $0.00.
        assert _on_the_last_saved_payday(
            seed_user, seed_periods, account,
        ) == -Decimal("12.00") * len(others)


def test_bills_above_the_books(app, auth_client, seed_user, seed_periods):
    """The first three deleted, two of them held by the books: the third stays deleted too."""
    with app.app_context():
        account, rows = _account_with_projected_rows(seed_user, seed_periods)
        _db.session.commit()
        first, second, third = sorted(rows, key=lambda row: row.due_date)[:3]
        ids, second_due = (first.id, second.id, third.id), second.due_date
        template_id = first.template_id
        others = {row.id for row in rows} - set(ids)
        for row_id in ids:
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
        _restate_directly(account, second_due)

        _saved_at_once(auth_client, f"/templates/{template_id}", _transaction_update_payload(
            _db.session.get(TransactionTemplate, template_id),
            amount="12.00",
            effective_from=seed_periods[0].start_date.isoformat(),
        ))

        assert {row.id for row in _live_rows(template_id)} == others
        assert months_deleted(_db.session.get(TransactionTemplate, template_id)) == [
            (1, None), (2, None), (3, None),
        ]
        assert _on_the_last_saved_payday(
            seed_user, seed_periods, account,
        ) == -Decimal("12.00") * len(others)


def _saved_at_once(client, url, edit):
    """Post *edit*, which saves and goes back to the Recurring page: nothing is asked."""
    response = client.post(url, data=edit)
    assert response.status_code == 302, "the save stopped to ask"
    _db.session.expire_all()


def _on_the_last_saved_payday(seed_user, seed_periods, account):
    """*account*'s balance on the schedule's last saved payday, on a pass dated its first.

    ruling#4246.  ``seed_periods`` is ten FIXED paychecks from
    2026-01-02, so a read dated by the real clock -- the shared ``_forecast``
    reads thirty days past today -- lies past the last saved paycheck, where
    the cash tier works out each recurring item on every projected payday
    (ruling#3930): a count that grows by one every 14 days.  Neither date
    here moves with the clock.  On a pass dated the first payday a row due
    that day lands on the next (ruling R-G) and every later one on its own
    day, so the read, ending on the last saved payday, holds every saved row;
    it holds no estimate, which starts after the last saved paycheck.

    Args:
        seed_user: The owner's seed dict.
        seed_periods: The owner's ten saved paychecks, payday ascending.
        account: The account to read.

    Returns:
        The account's cash balance, as a ``Decimal``.
    """
    _db.session.expire_all()
    return cash_balance_at(
        _fresh(account),
        BalanceContext.build(seed_user["user"].id, as_of=seed_periods[0].start_date),
        seed_periods[-1].start_date,
    )
