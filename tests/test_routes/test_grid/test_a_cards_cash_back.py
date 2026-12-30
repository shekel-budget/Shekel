"""Checking's grid totals beside a card's cash back: none of it is checking's.

finding#5148, part 2, owned by plan step **credit_card:CC-6** (step#1033).
Cash back recorded from the card's statement is an entry below zero under the
card's Cash back item (step#1038, ruling#5812): it lowers what the card owes,
so it reaches checking only as a smaller payment into the card.  The grid's Total Income,
Total Expenses and Net Cash Flow are the balance account's own (ruling#2926),
so checking's carry none of it, though the row is drawn there.  Measured on
step#1242 alone, before the totals were the balance account's own: $15.00 of
cash back took checking's Total Income from $0 to $15.

What the card's OWN grid counts it as (ruling#5373: a rebate, never income) is
``tests/test_routes/test_a_cards_cash_back_is_a_rebate.py``'s, on a redemption
by hand.  A case about a card's statement needs the card BESIDE checking, which
the seeded owner's checking is.
"""

from datetime import timedelta
from decimal import Decimal

from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._statement_forms import pressing, reconcile_form_fields
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_account_of_type
from tests.test_routes._grid_rows import row_figures


#: What the card's Reconcile page says it does with a line of cash back: a
#: redemption under the card's Cash back item since step#1038 (ruling#5568).
_CREDIT_WORDS = "Add records this as cash back redeemed under this card's"


def _cash_back_recorded(auth_client, seed_user, paycheck):
    """Record $15.00 of cash back on a new card, as the Reconcile page's own bytes post it.

    Dated today, inside *paycheck*: the card's books open the day before
    (``create_account_of_type``), so an earlier day of the paycheck could
    precede them.

    Args:
        auth_client: The signed-in owner's client.
        seed_user: The seeded owner, whose checking is the grid's balance line.
        paycheck: The paycheck holding today, which the row must be filed in.

    Returns:
        The id of the row the page recorded on the card.
    """
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("-800.00"),
    )
    db.session.commit()
    posted_on = display_today()
    assert paycheck.start_date <= posted_on
    line = a_bank_line(
        seed_user,
        an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
            declared=(posted_on - timedelta(days=3), posted_on),
        ),
        amount="15.00", merchant="CASH BACK", description="CASH BACK",
        posted_on=posted_on,
    )
    db.session.commit()
    card_id, line_id = card.id, line.id
    url = f"/accounts/{card_id}/statements/reconcile"
    page = auth_client.get(url).get_data(as_text=True)
    assert _CREDIT_WORDS in " ".join(page.split())

    answered = auth_client.post(
        url, data=MultiDict(pressing(reconcile_form_fields(page), line_id)),
    )

    assert answered.status_code == 200
    (row,) = db.session.query(Transaction).filter_by(account_id=card_id).all()
    assert row.pay_period_id == paycheck.id
    assert row.status.is_settled
    return row.id


def test_the_checking_grid_totals_carry_none_of_a_cards_cash_back(
    auth_client, seed_user, seed_periods_today,
):
    """The row is drawn on checking's grid; Total Income and Net Cash Flow stay $0.

    Nothing else is in the paycheck, so before the cash back both read ``$0``
    and after it the same: $15.00 moved on the card and nothing on checking.
    """
    row_id = _cash_back_recorded(auth_client, seed_user, seed_periods_today[4])

    page = auth_client.get("/grid?periods=1&offset=0").get_data(as_text=True)

    assert f'id="txn-cell-{row_id}-{seed_periods_today[4].id}"' in page
    assert row_figures(page, "Total Income") == ["$0"]
    assert row_figures(page, "Total Expenses") == ["$0"]
    assert row_figures(page, "Net Cash Flow") == ["$0"]
