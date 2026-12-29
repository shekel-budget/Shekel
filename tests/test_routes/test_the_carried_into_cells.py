"""A door that changes a carried envelope's record redraws the rows its budget reached.

Plan step balance:X-ax, task#4033.  Carry Forward Unpaid links a settled envelope to
the next paycheck's row, whose figure is worked out from what the envelope recorded
(ruling#3973).  The purchase list and the edit card answer with a fragment, not a page, so the
other paycheck's cell has to ride in that answer or the grid shows its old total beside a
balance that has already moved.

Every figure is worked by hand from two `$100.00` budgets, one per paycheck.
"""

import re
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import event

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import carry_forward_service, transaction_service
from app.services.balance_at import BalanceContext
from tests._another_paycheck import recorded_money_counts_one_paycheck_on
from tests._events import bought
from tests._test_helpers import generate_row_of, make_expense_template
from tests._two_factor_sign_in import sign_in_seed_companion

_PURCHASED_ON = date(2026, 1, 5)

_OOB_CELL = re.compile(r'<div id="txn-cell-(\d+-\d+)" hx-swap-oob="true"')


@pytest.fixture(name="reads")
def _reads(monkeypatch):
    """The reads of the owner's money opened since the last save was committed.

    Where an item is comes from the owner's one list of unpaid items, which each read lists for
    itself, so what one press draws again is drawn on one (step#6533).
    """
    opened, build = [], BalanceContext.build

    def counted(*args, **kwargs):
        opened.append(args)
        return build(*args, **kwargs)

    def starts_again(_session):
        opened.clear()

    monkeypatch.setattr(BalanceContext, "build", counted)
    event.listen(db.session, "after_commit", starts_again)
    yield opened
    event.remove(db.session, "after_commit", starts_again)


def _spend(row, *amounts):
    """Record a purchase of each of *amounts* on *row* and return them."""
    entries = [
        bought(
            row, Decimal(amount), _PURCHASED_ON, description=f"Purchase of {amount}",
        )
        for amount in amounts
    ]
    db.session.commit()
    return entries


def _carry(seed_user, source_period, target_period):
    """Carry *source_period*'s unpaid rows into *target_period* and commit."""
    carry_forward_service.carry_forward_unpaid(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()


def _carried(seed_user, seed_periods, *purchases):
    """Return ``(source, target, entries)``: a `$100.00` envelope carried one paycheck on.

    The definition is companion-visible, which only the companion case reads.
    """
    template = make_expense_template(
        db.session, seed_user, amount="100.00", name="Spending Money",
        category_key="Groceries", is_envelope=True, companion_visible=True,
    )
    source = generate_row_of(template, seed_periods[0])
    target = generate_row_of(template, seed_periods[1])
    entries = _spend(source, *purchases)
    _carry(seed_user, seed_periods[0], seed_periods[1])
    assert source.rolled_into is target, "fixture: the carry is linked"
    return source, target, entries


def _post_purchase(client, row, amount, *, host="", shown_in=None):
    """Add a purchase of *amount* to *row* through the purchase list's form.

    It says the paycheck whose cell or card the list is in, as each press on the page does:
    *shown_in*, else the row's own.
    """
    return client.post(
        f"/transactions/{row.id}/entries" + (f"?host={host}" if host else ""),
        data={
            "shown_in": str(row.pay_period_id if shown_in is None else shown_in),
            "amount": amount, "direction": "charge",
            "description": "Late purchase",
            "purchased_on": _PURCHASED_ON.isoformat(),
        },
    )


def _oob_cells(response):
    """Return ``{row id: its markup}`` for each cell *response* swaps out of band.

    Raises on a cell sent twice, since the second would overwrite the first, and on one
    named by another paycheck than its row's, which no cell of the page is.
    """
    assert response.status_code == 200, response.data.decode()
    pieces = _OOB_CELL.split(response.data.decode())
    named = [tuple(int(part) for part in name.split("-")) for name in pieces[1::2]]
    ids = [row_id for row_id, _paycheck in named]
    assert len(ids) == len(set(ids)), f"a cell was sent twice: {ids}"
    for row_id, paycheck in named:
        assert paycheck == db.session.get(Transaction, row_id).pay_period_id
    return dict(zip(ids, pieces[2::2]))


class TestThePurchaseListRedrawsTheNextPaycheck:
    """Add, edit and delete on a settled envelope whose budget was carried on."""

    def test_a_purchase_added(self, app, auth_client, seed_user, seed_periods):
        """`$65.00` spent, then `$10.00`: the target is ``100 + (100 - 75) = $125.00``."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")

            cells = _oob_cells(_post_purchase(auth_client, source, "10.00"))

            assert set(cells) == {source.id, target.id}
            assert "$75.00" in cells[source.id]
            assert "Spending Money: $125.00 -- Projected" in cells[target.id]

    def test_a_purchase_deleted(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """`$40.00` and `$25.00` spent, the `$25.00` deleted: ``100 + (100 - 40) = $160.00``."""
        with app.app_context():
            source, target, (_, errant) = _carried(
                seed_user, seed_periods, "40.00", "25.00",
            )

            cells = _oob_cells(auth_client.delete(
                f"/transactions/{source.id}/entries/{errant.ref}",
            ))

            assert set(cells) == {source.id, target.id}
            assert "Spending Money: $160.00 -- Projected" in cells[target.id]

    def test_a_purchase_edited(self, app, auth_client, seed_user, seed_periods):
        """`$65.00` corrected to `$75.00`: the target is ``100 + (100 - 75) = $125.00``.

        The edit form posts the amount and its direction together
        (**ruling#4901** lets it on a paid envelope).
        """
        with app.app_context():
            source, target, (purchase,) = _carried(
                seed_user, seed_periods, "65.00",
            )

            cells = _oob_cells(auth_client.patch(
                f"/transactions/{source.id}/entries/{purchase.ref}",
                data={"amount": "75.00", "direction": "charge"},
            ))

            assert set(cells) == {source.id, target.id}
            assert "$75.00" in cells[source.id]
            assert "Spending Money: $125.00 -- Projected" in cells[target.id]

    def test_every_paycheck_of_a_chain(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Carried twice: `$10.00` on the first moves the second and the third.

        * first: `$65.00` of `$100.00` spent, so the second is worth `$135.00`;
        * second: `$50.00` spent, so the third is worth ``100 + 85 = $185.00``.

        `$10.00` more on the first: the second was worth `$125.00`, which its
        Paid cell shows beside the `$50.00` it recorded, and the third is worth
        ``100 + (125 - 50) = $175.00``.
        """
        with app.app_context():
            first, second, _ = _carried(seed_user, seed_periods, "65.00")
            third = generate_row_of(first.template, seed_periods[2])
            _spend(second, "50.00")
            _carry(seed_user, seed_periods[1], seed_periods[2])

            cells = _oob_cells(_post_purchase(auth_client, first, "10.00"))

            assert list(cells) == [first.id, second.id, third.id]
            assert "$50.00 (est: $125.00)" in cells[second.id]
            assert "Spending Money: $175.00 -- Projected" in cells[third.id]


    def test_one_read_draws_them_all(self, app, auth_client, seed_user, seed_periods, reads):
        """The list, the envelope's own cell and the next paycheck's, after one purchase."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")

            cells = _oob_cells(_post_purchase(auth_client, source, "10.00"))

            assert set(cells) == {source.id, target.id}
            assert len(reads) == 1

    def test_the_next_ones_cell_is_where_it_is_unpaid(
        self, app, monkeypatch, auth_client, seed_user, seed_periods,
    ):
        """The target has `$30.00` bought that counts a paycheck later, the one the press names.

        `$65.00` then `$10.00` spent on the source, so `$25.00` is added to the target's own
        `$100.00` where it waits, in the second paycheck: that cell is drawn, with nothing bought
        in it, and never the third's.
        """
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")
            _spend(target, "30.00")
            recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)

            answer = _post_purchase(
                auth_client, source, "10.00", shown_in=seed_periods[2].id,
            ).get_data(as_text=True)

            _before, _sources, _source_cell, name, cell = _OOB_CELL.split(answer)
            assert name == f"{target.id}-{seed_periods[1].id}"
            assert "Spending Money: $125.00 -- Projected" in cell
            assert "$30" not in cell


def _set_back(client, row):
    """Save *row*'s edit card with Status set to Projected."""
    return client.patch(
        f"/transactions/{row.id}",
        data={"status_id": ref_cache.status_id(StatusEnum.PROJECTED)},
    )


class TestTheEditCardRedrawsTheNextPaycheck:
    """The Actual box, and the Status box that undoes a carry (ruling#3977)."""

    def test_an_actual_typed_on_a_carried_envelope(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Nothing spent, carried whole (`$200.00`), then `$20.00` typed: `$180.00`.

        ``100 + (100 - 20)``.  The source's own cell is the request's primary
        swap, so only the target's rides out of band.
        """
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods)

            response = auth_client.patch(
                f"/transactions/{source.id}", data={"settled_amount": "20.00"},
            )

            cells = _oob_cells(response)
            assert response.headers["HX-Trigger"] == "balanceChanged"
            assert list(cells) == [target.id]
            assert "Spending Money: $180.00 -- Projected" in cells[target.id]

    def test_a_carried_envelope_set_back(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """`$65.00` spent, `$35.00` carried: the target's cell falls to its own `$100.00`.

        The save clears the link, so the cell is found from the link as it
        stood before the write.
        """
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")

            response = _set_back(auth_client, source)

            cells = _oob_cells(response)
            assert response.headers["HX-Trigger"] == "balanceChanged"
            assert list(cells) == [target.id]
            assert "Spending Money: $100.00 -- Projected" in cells[target.id]
            db.session.expire_all()
            assert source.rolled_into is None
            assert source.closed_on is None

    def test_one_read_draws_both_cells(self, app, auth_client, seed_user, seed_periods, reads):
        """The envelope's own cell and the next paycheck's, after one Save."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")

            assert list(_oob_cells(_set_back(auth_client, source))) == [target.id]
            assert len(reads) == 1

    def test_setting_it_back_is_refused_once_the_next_one_is_paid(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A 400 that names the paid envelope's paycheck, with the carry standing."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")
            transaction_service.settle_transaction(target)
            db.session.commit()
            payday = seed_periods[1].start_date.strftime("%b %-d, %Y")

            response = _set_back(auth_client, source)

            assert response.status_code == 400
            body = response.data.decode()
            assert (
                f"in the {payday} paycheck, and that one is already paid. Undo or "
                "reopen that one first, then this one."
            ) in body
            assert not _OOB_CELL.search(body)
            db.session.expire_all()
            assert source.rolled_into is target
            assert source.closed_on is not None


class TestOnlyTheOwnersDesktopGridGetsTheCells:
    """The gate the row's own out-of-band cell has always had."""

    def test_the_mobile_card_list_gets_none(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """``host=tp`` names the inline card list, whose page draws no grid cell."""
        with app.app_context():
            source, _, _ = _carried(seed_user, seed_periods, "65.00")

            response = _post_purchase(auth_client, source, "10.00", host="tp")

            assert not _oob_cells(response)

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companion_gets_none(self, app, seed_user, seed_periods):
        """A companion who drops ``host`` never reads the next row's private note."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")
            target.notes = "owner-private-note"
            db.session.commit()

            response = _post_purchase(
                sign_in_seed_companion(app), source, "10.00",
            )

            assert not _oob_cells(response)
            assert "owner-private-note" not in response.data.decode()
