"""What step#6129's module says the form that sets money aside says.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up expenses, and then against
the page itself.  ``seed_periods_today`` puts today in paycheck 4 of 10, so 0 to 3 have finished.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardItemKindEnum, TxnTypeEnum
from app.extensions import db
from app.models.user import UserSettings
from app.utils.dates import display_today
from tests._card_items import charged_under
from tests._cards import add_card, add_savings
from tests._carried_envelopes import spend_on_payday
from tests._dated_books import an_account_opened_on
from tests._events import event_of, paid, shown
from tests._held_clock import signed_in_on
from tests._statement_rows import an_import
from tests._test_helpers import (
    generate_row_of,
    last_covered_day,
    make_expense_template,
    one_off_row_of,
    rebuild_calendar,
)
from tests._unplanned import bought_once
from tests.figures import plans
from tests.figures.families import read_figures
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, expect

_MODULE = MODULES / "money_is_set_aside_for_what_nobody_planned.py"
_THE_FORM = "page/templates/unplanned/new"


@pytest.fixture(autouse=True)
def _the_grid_opens_on(seed_user):
    """The grid opens on checking, as his settings say."""
    _opens_on(seed_user, seed_user["account"])


def _opens_on(seed_user, account):
    """Have the grid open on *account*."""
    settings = db.session.query(UserSettings).filter_by(user_id=seed_user["user"].id).one()
    settings.default_grid_account_id = account.id
    db.session.commit()


def _both_say(tmp_path, client):
    """What the module says the form says, once the form itself says the same.

    It is asked of what the reader says of every plan now, and keeps all of it.
    """
    figures = read_figures(client.application, {"plan": plans.read})
    done, written = expect(tmp_path, _MODULE.read_text(encoding="utf-8"), figures)
    assert done.returncode == 0, done.stderr
    expected = json.loads(written.read_text(encoding="utf-8"))
    page = client.get("/templates/unplanned/new").get_data(as_text=True)
    assert (figures_text(amounts_on(parsed(page))) or "no amount") == expected[_THE_FORM]
    assert expected == {**figures, _THE_FORM: expected[_THE_FORM]}
    return expected[_THE_FORM]


def test_the_average_then_each_expense(auth_client, seed_user, seed_periods_today, tmp_path):
    """90.10 less 10.00 back is 80.10; (200.00 + 80.10 + 30.00 - 5.00) / 4 = 76.275: $76.28.

    One is on the card and one was a refund alone, which stands last.  A shirt taken back came to
    nothing, so it is not listed.
    """
    first, second, third = seed_periods_today[:3]
    bought_once(seed_user, second, "Tire", "90.10", "-10.00")
    bought_once(seed_user, first, "Refund", "-5.00")
    bought_once(seed_user, first, "Shirt", "15.00", "-15.00")
    bought_once(seed_user, first, "Part", "200.00")
    bought_once(seed_user, third, "Order", "30.00", account=add_card(seed_user))

    assert _both_say(tmp_path, auth_client) == "76.28, 200.00, 80.10, 30.00, -5.00"


def test_one_its_bank_line_says_another_amount_of(
    auth_client, seed_user, seed_periods_today, tmp_path,
):
    """Put down at $41.00, and the bank took $40.00: 40 / 4 = 10.

    With a file on checking, a paycheck counts once the files reach 5 days past its end
    (ruling#7922), so one here does for all four.
    """
    order = bought_once(seed_user, seed_periods_today[1], "Order", "41.00")
    shown(
        event_of(order), Decimal("-40.00"), seed_periods_today[1].start_date,
        difference=Decimal("1.00"),
    )
    an_import(seed_user, declared=(
        seed_periods_today[0].start_date,
        last_covered_day(seed_periods_today[3]) + timedelta(days=5),
    ))
    db.session.commit()

    assert _both_say(tmp_path, auth_client) == "10.00, 40.00"


def test_what_is_none_of_them(auth_client, seed_user, seed_periods_today, tmp_path):
    """$40.00 beside what the average leaves out: 40 / 4 = 10.

    That is income, an unpaid bill, what repeats, savings' own spending, this paycheck's and a
    card's interest.
    """
    finished, running = seed_periods_today[1], seed_periods_today[4]
    bought_once(seed_user, finished, "Fine", "40.00")
    bought_once(seed_user, finished, "Unpaid", is_envelope=False)
    bought_once(seed_user, finished, "Gift", "70.00", account=add_savings(seed_user))
    bought_once(seed_user, running, "Order", "80.00")
    groceries = generate_row_of(make_expense_template(
        db.session, seed_user, amount="100.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
    ), finished)
    db.session.commit()
    spend_on_payday(groceries, "60.00")
    paid(one_off_row_of(
        finished, name="Old bike", amount="90.00", user_id=seed_user["user"].id,
        account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
    ))
    db.session.commit()
    day = finished.start_date
    charged_under(
        seed_user, seed_periods_today, add_card(seed_user), CardItemKindEnum.INTEREST,
        ("25.00", day, day),
    )

    assert _both_say(tmp_path, auth_client) == "10.00, 40.00"


def test_a_paycheck_the_books_were_not_open_for(
    auth_client, seed_user, seed_periods_today, tmp_path,
):
    """Opened on the second paycheck's first day, two are left: 40 / 2 = 20."""
    _opens_on(seed_user, an_account_opened_on(seed_user, seed_periods_today[1].start_date))
    card = add_card(seed_user)
    bought_once(seed_user, seed_periods_today[0], "Before", "90.00", account=card)
    bought_once(seed_user, seed_periods_today[1], "That day", "70.00", account=card)
    bought_once(seed_user, seed_periods_today[3], "Fine", "40.00", account=card)

    assert _both_say(tmp_path, auth_client) == "20.00, 40.00"


def test_a_paycheck_of_more_than_a_year_ago(auth_client, seed_user, tmp_path):
    """On Jan 20, 2027, paydays every second Friday from Jan 2, 2026: 50 / 25 = 2.

    Jan 30's paycheck is the first of the last year and Jan 1's the last that ended.
    """
    paychecks = rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 30, 14)

    with signed_in_on(auth_client, date(2027, 1, 20)):
        bought_once(seed_user, paychecks[1], "Last year's", "90.00")
        bought_once(seed_user, paychecks[2], "Fine", "50.00")

        assert _both_say(tmp_path, auth_client) == "2.00, 50.00"


def test_before_a_paycheck_has_finished(auth_client, seed_user, tmp_path):
    """His first payday is today, and $40.00 of it is spent: nothing to say yet."""
    first, *_ = rebuild_calendar(seed_user["user"].id, display_today(), 3, 14)
    bought_once(seed_user, first, "Fine", "40.00")

    assert _both_say(tmp_path, auth_client) == "no amount"
