"""A bill the bank took in two charges, which the second one's tests read (step#8039).

Electric is planned at $120.00 and the bank takes $70.00 on Jan 17 and $50.00 on Jan 19, read on
Jan 20 (``tests/_electric_in_parts.py``).  A case freezes the clock there itself.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    AddPass,
    BillCharge,
    NewEnvelope,
    PurchaseCreation,
    add_charge_to_bill,
)
from app.services.unplanned_paycheck import unplanned_paycheck
from tests._card_charges import press_credit
from tests._cards import add_card, give_it_its_payment
from tests._electric_in_parts import FIFTY, JAN_17, SEVENTY, electric_planned
from tests._events import matched, paid, payment_of, payments_of
from tests._filed_lines import answered
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import generate_row_of, make_expense_template, one_off_row_of
from tests._unplanned import set_aside

JAN_19 = date(2026, 1, 19)

#: A day after the last saved paycheck, so that a card's payment starting then moves no balance.
_LONG_AFTER = date(2026, 12, 31)


def repeating_and_paid_in_full(seed_user, period, *, on_a_card=False):
    """Electric, which repeats, Paid at its $120.00; $350.00 in Unplanned; the bank's two lines.

    :func:`repeating_with_both_lines`, of a bill marked Paid at its plan.
    """
    return repeating_with_both_lines(
        seed_user, period, marked=Decimal("120.00"), on_a_card=on_a_card,
    )


def repeating_with_both_lines(seed_user, period, *, marked, on_a_card=False):
    """Electric, which repeats; $350.00 in Unplanned; and the bank's two lines of it.

    Args:
        seed_user: The seeded user bundle.
        period: The paycheck they are all in.
        marked: What it is marked Paid at, or ``None`` for a bill still to pay.
        on_a_card: Whether it was paid on a card, at its plan, whose statement the lines are
            then on.

    Returns:
        ``seed_user``, ``bill``, ``unplanned``, ``account``, ``statement``, the import, and
        ``first`` and ``second``, its lines.  Committed, with neither line answered.
    """
    _item, (unplanned,) = set_aside(seed_user, period)
    bill = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="120.00", name="Electric", category_key="Groceries",
        ),
        period,
    )
    account = seed_user["account"]
    if on_a_card:
        account = add_card(seed_user)
        press_credit(bill, card_account_id=account.id)
    elif marked is not None:
        paid(bill, on=JAN_17, amount=marked)
    statement = an_import(seed_user, account=account)
    first, second = (
        a_bank_line(seed_user, statement, amount=amount, posted_on=day, description="POWER CO")
        for amount, day in (("-70.00", JAN_17), ("-50.00", JAN_19))
    )
    db.session.commit()
    return SimpleNamespace(
        seed_user=seed_user, bill=bill, unplanned=unplanned, account=account,
        statement=statement, first=first, second=second,
    )


def paid_at_its_first_charge(seed_user, period, *, on_a_card=False):
    """:func:`repeating_and_paid_in_full`, once its $70.00 is matched, with the $50.00 waiting."""
    books = repeating_and_paid_in_full(seed_user, period, on_a_card=on_a_card)
    matched(books.first, payment_of(books.bill), difference=FIFTY)
    db.session.commit()
    return books


def on_a_card_paid_later(seed_user, period):
    """:func:`paid_at_its_first_charge` on a card whose payment starts past the saved paychecks."""
    books = paid_at_its_first_charge(seed_user, period, on_a_card=True)
    give_it_its_payment(books.account, seed_user["account"], since=_LONG_AFTER)
    db.session.commit()
    return books


def under_the_name(seed_user, line, name="Electric", **more):
    """The ADD that puts *line* under *name*, a new one where he has none, in Groceries.

    Args:
        seed_user: The seeded user bundle.
        line: The bank's line.
        name: What he typed for it.
        **more: What else he answered, as ``no_part_of`` the bills he was asked about.
    """
    return PurchaseCreation(
        line_id=line.id, new_envelope=NewEnvelope(
            name=name, category_id=seed_user["categories"]["Groceries"].id,
        ), **more,
    )


def electric_taken_short(seed_user, seed_periods):
    """:func:`electric_and_a_statement`, with Electric Paid by a line of $70.00 and no other."""
    books = electric_and_a_statement(seed_user, seed_periods)
    taken_short(books)
    return books


def an_envelope_beside_it(books, period, name="Groceries", amount="300.00"):
    """A one-time envelope of *period* beside the bill, under Groceries, holding no purchase.

    Args:
        books: The bill's books, by any function here.
        period: The paycheck it is in.
        name: What it is called.
        amount: What is set aside in it.

    Returns:
        Its row, committed.
    """
    row = one_off_row_of(
        period, name=name, amount=amount, is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.account.id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
        category_id=books.seed_user["categories"]["Groceries"].id,
    )
    db.session.commit()
    return row


def electric_and_a_statement(seed_user, seed_periods):
    """Electric, $120.00 and nothing paid, and an import of checking's to hold lines.

    Returns:
        ``seed_user``, ``periods``, ``account``, ``bill`` and ``statement``.
    """
    return SimpleNamespace(
        seed_user=seed_user, periods=seed_periods, account=seed_user["account"],
        bill=electric_planned(seed_user, seed_periods), statement=an_import(seed_user),
    )


def a_line(books, amount="-50.00", on=JAN_19, **said):
    """A line of the bank's on *books*' statement, committed."""
    line = a_bank_line(
        books.seed_user, books.statement, amount=amount, posted_on=on,
        description="POWER CO", **said,
    )
    db.session.commit()
    return line


def taken_short(books, bill=None, *, paid_on=JAN_17, **said):
    """Mark a $120.00 bill Paid at the $70.00 of a line of Jan 17, matched to it; the bill.

    Args:
        books: :func:`electric_and_a_statement`'s.
        bill: The bill; Electric by default.
        paid_on: The day he says he paid it; the bank's by default.
        **said: What else its line states, such as its ``merchant``.
    """
    bill = books.bill if bill is None else bill
    paid(bill, on=paid_on, amount=SEVENTY)
    matched(a_line(books, "-70.00", JAN_17, **said), payment_of(bill))
    db.session.commit()
    return bill


def add_charge(seed_user, line, bill, account=None, *, at_import=False):
    """Add *line* to *bill* by its door, answered for as its page would; what it did."""
    scope = a_scope(seed_user, account)
    (sent,) = answered(scope, BillCharge(line_id=line.id, transaction_id=bill.id))
    return add_charge_to_bill(
        sent, AddPass.after_the_matches(scope, filed_at_import=at_import),
    )


def bank_took(bill):
    """What the bank took for *bill*, as ``[(day, amount)]`` in the order it was recorded."""
    return [(one.side.bank_day.day, abs(one.amount)) for one in payments_of(bill)]


def left_in_unplanned(books):
    """What its paycheck still holds for what nobody planned."""
    db.session.expire_all()
    return unplanned_paycheck(
        books.unplanned, BalanceContext.build(books.seed_user["user"].id),
    ).money.left
