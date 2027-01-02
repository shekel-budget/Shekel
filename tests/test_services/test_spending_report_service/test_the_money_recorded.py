"""Where the money went is asked of recorded money, whatever state its plan is in.

Josh's rulings of 2026-12-24 (step#6232):

* **ruling#6876**: the page counts an open envelope's purchases as they are made, in the month
  the envelope is filed in.  Estimate Surprises waits for the envelope to be closed.
* **ruling#6879**: a category is listed only where money was recorded, and "new" means money
  now and none the window before.  A purchase and its full refund are recorded money.
* **ruling#6877**: "Bills on time" counts only items holding a payment.  An envelope closed from
  its purchases is not timed.

Until then the page read closed plans alone, for all of it, and timed an envelope by the day it
was closed.  Each figure below is worked by hand from those rulings.

And whichever account its plan is filed on (step#5116, two recorded Decisions of 2026-12-29):
an envelope of Savings' counts for what checking or a card paid of it, and a card's purchases
stay in their months once it is archived.  Until then neither was in any month.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.category import Category
from app.services.balance_at import BalanceContext
from app.services.one_off import place_row_of
from app.services.spending_report_service import SpendingWindow, compute_spending_report
from tests._cards import add_card
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import bought, paid, transferred
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    create_transfer,
    derived_span,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    row_to_place,
    stored_transfer_of_no_item,
)

from ._helpers import _month_of


@pytest.fixture(name="plan")
def _plan(seed_user):
    """Make an open plan on checking, in a category of its own named after it."""
    categories = {}

    def _make(period, name, amount, *, is_envelope=True, due_date=None):
        if name not in categories:
            categories[name] = Category(
                user_id=seed_user["user"].id, group_name=f"All {name}", item_name=name,
            )
            db.session.add(categories[name])
            db.session.flush()
        return one_off_row_of(
            period, name=name, amount=amount, user_id=seed_user["user"].id,
            account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=categories[name].id, is_envelope=is_envelope, due_date=due_date,
        )
    return _make


def _report(seed_user, window):
    """The report of *window*, off a fresh read pass."""
    db.session.commit()
    return compute_spending_report(
        BalanceContext.build(seed_user["user"].id), window, user_settings=None,
    )


def _listed(report):
    """Each category of "Where It Went" and what was spent in it, in the page's order."""
    return [(row.item_name, row.amount) for group in report.breakdown for row in group.items]


def test_an_open_envelope_a_refund_a_bill_closed_at_nothing_and_an_unpaid_one(
    seed_user, monthly_periods, plan,
):
    """The recorded Decision's own case: $90.00 spent, two lines, and one surprise.

    Groceries is open with $90.00 of its $100.00 bought.  Clothing is open with a $30.00
    purchase and its refund, so it is listed at 30 - 30 = $0.00.  A $50.00 gym bill was closed
    at nothing, which is no money and so no line, and is 0 - 50 = -$50.00 as a surprise.  The
    $60.00 internet bill is not paid.  Groceries is not $10.00 under while it is open.
    """
    period = monthly_periods[0]
    day = period.start_date
    bought(plan(period, "Groceries", "100.00"), Decimal("90.00"), day)
    clothing = plan(period, "Clothing", "40.00")
    bought(clothing, Decimal("30.00"), day)
    bought(clothing, Decimal("-30.00"), day)
    paid(plan(period, "Gym", "50.00", is_envelope=False), amount=Decimal("0.00"))
    plan(period, "Internet", "60.00", is_envelope=False)

    report = _report(seed_user, _month_of(period))

    assert report.hero.spent_total == report.series[-1].total == Decimal("90.00")
    assert _listed(report) == [("Groceries", Decimal("90.00")), ("Clothing", Decimal("0"))]
    assert {row.item_name for row in report.changes} == {"Groceries", "Clothing"}
    assert [(row.name, row.delta) for row in report.surprises.rows] == [
        ("Gym", Decimal("-50.00")),
    ]
    assert report.surprises.net == Decimal("-50.00")
    # No bill was paid on any day.
    assert report.hero.payment_timing is None


def test_closing_the_envelope_moves_no_spending(seed_user, monthly_periods, plan):
    """$90.00 before and after, in one category; closed, it is a surprise of 90 - 100."""
    period = monthly_periods[0]
    groceries = plan(period, "Groceries", "100.00")
    bought(groceries, Decimal("90.00"), period.start_date)

    still_open = _report(seed_user, _month_of(period))
    paid(groceries)
    closed = _report(seed_user, _month_of(period))

    assert still_open.breakdown == closed.breakdown
    assert still_open.changes == closed.changes
    assert still_open.series == closed.series
    assert closed.hero.spent_total == Decimal("90.00")
    assert still_open.surprises.rows == EMPTY_LIST
    assert [row.delta for row in closed.surprises.rows] == [Decimal("-10.00")]


def test_what_the_bank_has_not_shown_and_what_is_on_the_card(seed_user, monthly_periods, plan):
    """$20.00 the bank took, $15.00 it has not shown and $40.00 on the Visa: $75.00.

    A planned payment to the card and a planned transfer to savings have moved nothing.
    """
    period = monthly_periods[0]
    day = period.start_date
    card, savings = add_card(seed_user), create_savings_account(
        seed_user, db.session, "Savings", Decimal("0.00"),
    )
    groceries = plan(period, "Groceries", "200.00")
    bought(groceries, Decimal("20.00"), day, bank_day=day)
    bought(groceries, Decimal("15.00"), day)
    bought(groceries, Decimal("40.00"), day, account=card)
    for account in (card, savings):
        create_transfer(seed_user, seed_user["account"], account, period, amount=Decimal("40.00"))

    report = _report(seed_user, _month_of(period))

    assert report.hero.spent_total == Decimal("75.00")
    assert _listed(report) == [("Groceries", Decimal("75.00"))]


def test_the_month_is_the_envelopes_not_the_purchases(seed_user, seed_periods, plan):
    """An envelope of the January 16 paycheck holds a $12.00 purchase made February 2.

    It is January's, the month the envelope is filed in, and February has nothing.
    """
    january_16 = seed_periods[1]
    bought(
        plan(january_16, "Groceries", "100.00"), Decimal("12.00"),
        january_16.start_date + timedelta(days=17),
    )

    january, february = (
        _report(seed_user, SpendingWindow(window_type="month", month=month, year=2026))
        for month in (1, 2)
    )

    assert january.hero.spent_total == Decimal("12.00")
    assert february.hero.spent_total == Decimal("0")
    assert february.hero.vs_prior.baseline == Decimal("12.00")
    assert february.breakdown == EMPTY_LIST


def test_new_is_money_now_and_none_the_window_before(seed_user, monthly_periods, plan):
    """Four categories over two paychecks, and what the second says of each.

    ========  ==============================  ===================  =========================
    category  the first paycheck              the second           said of the second
    ========  ==============================  ===================  =========================
    Gym       closed at $0.00: no money       $50.00 paid          new, up $50.00
    Clothing  $30.00 and its refund: $0.00    $20.00 bought        not new, up $20.00
    Coffee    $12.00 bought                   closed at $0.00      no line; a change of -$12
    Petrol    nothing                         $8.00 and its refund new, at $0.00
    ========  ==============================  ===================  =========================
    """
    first, second = monthly_periods[0], monthly_periods[1]

    def _bought(period, name, *amounts):
        envelope = plan(period, name, "100.00")
        for amount in amounts:
            bought(envelope, Decimal(amount), period.start_date)
        return envelope

    paid(plan(first, "Gym", "50.00", is_envelope=False), amount=Decimal("0.00"))
    _bought(first, "Clothing", "30.00", "-30.00")
    _bought(first, "Coffee", "12.00")
    paid(plan(second, "Gym", "50.00", is_envelope=False))
    _bought(second, "Clothing", "20.00")
    paid(_bought(second, "Coffee"), amount=Decimal("0.00"))
    _bought(second, "Petrol", "8.00", "-8.00")

    report = _report(seed_user, _month_of(second))

    assert {
        row.item_name: (row.amount, row.delta, row.is_new, group.is_new)
        for group in report.breakdown for row in group.items
    } == {
        "Gym": (Decimal("50.00"), Decimal("50.00"), True, True),
        "Clothing": (Decimal("20.00"), Decimal("20.00"), False, False),
        "Petrol": (Decimal("0.00"), Decimal("0.00"), True, True),
    }
    assert {
        row.item_name: (row.prior, row.current, row.delta, row.is_new) for row in report.changes
    } == {
        "Gym": (Decimal("0"), Decimal("50.00"), Decimal("50.00"), True),
        "Clothing": (Decimal("0.00"), Decimal("20.00"), Decimal("20.00"), False),
        "Coffee": (Decimal("12.00"), Decimal("0"), Decimal("-12.00"), False),
        "Petrol": (Decimal("0"), Decimal("0.00"), Decimal("0.00"), True),
    }


def test_the_comparisons_count_open_envelopes_of_earlier_windows(seed_user, monthly_periods, plan):
    """Three paychecks' open envelopes hold $60.00, $100.00 and $90.00.

    The third is against the second, 90 - 100 = -$10.00, and against the average of the two,
    (60 + 100) / 2 = $80.00: +$10.00.
    """
    for period, amount in zip(monthly_periods, ("60.00", "100.00", "90.00")):
        bought(plan(period, "Groceries", "120.00"), Decimal(amount), period.start_date)

    report = _report(seed_user, _month_of(monthly_periods[2]))

    assert [point.total for point in report.series[-3:]] == [
        Decimal("60.00"), Decimal("100.00"), Decimal("90.00"),
    ]
    assert (report.hero.vs_prior.baseline, report.hero.vs_prior.delta) == (
        Decimal("100.00"), Decimal("-10.00"),
    )
    assert (report.hero.vs_average.baseline, report.hero.vs_average.delta) == (
        Decimal("80.00"), Decimal("10.00"),
    )


@pytest.fixture(name="savings")
def _savings(seed_user):
    """Savings, holding $500.00."""
    return create_savings_account(seed_user, db.session, "Savings", Decimal("500.00"))


@pytest.fixture(name="savings_envelope")
def _savings_envelope(seed_user, savings):
    """Make an open $100.00 envelope filed on Savings in a period."""
    def _make(period, name):
        return generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="100.00", name=name,
                category_key="Groceries", is_envelope=True, account=savings,
            ),
            period,
        )
    return _make


@pytest.mark.parametrize("paid_from", ["card", "checking"])
def test_an_envelope_on_savings_is_spending_once_the_set_paid_into_it(
    seed_user, monthly_periods, savings_envelope, paid_from,
):
    """$40.00 bought from checking or the card into a Savings envelope is $40.00 spent.

    Savings paid for none of it, so the page names no account beside checking and the card.
    What it missed its $100.00 by waits, as any open envelope's does.
    """
    period = monthly_periods[0]
    account = {"card": add_card(seed_user), "checking": seed_user["account"]}[paid_from]
    bought(
        savings_envelope(period, "Vacation"), Decimal("40.00"), period.start_date,
        account=account,
    )

    report = _report(seed_user, _month_of(period))

    assert report.hero.spent_total == report.series[-1].total == Decimal("40.00")
    assert _listed(report) == [("Groceries", Decimal("40.00"))]
    assert report.surprises.rows == EMPTY_LIST
    assert report.scope.beside_names == EMPTY_TUPLE
    assert report.scope.card_names == ("Visa",)


def test_what_savings_paid_into_its_own_envelope_is_not_counted(
    seed_user, monthly_periods, savings_envelope,
):
    """$40.00 on the card and $25.00 from Savings into one envelope: $40.00, Savings not named.

    A second envelope Savings paid the whole $30.00 of is on no line.  Closed, the first came
    out at 65 - 100 = -$35.00 on Savings' own plan, and neither is a surprise of this page.
    """
    period = monthly_periods[0]
    day = period.start_date
    mixed, savings_own = (savings_envelope(period, name) for name in ("Vacation", "Holiday"))
    bought(mixed, Decimal("40.00"), day, account=add_card(seed_user))
    bought(mixed, Decimal("25.00"), day)
    bought(savings_own, Decimal("30.00"), day)
    for envelope in (mixed, savings_own):
        paid(envelope)

    report = _report(seed_user, _month_of(period))

    assert report.hero.spent_total == report.series[-1].total == Decimal("40.00")
    assert _listed(report) == [("Groceries", Decimal("40.00"))]
    assert [row.current for row in report.changes] == [Decimal("40.00")]
    assert report.scope.beside_names == EMPTY_TUPLE
    assert report.surprises.rows == EMPTY_LIST
    assert report.surprises.net == Decimal("0")


def test_money_moved_to_savings_and_spent_there_is_counted_once(
    seed_user, monthly_periods, savings, savings_envelope,
):
    """The recorded Decision's own case: $100.00 spent, and $100.00 on the page.

    $60.00 moves from checking to Savings, and Savings spends it from its Vacation envelope:
    $60.00, the transfer.  Then $40.00 goes on the card into the same envelope: 60 + 40 =
    $100.00.  Counted whole, the envelope was 60 + 40 again beside the transfer, $160.00.
    """
    period = monthly_periods[0]
    day = period.start_date
    transferred(
        create_transfer(
            seed_user, seed_user["account"], savings, period, amount=Decimal("60.00"),
        ),
        on=day,
    )
    vacation = savings_envelope(period, "Vacation")
    bought(vacation, Decimal("60.00"), day)
    before = _report(seed_user, _month_of(period))
    bought(vacation, Decimal("40.00"), day, account=add_card(seed_user))

    after = _report(seed_user, _month_of(period))

    assert before.hero.spent_total == Decimal("60.00")
    assert after.hero.spent_total == Decimal("100.00")
    assert _listed(after) == [("Uncategorized", Decimal("60.00")), ("Groceries", Decimal("40.00"))]


def test_a_savings_bill_checking_paid_is_spending(seed_user, monthly_periods, savings):
    """A $120.00 bill filed on Savings and paid from checking: $120.00, on time (step#7100).

    One Savings pays itself, $75.00, is not spending from checking and is on no line.
    """
    period = monthly_periods[0]
    by_checking, by_savings = (
        generate_row_of(
            make_expense_template(
                db.session, seed_user, amount=amount, name=name, account=savings,
            ),
            period,
        ) for name, amount in (("Insurance", "120.00"), ("Storage", "75.00"))
    )
    paid(by_checking, on=by_checking.due_date, account=seed_user["account"])
    paid(by_savings, on=by_savings.due_date)

    report = _report(seed_user, _month_of(period))

    assert report.hero.spent_total == Decimal("120.00")
    assert _listed(report) == [("Rent", Decimal("120.00"))]
    assert report.scope.beside_names == EMPTY_TUPLE
    assert report.hero.payment_timing["total_bills_paid"] == 1


def test_a_checking_bill_savings_paid_is_counted_whole(seed_user, monthly_periods, plan, savings):
    """A $920.00 checking bill Savings paid is $920.00, and the page names Savings (ruling#7096).

    So is what Savings paid of a checking envelope: $20.00 from checking and $35.00 from
    Savings is 20 + 35 = $55.00 of Groceries, and 920 + 55 = $975.00 in all.
    """
    period = monthly_periods[0]
    day = period.start_date
    paid(plan(period, "Taxes", "920.00", is_envelope=False), on=day, account=savings)
    groceries = plan(period, "Groceries", "100.00")
    bought(groceries, Decimal("20.00"), day)
    bought(groceries, Decimal("35.00"), day, account=savings)

    report = _report(seed_user, _month_of(period))

    assert report.hero.spent_total == Decimal("975.00")
    assert _listed(report) == [("Taxes", Decimal("920.00")), ("Groceries", Decimal("55.00"))]
    assert report.scope.beside_names == ("Savings",)


def test_an_archived_cards_months_keep_what_was_bought_on_it(
    seed_user, monthly_periods, plan, savings_envelope,
):
    """$15.00 in a checking envelope, $40.00 in a Savings one and $30.00 on the card: $85.00.

    The same $85.00 once the card is archived, which names it on that paycheck alone: the
    next has $9.00 of checking's and nothing on the card.
    """
    period, following = monthly_periods[0], monthly_periods[1]
    day = period.start_date
    card = add_card(seed_user)
    phone = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="30.00", name="Phone", is_envelope=True, account=card,
        ),
        period,
    )
    bought(plan(period, "Dining", "50.00"), Decimal("15.00"), day, account=card)
    bought(savings_envelope(period, "Vacation"), Decimal("40.00"), day, account=card)
    bought(phone, Decimal("30.00"), day)
    bought(plan(following, "Dining", "50.00"), Decimal("9.00"), following.start_date)
    before = _report(seed_user, _month_of(period))

    card.is_active = False
    after = _report(seed_user, _month_of(period))
    later = _report(seed_user, _month_of(following))

    for report in (before, after):
        assert report.hero.spent_total == Decimal("85.00")
        assert _listed(report) == [
            ("Groceries", Decimal("40.00")), ("Rent", Decimal("30.00")),
            ("Dining", Decimal("15.00")),
        ]
        assert report.scope.card_names == ("Visa",)
        assert report.scope.beside_names == EMPTY_TUPLE
    assert later.hero.spent_total == Decimal("9.00")
    assert later.hero.vs_prior.baseline == Decimal("85.00")
    assert later.scope.card_names == EMPTY_TUPLE


def test_bills_on_time_counts_what_holds_a_payment(seed_user, monthly_periods, plan):
    """Nine items, all due January 10 but one, and the five that hold a payment.

    =================================  ===========  ==========
    item                               paid         days early
    =================================  ===========  ==========
    Rent, a bill                       January 7    3
    Power, a bill                      January 12   0
    Water, a bill                      January 10   0
    Haircut, an envelope paid at once  January 9    1
    a transfer to savings              January 6    4
    Groceries, closed from a purchase  not timed    (closed the 14th)
    Dining, open with a purchase       not timed
    Gym, closed at $0.00               not timed
    a transfer of no item, with no     not timed
    due date
    =================================  ===========  ==========

    January 10 is a Saturday, so Power, paid on Monday, was paid the day the bank could take it
    (decided on step#1253).  Five of five on time, (3 + 0 + 0 + 1 + 4) / 5 = 1.60 days early.
    Timed by the day it was closed, Groceries would make it 5 of 6 and (8 - 4) / 6 = 0.67.
    """
    period, due = monthly_periods[0], date(2026, 1, 10)
    for name, day in (("Rent", 7), ("Power", 12), ("Water", 10)):
        paid(
            plan(period, name, "60.00", is_envelope=False, due_date=due),
            on=date(2026, 1, day),
        )
    paid(plan(period, "Haircut", "30.00", due_date=due), on=date(2026, 1, 9))
    groceries, dining = (
        plan(period, name, "100.00", due_date=due) for name in ("Groceries", "Dining")
    )
    for envelope in (groceries, dining):
        bought(envelope, Decimal("40.00"), date(2026, 1, 5))
    paid(groceries, on=date(2026, 1, 14))
    paid(
        plan(period, "Gym", "50.00", is_envelope=False, due_date=due),
        on=date(2026, 1, 8), amount=Decimal("0.00"),
    )
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    checking = seed_user["account"]
    for moved in (
        create_transfer(
            seed_user, checking, savings, period, amount=Decimal("70.00"), due_date=due,
        ),
        stored_transfer_of_no_item(
            seed_user, savings, period, amount=Decimal("80.00"),
        ),
    ):
        transferred(moved, on=date(2026, 1, 6))

    report = _report(seed_user, _month_of(period))

    assert report.hero.payment_timing == {
        "total_bills_paid": 5, "paid_on_time": 5, "paid_late": 0,
        "avg_days_before_due": Decimal("1.60"),
    }


@pytest.mark.parametrize("amount_and_day, days_late", [
    pytest.param(("0.00", None), None, id="nobody planned it"),
    # Its payday, January 2, is the day it was due.
    pytest.param(("15.00", None), 12, id="planned with no day"),
    pytest.param(("0.00", date(2026, 1, 13)), 1, id="a day was given"),
])
def test_a_charge_nobody_planned_is_no_bill_paid_late(
    seed_user, monthly_periods, plan, amount_and_day, days_late,
):
    """Internet, $60.00, is paid on its day, and the bank takes $15.00 more under its name.

    The $15.00 comes on January 14.  Planned at $0.00 and given no day, it was due on none: one
    bill, on time.  Otherwise it is a second bill, 12 days late or 1: of two, one on time, and
    (0 - 12) / 2 = -6.00 or (0 - 1) / 2 = -0.50.  Either way $75.00 was spent.
    """
    period, due = monthly_periods[0], date(2026, 1, 12)
    internet = plan(period, "Internet", "60.00", is_envelope=False, due_date=due)
    paid(internet, on=due)
    more = place_row_of(
        internet.template, derived_span(period), row_to_place(*amount_and_day),
        scenario_id=internet.scenario_id,
    )
    paid(more, on=date(2026, 1, 14), amount=Decimal("15.00"))

    report = _report(seed_user, _month_of(period))

    late = int(days_late is not None)
    assert report.hero.payment_timing == {
        "total_bills_paid": 1 + late, "paid_on_time": 1, "paid_late": late,
        "avg_days_before_due": Decimal(-(days_late or 0)) / (1 + late),
    }
    assert report.hero.spent_total == Decimal("75.00")


def test_the_report_asks_no_more_for_eight_plans_than_for_two(seed_user, monthly_periods, plan):
    """What was recorded for each plan is read for the whole page at once, never plan by plan."""
    period = monthly_periods[0]

    def listed_and_asked(*names):
        """How many plans the report lists once *names* join them, and in how many statements."""
        for name in names:
            bought(plan(period, name, "100.00"), Decimal("10.00"), period.start_date)
        db.session.commit()
        report, statements = capture_sql_statements(
            lambda: _report(seed_user, _month_of(period)),
        )
        return len(_listed(report)), len(statements)

    two, for_two = listed_and_asked("Groceries", "Dining")
    eight, for_eight = listed_and_asked("Fuel", "Gifts", "Books", "Pets", "Garden", "Toys")
    assert (two, eight) == (2, 8)
    assert for_eight == for_two
