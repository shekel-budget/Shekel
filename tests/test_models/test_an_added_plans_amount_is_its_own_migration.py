"""
Shekel Budget App -- migration ``8c3f5a7e19d4``: a plan no schedule wrote keeps its own amount

task#8007, **ruling#7985**, **ruling#8045**.  What is pinned, each on a test's own clone:

* the UPGRADE puts onto each purchase added by itself the amount its item stated for it, and
  takes the item's price away; what each plan is worth is the same before and after it;
* a repeating item's prices and bills are left as they are, and the line money left over waits
  on keeps its mark;
* it stops where an item prices such a purchase and states other than one price;
* the DOWNGRADE gives the item a price again, and its purchases read it or are marked;
* the database refuses the three states the older code could store.

The owner is paid every 14 days from Friday Jan 2 2026 (``seed_periods``).
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import AmountSourceEnum
from app.extensions import db
from app.services.one_off import place_row_of
from tests._empty import EMPTY_LIST
from tests._recurring_items import monthly_bill, row_answering
from tests._test_helpers import (
    add_txn,
    constraint_name_from,
    derived_span,
    load_migration_module,
    repriced_by_the_owner,
    resolved_amount,
    row_to_place,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "8c3f5a7e19d4_a_plan_no_schedule_wrote_keeps_its_own_amount.py",
)

_JAN_20 = date(2026, 1, 20)
_FEB_20 = date(2026, 2, 20)
_MAR_20 = date(2026, 3, 20)


def _down():
    """Take the database to the shape the older code reads."""
    run_migration_callable(_MIGRATION.downgrade, db.session)


def _up():
    """Bring it back to head."""
    run_migration_callable(_MIGRATION.upgrade, db.session)


def _run(statement, **values):
    """Run one statement past the ORM, committed."""
    db.session.execute(sqlalchemy.text(statement), values)
    db.session.commit()


def _held(row_id):
    """``(its own amount, whether its item prices it, its list's number, its mark)``."""
    amount, source, number, marked = db.session.execute(sqlalchemy.text(
        "SELECT estimated_amount, amount_source_id, series_number, is_override "
        "FROM budget.transactions WHERE id = :row_id"
    ), {"row_id": row_id}).one()
    assert source in (None, ref_cache.amount_source_id(AmountSourceEnum.TEMPLATE))
    return amount, source is not None, number, marked


def _prices(item_id):
    """The prices item *item_id* states, the first first."""
    return list(db.session.execute(sqlalchemy.text(
        "SELECT amount FROM budget.template_amount_versions "
        "WHERE transaction_template_id = :item_id "
        "ORDER BY series_number, effective_date NULLS FIRST"
    ), {"item_id": item_id}).scalars())


def _purchase(seed_user, period, name, amount):
    """A purchase of *name* added by itself in *period*, committed."""
    row = add_txn(db.session, seed_user, period, name, amount)
    db.session.commit()
    return row


def _another(row, period, amount):
    """A second purchase of *row*'s item in *period*, committed."""
    second = place_row_of(
        row.template, derived_span(period), row_to_place(amount),
        scenario_id=row.scenario_id,
    )
    db.session.commit()
    return second


class TestPurchasesAddedByThemselves:
    """A one-time item's: below the revision the item states the amount, and above it each does."""

    def test_one_reads_its_item_below_and_holds_its_amount_above(
        self, seed_user, seed_periods,
    ):
        """`$50.00`: the item's one price going down, the purchase's own coming up."""
        gift = _purchase(seed_user, seed_periods[1], "Gift", "50.00")
        row_id, item_id = gift.id, gift.template_id
        assert _held(row_id) == (Decimal("50.00"), False, None, False)
        assert _prices(item_id) == EMPTY_LIST

        _down()
        assert _held(row_id) == (None, True, 1, False)
        assert _prices(item_id) == [Decimal("50.00")]

        _up()
        assert _held(row_id) == (Decimal("50.00"), False, None, False)
        assert _prices(item_id) == EMPTY_LIST

    def test_two_of_one_item_are_each_worth_what_they_were(self, seed_user, seed_periods):
        """`$16.00`, then `$6.35`: below, the item states the newer and the older is marked.

        A mark is how the older code held an amount that is not its item's, and coming up it
        goes, since nothing was changed away from the item.
        """
        older = _purchase(seed_user, seed_periods[1], "Amazon", "16.00")
        newer = _another(older, seed_periods[2], "6.35")
        ids, item_id = (older.id, newer.id), older.template_id

        _down()
        assert [_held(row_id) for row_id in ids] == [
            (Decimal("16.00"), False, 1, True), (None, True, 1, False),
        ]
        assert _prices(item_id) == [Decimal("6.35")]

        _up()
        assert [_held(row_id) for row_id in ids] == [
            (Decimal("16.00"), False, None, False), (Decimal("6.35"), False, None, False),
        ]
        assert _prices(item_id) == EMPTY_LIST

    @pytest.mark.parametrize("statement, count", [
        (
            "INSERT INTO budget.template_amount_versions "
            "(transaction_template_id, series_number, effective_date, amount) "
            "VALUES (:item_id, 1, DATE '2026-02-01', 60.00)", 2,
        ),
        (
            "DELETE FROM budget.template_amount_versions "
            "WHERE transaction_template_id = :item_id", 0,
        ),
    ], ids=["two prices", "none"])
    def test_an_item_that_states_other_than_one_price_stops_it(
        self, seed_user, seed_periods, statement, count,
    ):
        """No writer makes one, so which amount its purchase takes is not guessed."""
        gift = _purchase(seed_user, seed_periods[1], "Gift", "50.00")
        row_id, item_id = gift.id, gift.template_id
        _down()
        _run(statement, item_id=item_id)

        with pytest.raises(RuntimeError, match="1 items price a plan no schedule") as said:
            _up()
        db.session.rollback()

        assert str((item_id, count)) in str(said.value)
        assert _held(row_id) == (None, True, 1, False)


@pytest.mark.usefixtures("seed_periods")
class TestARepeatingItem:
    """Its schedule's bills read its price on both sides of the revision."""

    def test_its_bills_and_its_price_are_left_as_they_are(self, seed_user):
        """A `$100.00` monthly bill from Jan 20, and Feb 20's typed over to `$75.00`."""
        bill = monthly_bill(seed_user, seed_user["account"], _JAN_20)
        priced, typed = (row_answering(bill, day) for day in (_JAN_20, _FEB_20))
        repriced_by_the_owner(typed, "75.00")
        db.session.commit()
        ids, item_id = (priced.id, typed.id), bill.id
        stands = [(None, True, 1, False), (Decimal("75.00"), False, 1, True)]
        assert [_held(row_id) for row_id in ids] == stands

        _down()
        assert [_held(row_id) for row_id in ids] == stands
        assert _prices(item_id) == [Decimal("100.00")]

        _up()
        assert [_held(row_id) for row_id in ids] == stands
        assert _prices(item_id) == [Decimal("100.00")]

    def test_a_line_money_waits_on_keeps_its_mark(self, seed_user, seed_periods):
        """`$0.00` of its own beside the bill, as Carry Forward makes it: marked on both sides."""
        bill = monthly_bill(seed_user, seed_user["account"], _JAN_20)
        line = place_row_of(
            bill, derived_span(seed_periods[3]), row_to_place("0.00"),
            scenario_id=seed_user["scenario"].id,
        )
        line.is_override = True
        db.session.commit()
        row_id = line.id

        _down()
        assert _held(row_id) == (Decimal("0.00"), False, 1, True)
        _up()
        assert _held(row_id) == (Decimal("0.00"), False, None, True)

    def test_every_plan_is_worth_what_it_was(self, seed_user, seed_periods):
        """Mar 20's bill, and a `$30.00` purchase of the same item beside it."""
        bill = monthly_bill(seed_user, seed_user["account"], _JAN_20)
        march = row_answering(bill, _MAR_20)
        added = place_row_of(
            bill, derived_span(seed_periods[5]), row_to_place("30.00"),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()
        worth = [Decimal("100.00"), Decimal("30.00")]
        assert [resolved_amount(row) for row in (march, added)] == worth

        _down()
        _up()
        db.session.expire_all()

        assert [resolved_amount(row) for row in (march, added)] == worth


class TestWhatTheDatabaseRefuses:
    """The two rules that took the place of "every planned row names a price list"."""

    def _refused(self, row_id, assignment):
        """The name of the rule that refuses *assignment* on one row."""
        with pytest.raises(IntegrityError) as refused:
            _run(
                f"UPDATE budget.transactions SET {assignment} WHERE id = :row_id",
                row_id=row_id,
            )
        db.session.rollback()
        return constraint_name_from(refused.value)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_bill_its_item_prices_names_the_list_it_reads(self, seed_user):
        """With none, nothing says which of the item's prices is this bill's."""
        bill = monthly_bill(seed_user, seed_user["account"], _JAN_20)

        assert self._refused(
            row_answering(bill, _JAN_20).id, "series_number = NULL",
        ) == "ck_transactions_priced_row_names_its_series"

    def test_a_purchase_added_by_itself_is_priced_by_nothing_else(
        self, seed_user, seed_periods,
    ):
        """It names no list, and its item never prices it."""
        row_id = _purchase(seed_user, seed_periods[1], "Gift", "50.00").id
        template_source = ref_cache.amount_source_id(AmountSourceEnum.TEMPLATE)

        for assignment in (
            "series_number = 1",
            f"series_number = 1, estimated_amount = NULL, amount_source_id = {template_source}",
        ):
            assert self._refused(row_id, assignment) == (
                "ck_transactions_added_row_owns_its_amount"
            )
