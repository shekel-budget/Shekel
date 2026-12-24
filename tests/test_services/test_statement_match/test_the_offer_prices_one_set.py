"""The statement screen prices its offer list as one set (step#4093, ruling#4557).

Each offer arm asks the settle composition's per-item form once for its
whole list, where it asked each item alone (a ``try`` around a set of one)
until that ruling: one load for the list, and an item the amount model
cannot price answers ``None`` alone and is counted among the unpriceable.
These cases grade the two halves of that: a refused row and a refused
transfer leg among priced ones leave their neighbours offered at their
figures, and the screen's statements do not grow with the number of
distinct definitions it offers.
"""

import re
from decimal import Decimal

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app import ref_cache
from app.enums import TxnTypeEnum
from app.services import pay_calendar
from app.services.statement_match import RowKind, candidates_for
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    generate_row_of,
    generate_transfer_of,
    make_every_period_rule,
    make_expense_template,
    state_template_price,
    leftover_answer_for,
)

from ._builders import a_basis


def _a_bill(seed_user, period, name, amount):
    """A bill on checking priced *amount* by its definition, its row in *period*."""
    return generate_row_of(
        make_expense_template(db.session, seed_user, amount=amount, name=name),
        period,
    )


def _an_unpriced_bill(seed_user, period):
    """A bill on checking whose definition states no price, its row in *period*.

    The definition is written around the price door, so its series is
    empty and amount rule 3 refuses the row ("holds NO FIRST PRICE").
    """
    template = TransactionTemplate(
        user_id=seed_user["user"].id,
        account_id=seed_user["account"].id,
        category_id=seed_user["categories"]["Rent"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        leftover_answer_id=leftover_answer_for(),
        name="Never Stated",
    )
    db.session.add(template)
    db.session.flush()
    make_every_period_rule(db.session, template)
    return generate_row_of(template, period)


def _a_transfer(seed_user, period, savings, name, amount):
    """A transfer from checking into *savings*, its definition priced *amount* or nothing.

    ``amount=None`` leaves the definition's series empty, so the transfer
    is refused as the unpriced bill is.
    """
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        from_account_id=seed_user["account"].id,
        to_account_id=savings.id,
        name=name,
    )
    db.session.add(template)
    db.session.flush()
    if amount is not None:
        state_template_price(template, Decimal(amount))
    make_every_period_rule(db.session, template)
    return generate_transfer_of(template, period)


def _offered(seed_user):
    """Return checking's offer set, asked as the screen asks it."""
    return candidates_for(
        seed_user["account"].id,
        pay_calendar.calendar_for(seed_user["user"].id),
        a_basis(seed_user),
    )


class TestAnUnpriceableItemIsItsOwnAnswer:
    """A row and a leg nothing can price are counted; their neighbours are offered."""

    def test_the_refused_row_and_leg_are_counted_and_the_rest_offered(
        self, app, seed_user, seed_periods,
    ):
        """Two bills and a transfer offered at their figures; the two unpriced ones counted.

        Each figure is the item's definition price, signed for checking:
        money leaving it, so ``-100.00``, ``-101.00`` and the transfer's
        ``-200.00``.
        """
        with app.app_context():
            period = seed_periods[0]
            savings = create_savings_account(
                seed_user, db.session, "Money Market", Decimal("5000.00"),
            )
            first = _a_bill(seed_user, period, "Water", "100.00")
            unpriced_row = _an_unpriced_bill(seed_user, period)
            second = _a_bill(seed_user, period, "Power", "101.00")
            xfer = _a_transfer(seed_user, period, savings, "To Savings", "200.00")
            unpriced_xfer = _a_transfer(
                seed_user, period, savings, "Unstated", None,
            )
            db.session.commit()

            offered = _offered(seed_user)

            assert {
                (row.kind, row.row_id): row.cash_amount for row in offered.rows
                if row.kind in (RowKind.TRANSACTION, RowKind.LEG)
            } == {
                (RowKind.TRANSACTION, first.id): Decimal("-100.00"),
                (RowKind.TRANSACTION, second.id): Decimal("-101.00"),
                (RowKind.LEG, xfer.id): Decimal("-200.00"),
            }
            assert offered.unpriceable == (
                (RowKind.TRANSACTION, unpriced_row.id),
                (RowKind.LEG, unpriced_xfer.id),
            )


_TABLE_READ = re.compile(r"\bFROM ([a-z_]+\.[a-z_]+)")


def _tables_offering(seed_user):
    """Return the tables checking's offer set reads, fresh after a commit, and its rows.

    Committed and expired first, so every row the screen offers is loaded
    from nothing; the calendar and the basis are built outside the
    measurement, as the review pass builds them once.
    """
    db.session.commit()
    db.session.expire_all()
    calendar = pay_calendar.calendar_for(seed_user["user"].id)
    basis = a_basis(seed_user)
    offered, statements = capture_sql_statements(
        lambda: candidates_for(seed_user["account"].id, calendar, basis),
    )
    return (
        [_TABLE_READ.search(text).group(1) for text, _params in statements],
        offered.rows,
    )


class TestTheOfferCostsTheSameAtOneAndFourDefinitions:
    """The offer set's statements are flat in its distinct definitions."""

    def test_four_bills_and_four_transfers_read_what_one_of_each_does(
        self, app, seed_user, seed_periods,
    ):
        """One bill and one transfer, then three more of each: the same statements.

        Each bill and each transfer has a definition of its own, so the
        second measurement prices four definitions of each kind where the
        first priced one.  An arm that loaded per item, or per definition,
        reads more tables in proportion and fails it.
        """
        with app.app_context():
            period = seed_periods[0]
            savings = create_savings_account(
                seed_user, db.session, "Money Market", Decimal("5000.00"),
            )
            _a_bill(seed_user, period, "Bill 0", "100.00")
            _a_transfer(seed_user, period, savings, "Transfer 0", "200.00")
            one, one_rows = _tables_offering(seed_user)

            for number in range(1, 4):
                _a_bill(seed_user, period, f"Bill {number}", f"{100 + number}.00")
                _a_transfer(
                    seed_user, period, savings, f"Transfer {number}",
                    f"{200 + number}.00",
                )
            four, four_rows = _tables_offering(seed_user)

            assert len(four_rows) == len(one_rows) + 6
            assert one == four
