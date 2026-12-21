"""
Shekel Budget App -- the analytics calendar draws a card's row on the day the card counts it

Plan task plan#2959.  A bill on a card counts from its own date, never its
paycheck's (ruling plan#2926), and the calendar drew every row on its paycheck's
clamp, so a card's row dated outside its paycheck was drawn on one day while the
card's balance line stepped on another.  Measured 2026-12-15 through
``get_month_detail``: $800 bought Jan 14 with its row in the Jan 16 paycheck was
drawn Jan 16 with the card owing it from Jan 14, and $50 bought Jan 31 with its
row in the Feb 13 paycheck was drawn, and counted, in February.  Both now ask one
rule (``balance_at._cash_plan.counted_day``).  A marked row stays on its own date
(ruling plan#4575), and checking's calendar draws a card's row there too (ruling
plan#4576); checking's own rows keep their paycheck's day.  A checking bill put on
the card by Credit is the card's from that press (plan task plan#5095).

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30, Feb 13
and fortnightly on.  The card (``Visa``) closes on the 5th and falls due on the
27th, its books open on Jan 2 at $0.00, and it has no worked-out payment, so its
balance line moves by the rows alone.  Checking starts at $1,000.00.
"""

from datetime import date
from decimal import Decimal

from app.enums import StatusEnum
from app.extensions import db
from app.services import calendar_service, transaction_service
from tests._test_helpers import add_txn, freeze_today
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card, _one_off, _spend

_ZERO = Decimal("0")


def _month(seed_user, monkeypatch, month, today, account=None):
    """The month view of *account*'s calendar (checking's by default) as it renders on *today*."""
    freeze_today(monkeypatch, today)
    return calendar_service.get_month_detail(
        seed_user["user"].id, 2026, month,
        account_id=None if account is None else account.id,
        today=today, user_settings=None,
    )


def _drawn(summary, day):
    """The day's entries as ``(name, amount)`` pairs; ``[]`` for a day drawing none."""
    return [(e.name, e.amount) for e in summary.day_entries.get(day, [])]


def _line(summary, *days):
    """The balance line's end-of-day figures on *days*."""
    return [summary.daily.daily_balances[day] for day in days]


def test_a_row_dated_before_its_paycheck_is_drawn_on_its_date(
    seed_user, seed_periods, monkeypatch,
):
    """$800 bought Jan 14, its row in the Jan 16 paycheck: drawn Jan 14, where the card steps.

    The card's line reads $0.00 on Jan 13 and -$800.00 on Jan 14, so the row is
    drawn and counted on Jan 14 and Jan 16 draws nothing.  It was drawn on Jan
    16, its date clamped into its paycheck.
    """
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[1], "800.00", date(2026, 1, 14))

    january = _month(seed_user, monkeypatch, 1, date(2026, 1, 5), card)

    assert _drawn(january, 14) == [("Groceries", Decimal("800.00"))]
    assert january.day_totals[14] == (_ZERO, Decimal("800.00"))
    assert _drawn(january, 16) == []
    assert _line(january, 13, 14) == [Decimal("0.00"), Decimal("-800.00")]


def test_a_row_dated_after_its_paycheck_is_drawn_on_its_date(
    seed_user, seed_periods, monkeypatch,
):
    """$100 bought Jan 20, its row in the Jan 2 paycheck (Jan 2 - Jan 15): drawn Jan 20.

    The card's line reads $0.00 on Jan 19 and -$100.00 on Jan 20.  It was drawn
    on Jan 15, its paycheck's last day.
    """
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "100.00", date(2026, 1, 20))

    january = _month(seed_user, monkeypatch, 1, date(2026, 1, 5), card)

    assert _drawn(january, 20) == [("Groceries", Decimal("100.00"))]
    assert january.day_totals[20] == (_ZERO, Decimal("100.00"))
    assert _drawn(january, 15) == []
    assert _line(january, 19, 20) == [Decimal("0.00"), Decimal("-100.00")]


def test_a_row_dated_in_a_month_its_paycheck_does_not_touch_counts_there(
    seed_user, seed_periods, monkeypatch,
):
    """$50 bought Jan 31, its row in the Feb 13 paycheck: January's, not February's.

    No January paycheck holds the row, so selecting by paycheck alone left it
    out of January and drew it on Feb 13.  January: expenses $50.00 and net
    -$50.00, which is the line's fall, $0.00 to -$50.00.  February: $0.00.
    """
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[3], "50.00", date(2026, 1, 31))

    january = _month(seed_user, monkeypatch, 1, date(2026, 1, 5), card)
    february = _month(seed_user, monkeypatch, 2, date(2026, 1, 5), card)

    assert _drawn(january, 31) == [("Groceries", Decimal("50.00"))]
    assert (january.total_expenses, january.net) == (
        Decimal("50.00"), Decimal("-50.00"),
    )
    assert _line(january, 30, 31) == [Decimal("0.00"), Decimal("-50.00")]
    assert _drawn(february, 13) == []
    assert february.total_expenses == _ZERO


def test_a_marked_row_stays_on_its_date(seed_user, seed_periods, monkeypatch):
    """$800 bought Jan 14 in the Jan 16 paycheck, its money recorded Jan 20: drawn Jan 14.

    Ruling plan#4575: a marked row on a card stays on its own date.  The line
    moves on Jan 20, the day the money was recorded, so the chip and its step sit
    apart, which is finding N-58's gap on every account.  It was drawn on Jan 16.
    """
    card = _card(seed_user)
    add_txn(
        db.session, seed_user, seed_periods[1], "Groceries", Decimal("800.00"),
        status_enum=StatusEnum.DONE, settled_amount=Decimal("800.00"),
        due_date=date(2026, 1, 14), account=card, settled_on=date(2026, 1, 20),
    )
    db.session.commit()

    january = _month(seed_user, monkeypatch, 1, date(2026, 1, 21), card)

    assert _drawn(january, 14) == [("Groceries", Decimal("800.00"))]
    assert _drawn(january, 16) == []
    assert _line(january, 19, 20) == [Decimal("0.00"), Decimal("-800.00")]


def test_checking_draws_the_cards_row_on_its_date_and_its_own_row_on_its_paycheck(
    seed_user, seed_periods, monkeypatch,
):
    """Both bought Jan 14, rows in the Jan 16 paycheck: the card's drawn Jan 14, checking's Jan 16.

    Checking's calendar draws the Visa's $800 on Jan 14, the day bought (ruling
    plan#4576), counted in none of checking's figures (ruling plan#3526), and its
    own $200 on Jan 16, its paycheck's day, as before.  January's expenses are
    checking's $200.00.
    """
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[1], "800.00", date(2026, 1, 14))
    add_txn(
        db.session, seed_user, seed_periods[1], "Pharmacy", Decimal("200.00"),
        due_date=date(2026, 1, 14),
    )
    db.session.commit()

    january = _month(seed_user, monkeypatch, 1, date(2026, 1, 5))

    assert [(e.name, e.amount, e.other_accounts) for e in january.day_entries[14]] == [
        ("Groceries", Decimal("800.00"), (card,)),
    ]
    assert january.day_totals[14] == (_ZERO, _ZERO)
    assert _drawn(january, 16) == [("Pharmacy", Decimal("200.00"))]
    assert january.day_totals[16] == (_ZERO, Decimal("200.00"))
    assert january.total_expenses == Decimal("200.00")


def test_a_payment_into_the_card_is_drawn_on_its_date_before_and_after_a_true_up(
    seed_user, seed_periods, monkeypatch,
):
    """$300 sent to the Visa dated Jan 14 in the Jan 16 paycheck: drawn Jan 14 throughout.

    A payment into the card is dated by its own date, read everywhere (ruling
    plan#4823), so the card's calendar draws its side on Jan 14 whether or not a
    true-up holds it.  What the Jan 15 true-up changes is the day its money is
    held (ruling plan#2963): before it, read on Jan 15, ruling R-G lands it
    tomorrow, Jan 16, the gap finding N-58 names for every account; after it, Jan
    14, inside that true-up.  Until task plan#4588 the card dated it by its
    paycheck's day until a true-up held it, and the calendar drew it on Jan 16.
    """
    card = _card(seed_user)
    _one_off(seed_user, card, seed_periods[1], "300.00", date(2026, 1, 14))

    before = _month(seed_user, monkeypatch, 1, date(2026, 1, 15), card)
    _true_up(card, "0.00", date(2026, 1, 15))
    after = _month(seed_user, monkeypatch, 1, date(2026, 1, 15), card)

    assert [day for day, entries in before.day_entries.items() if entries] == [14]
    assert [day for day, entries in after.day_entries.items() if entries] == [14]
    assert after.day_totals[14] == (Decimal("300.00"), _ZERO)


def _put_on_the_card(seed_user, monkeypatch, period, amount, due_date, pressed):
    """A checking bill in *period* dated *due_date*, Credit pressed on the day *pressed*."""
    row = add_txn(
        db.session, seed_user, period, "Groceries", Decimal(amount), due_date=due_date,
    )
    db.session.commit()
    freeze_today(monkeypatch, pressed)
    transaction_service.mark_as_credit(row)
    db.session.commit()


def test_a_checking_bill_put_on_the_card_is_drawn_on_the_day_the_card_owes_it(
    seed_user, seed_periods, monkeypatch,
):
    """$800 dated Jan 14 on checking in the Jan 16 paycheck, Credit pressed Jan 16: drawn Jan 14.

    On both calendars (ruling plan#4576, the day bought).  The Visa's line reads
    $0.00 on Jan 13 and 0 - 800 = -$800.00 on Jan 14; checking counts it in no
    figure.  Asked of checking, the account the row is filed on, it was drawn
    on Jan 16 on both.
    """
    card = _card(seed_user)
    _put_on_the_card(
        seed_user, monkeypatch, seed_periods[1], "800.00", date(2026, 1, 14),
        date(2026, 1, 16),
    )

    on_checking = _month(seed_user, monkeypatch, 1, date(2026, 1, 16))
    on_the_card = _month(seed_user, monkeypatch, 1, date(2026, 1, 16), card)

    for january in (on_checking, on_the_card):
        assert _drawn(january, 14) == [("Groceries", Decimal("800.00"))]
        assert _drawn(january, 16) == []
    assert on_checking.total_expenses == _ZERO
    assert on_the_card.day_totals[14] == (_ZERO, Decimal("800.00"))
    assert _line(on_the_card, 13, 14) == [Decimal("0.00"), Decimal("-800.00")]


def test_a_checking_bill_put_on_the_card_counts_in_the_month_the_card_owes_it(
    seed_user, seed_periods, monkeypatch,
):
    """$50 dated Jan 31 in the Feb 13 paycheck, Credit pressed Feb 13: January's, not February's.

    The Visa's January falls 0 - 50 = -$50.00 and February spends $0.00.  It
    was drawn, and counted, on Feb 13.
    """
    card = _card(seed_user)
    _put_on_the_card(
        seed_user, monkeypatch, seed_periods[3], "50.00", date(2026, 1, 31),
        date(2026, 2, 13),
    )

    january = _month(seed_user, monkeypatch, 1, date(2026, 2, 13), card)
    february = _month(seed_user, monkeypatch, 2, date(2026, 2, 13), card)

    assert _drawn(january, 31) == [("Groceries", Decimal("50.00"))]
    assert (january.total_expenses, january.net) == (
        Decimal("50.00"), Decimal("-50.00"),
    )
    assert _line(january, 30, 31) == [Decimal("0.00"), Decimal("-50.00")]
    assert _drawn(february, 13) == []
    assert february.total_expenses == _ZERO
