"""Everything a balance is made of, by item: :func:`app.services.balance_at.itemized_steps`.

step#7101's task#7881.  Shekel writes down what it showed for each paycheck ahead, and later says
what made the difference, so a balance has to say what it is made of.  Each case lists every
step of an account by hand: the day the balance takes it in, what it moves, and which item it
is of or that no item holds it.  :func:`_steps` also adds them up against the balance the app
shows, for every saved paycheck.

**The schedule**, ``seed_periods``: ten biweekly paychecks from 2026-01-02, the last ending
2026-05-21.  Every figure is invented.
"""

from datetime import date
from decimal import Decimal

from app.enums import CardPaymentModeEnum, ItemlessMoneyEnum, StatusEnum
from app.extensions import db
from app.services.balance_at import BalanceContext, cash_balance_map, itemized_steps
from app.services.cash_ledger import account_opening_fact
from app.services.unpaid_item import key_of
from tests._card_charges import groceries_envelope, visa_at_29_owing_800
from tests._card_payments import one_off_payment, worked_out_payment
from tests._card_terms import visa_earning_cash_back
from tests._empty import EMPTY_LIST
from tests._events import bought
from tests._mixed_card import card_with_each_kind
from tests._recurring_items import empty_savings
from tests._test_helpers import add_txn, freeze_today
from tests._typed_balances import say_checking_holds

_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_LAST_SAVED_DAY = date(2026, 5, 21)

_OPENING = ItemlessMoneyEnum.OPENING
_TYPED = ItemlessMoneyEnum.TYPED_BALANCE


def _dollars(amount):
    """*amount* as money."""
    return Decimal(amount)


def _steps(account, as_of, through=_LAST_SAVED_DAY):
    """The account's steps after its opening, as ``(day, net, of)`` in day order.

    Adds them all up first, the opening with them, against the balance the app shows for
    each saved paycheck.
    """
    db.session.commit()
    ctx = BalanceContext.build(account.user_id, as_of=as_of)
    made_of = itemized_steps(account, ctx)
    shown = cash_balance_map(account, ctx)

    assert made_of.through == through
    assert len(shown) == 10
    for period in ctx.reported_periods():
        assert sum(
            (step.net for step in made_of.steps if step.day <= period.end_date),
            _dollars("0.00"),
        ) == shown[period.period_id], period.end_date
    assert made_of.steps[0].of is _OPENING
    return [tuple(step) for step in made_of.steps[1:]]


def _by_day_and_size(steps):
    """*steps* in day order, the larger amount out first within a day."""
    return sorted(steps, key=lambda step: (step[0], step[1]))


class TestOnChecking:
    """Each amount on the day the balance takes it in, its item, and how far they reach."""

    def test_what_moved_and_what_is_planned(self, monkeypatch, seed_user, seed_periods):
        """Read Jan 20: rent went, electricity is overdue, groceries are half spent.

        Rent, $700.00, left Jan 6.  Of $100.00 for groceries, $30.00 left Jan 17 and $20.00 was
        bought Jan 18 and has not left; the other $50.00 is still to spend.  Electricity, $90.00
        due Jan 12, is not paid.  What has not left lands tomorrow, Jan 21, at the earliest.
        $200.00 goes to savings Feb 10.  So 1,000.00 - 700.00 - 30.00 is held on Jan 20, and all
        three amounts of the groceries are of one item.
        """
        freeze_today(monkeypatch, _JAN_20)
        checking = seed_user["account"]
        rent = add_txn(
            db.session, seed_user, seed_periods[0], "Rent", "700.00",
            status_enum=StatusEnum.DONE, due_date=_JAN_5, settled_on=date(2026, 1, 6),
        )
        electricity = add_txn(
            db.session, seed_user, seed_periods[0], "Electricity", "90.00",
            due_date=date(2026, 1, 12),
        )
        groceries = groceries_envelope(seed_user, seed_periods[1], "100.00")
        bought(groceries, _dollars("30.00"), date(2026, 1, 16), bank_day=date(2026, 1, 17))
        bought(groceries, _dollars("20.00"), date(2026, 1, 18))
        savings = one_off_payment(
            seed_user, empty_savings(seed_user), seed_periods[2], "200.00", date(2026, 2, 10),
        )

        assert _by_day_and_size(_steps(checking, _JAN_20)) == [
            (date(2026, 1, 6), _dollars("-700.00"), key_of(rent)),
            (date(2026, 1, 17), _dollars("-30.00"), key_of(groceries)),
            (_JAN_21, _dollars("-90.00"), key_of(electricity)),
            (_JAN_21, _dollars("-50.00"), key_of(groceries)),
            (_JAN_21, _dollars("-20.00"), key_of(groceries)),
            (date(2026, 2, 10), _dollars("-200.00"), key_of(savings)),
        ]

    def test_the_opening_is_what_it_held_before_its_records(self, seed_user, seed_periods):
        """$1,000.00 on the day its books opened, and nothing else."""
        del seed_periods
        checking = seed_user["account"]
        ctx = BalanceContext.build(checking.user_id, as_of=_JAN_20)

        made_of = itemized_steps(checking, ctx)

        assert [tuple(step) for step in made_of.steps] == [
            (account_opening_fact(checking.id).opened_on, _dollars("1000.00"), _OPENING),
        ]

    def test_a_balance_typed_for_it_is_no_part_of_it(self, seed_user, seed_periods):
        """A balance typed for checking checks it and moves nothing (step#1226)."""
        del seed_periods
        checking = seed_user["account"]
        say_checking_holds(seed_user, "640.00", _JAN_10)

        assert _steps(checking, _JAN_20) == EMPTY_LIST

    def test_an_item_planned_at_nothing_is_a_step_of_nothing(self, seed_user, seed_periods):
        """Gifts, $0.00 on Feb 3: still there, so what it later costs is not called added."""
        gifts = add_txn(
            db.session, seed_user, seed_periods[2], "Gifts", "0.00", due_date=date(2026, 2, 3),
        )

        assert _steps(seed_user["account"], _JAN_20) == [
            (date(2026, 2, 3), _dollars("0.00"), key_of(gifts)),
        ]

    def test_both_sides_of_a_transfer_are_one_item(self, seed_user, seed_periods):
        """$200.00 to savings on Feb 10: out of checking, into savings, one key.

        So what one account gave the other cancels.  It is its item's only transfer and has no
        place in a line, so it is known by the two together: its item and its own row.
        """
        savings = empty_savings(seed_user)
        moved = one_off_payment(
            seed_user, savings, seed_periods[2], "200.00", date(2026, 2, 10),
        )

        out = _steps(seed_user["account"], _JAN_20)
        into = _steps(savings, _JAN_20)

        assert out == [(date(2026, 2, 10), _dollars("-200.00"), key_of(moved))]
        assert into[-1] == (date(2026, 2, 10), _dollars("200.00"), key_of(moved))
        assert (key_of(moved).definition_id, key_of(moved).record_id) == (
            moved.transfer_template_id, moved.id,
        )

    def test_read_after_the_last_saved_paycheck_they_reach_the_day_read(
        self, seed_user, seed_periods,
    ):
        """Read Jun 1, eleven days after the saved paychecks end: through Jun 1."""
        del seed_periods
        jun_1 = date(2026, 6, 1)

        assert _steps(seed_user["account"], jun_1, through=jun_1) == EMPTY_LIST


class TestOnACard:
    """What a card counts beside its records, each step saying what it is."""

    def test_its_bills_swipes_payments_and_typed_balances(self, seed_user, seed_periods):
        """The card of ``test_a_cards_books.py``, read Jan 25, and a payoff each payday.

        $800.00 of groceries on it Jan 3; $60.00 swiped Jan 5 under an envelope planned on
        checking, which is that envelope's; $600.00 typed Jan 10, over 800.00 the records say
        without the swipe, so +$200.00 that no item holds; and Jan 2's $0.00, over nothing.  The
        $200.00 payment is not marked paid, so it lands tomorrow, Jan 26.  The card then owes
        800 + 60 - 200 - 200 = $460.00.  The payoff of Jan 2 and of Jan 16, overdue, land
        tomorrow too and find 660.00 - 200.00 to pay; the rest pay nothing.
        """
        card, bill, extra, envelope = card_with_each_kind(seed_user, seed_periods[0])
        payoff = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        jan_26 = date(2026, 1, 26)

        steps = _steps(card, date(2026, 1, 25))

        assert [step for step in steps if step[0] < jan_26] == [
            (_JAN_2, _dollars("0.00"), _TYPED),
            (_JAN_3, _dollars("-800.00"), key_of(bill)),
            (_JAN_5, _dollars("-60.00"), key_of(envelope)),
            (_JAN_10, _dollars("200.00"), _TYPED),
        ]
        assert (jan_26, _dollars("200.00"), key_of(extra)) in steps
        paid_off = [
            step for step in steps[4:] if step[2].definition_id == payoff.id
        ]
        assert len(paid_off) == len(steps) - 5 == 10
        assert sum((net for _day, net, _of in paid_off), _dollars("0.00")) == _dollars("460.00")

    def test_cash_back_it_redeems_by_itself_is_no_items(self, seed_user, seed_periods):
        """$1,100.00 bought Feb 10 earns 2%, $22.00, over $3.00 held: $25.00 back on Feb 11."""
        card = visa_earning_cash_back(seed_user)
        insurance = add_txn(
            db.session, seed_user, seed_periods[2], "Insurance", "1100.00",
            due_date=date(2026, 2, 10), account=card,
        )

        steps = [step for step in _steps(card, date(2026, 2, 5)) if step[2] is not _TYPED]

        assert steps == [
            (date(2026, 2, 10), _dollars("-1100.00"), key_of(insurance)),
            (date(2026, 2, 11), _dollars("25.00"), ItemlessMoneyEnum.CASH_BACK),
        ]

    def test_interest_worked_out_for_a_close_is_no_items(self, seed_user, seed_periods):
        """$800.00 at 29% and nothing paid: Jan 5's statement is missed, so each close charges.

        By the growth table of ``test_card_interest_for_a_cycle.py``, on all that is owed:
        31 days to Feb 5, 800.00 x 0.024925941 = 19.940753; 28 to Mar 5,
        819.94 x 0.022486844 = 18.437863; 31 to Apr 5, 838.38 x 0.024925941 = 20.897410; and
        30 to May 5, 859.28 x 0.024112263 = 20.719185.
        """
        card = visa_at_29_owing_800(seed_user, seed_periods)

        charged = [
            step for step in _steps(card, date(2026, 2, 6))
            if step[2] is ItemlessMoneyEnum.CARD_INTEREST
        ]

        assert [(day, net) for day, net, _of in charged] == [
            (date(2026, 2, 5), _dollars("-19.94")),
            (date(2026, 3, 5), _dollars("-18.44")),
            (date(2026, 4, 5), _dollars("-20.90")),
            (date(2026, 5, 5), _dollars("-20.72")),
        ]
