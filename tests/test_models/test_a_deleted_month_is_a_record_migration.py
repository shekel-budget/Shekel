"""
Shekel Budget App -- migration ``d3a86f1c5e92``: a deleted month is a record on its item

Step#5217, its task#7222.  Each hidden row that was a month its owner deleted becomes a record on
the bill or the transfer, and its row goes; a row an archive hid stays.  Coming down, each
deletion's row is put back out of the audit log.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import MovementFigureSourceEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from tests._empty import EMPTY_LIST
from tests._recurring_items import every_row_of, monthly_item
from tests._test_helpers import (
    an_entered_day,
    create_account_of_type,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "d3a86f1c5e92_a_deleted_month_is_a_record_on_its_item.py",
)

_JAN_10 = date(2026, 1, 10)
_FEB_10 = date(2026, 2, 10)
_MAR_10 = date(2026, 3, 10)
_APR_10 = date(2026, 4, 10)

#: Each kind's tables and columns: its items, its rows, and how a row and a record name an item.
_KINDS = {
    "bill": (
        "transaction_templates", "transactions", "template_id", "transaction_template_id",
    ),
    "transfer": (
        "transfer_templates", "transfers", "transfer_template_id", "transfer_template_id",
    ),
}

pytestmark = pytest.mark.usefixtures("seed_periods")


def _run(sql, **values):
    """Run *sql* and return its rows, or none where it returns none."""
    result = db.session.execute(text(sql), values)
    return [tuple(row) for row in result] if result.returns_rows else []


class _Item:
    """An item of one kind and its rows, asked and changed by SQL alone."""

    def __init__(self, seed_user, kind):
        """$100.00 on the 10th from Jan 10, saved with its rows."""
        self.items, self.rows, self.link, self.owner = _KINDS[kind]
        item = monthly_item(seed_user, kind, _JAN_10)
        self.ids = {row.occurs_on: row.id for row in every_row_of(item).values()}
        self.id = item.id

    def set(self, day, **values):
        """Write *values* on the row of *day*."""
        assigned = ", ".join(f"{column} = :{column}" for column in values)
        _run(f"UPDATE budget.{self.rows} SET {assigned} WHERE id = :row",
             row=self.ids[day], **values)

    def archive(self, day):
        """Say the item was archived on *day*."""
        _run(f"UPDATE budget.{self.items} SET archived_on = :day WHERE id = :item",
             day=day, item=self.id)

    def records(self):
        """``(place, date)`` of each month recorded as deleted."""
        return _run(
            "SELECT place_in_line, occurs_on FROM budget.deleted_occurrences "
            f"WHERE {self.owner} = :item ORDER BY place_in_line, occurs_on", item=self.id,
        )

    def hidden(self):
        """``(id, place, date)`` of each hidden row."""
        return _run(
            f"SELECT id, place_in_line, occurs_on FROM budget.{self.rows} "
            f"WHERE {self.link} = :item AND is_deleted ORDER BY occurs_on", item=self.id,
        )

    def stored(self, day):
        """Every column of the row of *day*, as it is stored, or ``None`` for no row."""
        found = _run(
            f"SELECT to_jsonb(r) FROM budget.{self.rows} AS r WHERE id = :row",
            row=self.ids[day],
        )
        return found[0][0] if found else None


@pytest.fixture(name="item", params=sorted(_KINDS))
def _item(request, seed_user):
    """$100.00 on the 10th from Jan 10, a bill or a transfer, one revision down."""
    item = _Item(seed_user, request.param)
    run_migration_callable(_MIGRATION.downgrade, db.session)
    return item


def _paid_nothing(item):
    """What a row of *item* stores once it is marked Paid at $0.00, which moves no money."""
    paid = {"status_id": ref_cache.status_id(StatusEnum.DONE)}
    if item.rows == "transactions":
        return paid | {"closed_on": _JAN_10}
    return paid | {
        "settled_figure": Decimal("0.00"),
        "settled_figure_source_id": ref_cache.movement_figure_source_id(
            MovementFigureSourceEnum.TYPED,
        ),
    }


def _up():
    """Run the upgrade."""
    run_migration_callable(_MIGRATION.upgrade, db.session)


def _down():
    """Run the downgrade."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def test_a_month_deleted_by_hand_is_recorded_by_its_place(item):
    """March, the 3rd, deleted: the item says so, its row goes, and coming down puts it back."""
    item.set(_MAR_10, is_deleted=True)
    before = item.stored(_MAR_10)

    _up()

    assert item.records() == [(3, None)]
    assert item.stored(_MAR_10) is None
    assert item.hidden() == EMPTY_LIST

    _down()

    assert item.stored(_MAR_10) == before


def test_one_on_a_card_keeps_the_card_and_its_day(item, seed_user):
    """On the card since Mar 12, so due then; one off a card, February's, keeps neither."""
    card = create_account_of_type(seed_user, db.session, "Credit Card", "Card").id
    day = date(2026, 3, 12)
    item.set(_FEB_10, is_deleted=True)
    item.set(_MAR_10, is_deleted=True, due_date=day, on_card_from=day, **{
        "account_id" if item.rows == "transactions" else "to_account_id": card,
    })

    _up()

    assert _run(
        "SELECT place_in_line, on_card_id, on_card_from FROM budget.deleted_occurrences "
        "ORDER BY place_in_line"
    ) == [(2, None, None), (3, card, day)]


def test_one_off_the_schedule_is_recorded_by_its_date(item):
    """A row with no place in the line, deleted: March 10's is known by its day."""
    item.set(_MAR_10, is_deleted=True, place_in_line=None)

    _up()
    assert item.records() == [(None, _MAR_10)]

    _down()
    assert item.hidden() == [(item.ids[_MAR_10], None, _MAR_10)]


def test_what_the_archive_hid_stays_hidden(item):
    """Archived Mar 1: March's plan is the archive's; January's, paid and deleted, is not."""
    item.set(_JAN_10, is_deleted=True, **_paid_nothing(item))
    item.set(_MAR_10, is_deleted=True)
    item.archive(date(2026, 3, 1))

    _up()

    assert item.records() == [(1, None)]
    assert item.hidden() == [(item.ids[_MAR_10], 3, _MAR_10)]

    _down()
    assert [row for row, _place, _day in item.hidden()] == [
        item.ids[_JAN_10], item.ids[_MAR_10],
    ]


def test_a_month_another_row_holds_is_not_deleted(item):
    """April's row at March's place holds the 3rd, so the hidden one beside it says nothing."""
    item.set(_MAR_10, is_deleted=True)
    item.set(_APR_10, place_in_line=3)

    _up()

    assert item.records() == EMPTY_LIST
    assert item.stored(_MAR_10) is None


def test_a_row_that_says_no_month_is_left(item):
    """With neither a place nor a date there is nothing to record."""
    item.set(_MAR_10, is_deleted=True, place_in_line=None, occurs_on=None)

    _up()

    assert item.records() == EMPTY_LIST
    assert item.hidden() == [(item.ids[_MAR_10], None, None)]


def test_a_month_whose_paycheck_is_gone_is_not_put_back(item):
    """Coming down has no paycheck to put March's row in, and drops the record."""
    item.set(_MAR_10, is_deleted=True)
    _up()
    _run(
        "DELETE FROM budget.pay_periods WHERE id = :period",
        period=_run(
            "SELECT (old_data->>'pay_period_id')::integer FROM system.audit_log "
            "WHERE operation = 'DELETE' AND table_name = :rows AND row_id = :row",
            rows=item.rows, row=item.ids[_MAR_10],
        )[0][0],
    )

    _down()

    assert item.hidden() == EMPTY_LIST


def test_an_envelope_carried_into_a_deleted_month_is_let_go(seed_user):
    """February's $20.00 left over was carried into March, which its owner deleted."""
    bill = _Item(seed_user, "bill")
    _down()
    bill.set(
        _FEB_10, status_id=ref_cache.status_id(StatusEnum.DONE), closed_on=_FEB_10,
        rolled_into_id=bill.ids[_MAR_10],
    )
    bill.set(_MAR_10, is_deleted=True)

    _up()

    assert bill.records() == [(3, None)]
    assert bill.stored(_FEB_10)["rolled_into_id"] is None


def test_a_paid_bill_deleted_since_says_the_day_it_was_paid(seed_user):
    """March's $100.00 paid Mar 12 and deleted: Paid again and hidden, closed Mar 12.

    Its payment said the day and went with the delete, and a paid bill with no payment says it
    itself (step#6236).
    """
    bill = _Item(seed_user, "bill")
    row = db.session.get(Transaction, bill.ids[_MAR_10])
    transaction_service.settle_transaction(row, settle_day=an_entered_day(date(2026, 3, 12)))
    db.session.commit()
    transaction_service.delete_transaction(row, seed_user["user"].id)
    db.session.commit()
    assert bill.stored(_MAR_10) is None

    _down()

    row = bill.stored(_MAR_10)
    assert (row["is_deleted"], row["place_in_line"], row["closed_on"]) == (
        True, 3, "2026-03-12",
    )
    assert row["status_id"] == ref_cache.status_id(StatusEnum.DONE)
    _up()
    assert bill.records() == [(3, None)]


def test_a_paid_transfer_deleted_since_comes_back_as_a_plan(seed_user):
    """Its $100.00 payments went with the delete, so nothing says it was paid.

    The delete is written here as the app writes it, the record and the row's removal in one
    transaction; so is its being paid, whose payments nothing here asks for.
    """
    transfer = _Item(seed_user, "transfer")
    transfer.set(
        _MAR_10, status_id=ref_cache.status_id(StatusEnum.DONE),
        settled_figure=Decimal("100.00"),
        settled_figure_source_id=ref_cache.movement_figure_source_id(
            MovementFigureSourceEnum.TYPED,
        ),
    )
    _run(
        "INSERT INTO budget.deleted_occurrences (transfer_template_id, place_in_line) "
        "VALUES (:item, 3)", item=transfer.id,
    )
    _run("DELETE FROM budget.transfers WHERE id = :row", row=transfer.ids[_MAR_10])

    _down()

    row = transfer.stored(_MAR_10)
    assert (row["is_deleted"], row["place_in_line"], row["settled_figure"]) == (True, 3, None)
    assert row["status_id"] == ref_cache.status_id(StatusEnum.PROJECTED)
    _up()
    assert transfer.records() == [(3, None)]
