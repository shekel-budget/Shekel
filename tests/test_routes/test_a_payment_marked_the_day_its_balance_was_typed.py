"""
Shekel Budget App -- a payment marked paid on the day the card's balance was typed stays paid

Plan step **credit_card:CC-6**, its task#5093.  A balance typed for the card closes its
own day, so the dates alone put a payment sent after it, that same day, inside it: the card
went on owing the money and the next payment asked for it again.  The payment now names the
last balance it is not in.

**The one example.**  Checking opens at $1,000.00.  $800.00 is bought on the card Jan 3 and
its payoff repeats each payday: Jan 16, Jan 30.  On Jan 17 the card's website says $800.00 and
that is typed.  Then the Jan 16 payoff is marked paid.  By hand: checking 1,000 - 800 =
$200.00, the card owes 800 - 800 = $0.00, and Jan 30's payoff asks $0.00, so checking still
reads $200.00 on Jan 30.

**The failing control**, measured on card/1033 at ec79f09ef, for every case but those that say
otherwise: the card owes $800.00, Jan 30 asks $800.00, and checking reads 200 - 800 = -$600.00.

Every press goes through the route the app's own button posts to, but one made on another day
than the sign-in's, which a moved clock would refuse: that asks the service the route asks.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_service
from app.services.balance_at import (
    BalanceContext,
    card_books,
    cash_balance_at,
    cash_outstanding_difference,
    records_balance_at,
)
from app.services.transfer_service import SideDay
from tests._events import events_of, shown
from tests._test_helpers import an_entered_day, create_account_via_service, typed
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import _not_yet_in, _said
from tests.test_routes.test_card_repeating_row_moved import _reads, _row_of, _save
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _payoff,
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _one_off, _price, _spend
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _sides,
    _statement,
    _tick,
)

_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_24 = date(2026, 1, 24)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)

_ZERO = Decimal("0.00")
_CLEARED = (Decimal("200.00"), _ZERO, _ZERO)
_STILL_OWED = (Decimal("-600.00"), Decimal("800.00"), Decimal("800.00"))


@pytest.fixture(name="on_jan_17", autouse=True)
def _on_jan_17():
    """Today is Jan 17, the day the balance is typed, from before the client signs in."""
    with _held_at(_JAN_17):
        yield


@pytest.fixture(name="client")
def _client(on_jan_17, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *on_jan_17* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 3, inside the statement due Jan 27."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, card):
    """The module's payoff definition, a payment each payday."""
    return _payoff(seed_user, card)


def _status(member):
    """*member*'s id as the Status menu posts it."""
    return str(ref_cache.status_id(member))


def _paid(client, transfer):
    """Press Paid on *transfer*, as the grid's button does."""
    response = client.post(f"/transfers/instance/{transfer.id}/mark-done", data={})
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(transfer)


def _paid_on(day, transfer):
    """Press Paid on *transfer* on *day*, a day the client's sign-in does not reach."""
    with _held_at(day):
        transfer_service.settle_transfer(transfer.id, transfer.user_id)
        db.session.commit()
        db.session.refresh(transfer)


def _saved(client, transfer, **typed):
    """Save *transfer*'s popover with *typed* over what it renders."""
    response = _save(client, transfer, **typed)
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(transfer)


def _ends_at(seed_user, card, payoff, *, as_of=_JAN_17):
    """``(checking on Jan 30, what the card owes *as_of*, what Jan 30's payoff asks)``."""
    db.session.expire_all()
    checking, _ = _balances(seed_user, card, as_of, _JAN_30)
    _, held = _balances(seed_user, card, as_of, as_of)
    return checking, -held, _reads(_row_of(payoff, _JAN_30), as_of)


def _balance_typed(card, owed, on=_JAN_17):
    """Type *owed* for *card* on *on*, and return the stored balance's id."""
    _true_up(card, owed, on)
    return cash_ledger.governing_anchor(card.id).anchor_id


def _type_its_day(transfer, account_id, day):
    """Type *day* in *transfer*'s box for its side on *account_id*, and save."""
    transfer_service.update_transfer(
        transfer.id, transfer.user_id, side_days=(SideDay(account_id, an_entered_day(day)),),
    )
    db.session.commit()


def _marked(client, card, payoff):
    """The example: $800.00 typed Jan 17, then the payoff pressed Paid.

    Returns:
        ``(the Jan 16 transfer, the balance's id)``.
    """
    row = _row_of(payoff, _JAN_16)
    balance = _balance_typed(card, "800.00")
    _paid(client, row)
    return row, balance


class TestThePayoffStaysPaid:
    """Marked on the balance's own day, it comes off that balance."""

    def test_the_card_owes_nothing_and_the_next_payoff_asks_nothing(
        self, client, seed_user, card, payoff,
    ):
        """The example, and the day each side counts it from: Jan 17, the day it was marked."""
        row, balance = _marked(client, card, payoff)

        assert _ends_at(seed_user, card, payoff) == _CLEARED
        assert _not_yet_in(row, card) == balance
        assert {day for day, *_ in _sides(row).values()} == {_JAN_17}

    def test_marked_the_next_day_it_reads_the_same(self, seed_user, card, payoff):
        """Paid on Jan 18 (the control too): $200.00, $0.00, $0.00, counted from Jan 18."""
        row = _row_of(payoff, _JAN_16)
        _balance_typed(card, "800.00")
        _paid_on(_JAN_18, row)
        with _held_at(_JAN_18):
            assert _ends_at(seed_user, card, payoff, as_of=_JAN_18) == _CLEARED
        assert _sides(row)[card.id][0] == _JAN_18

    def test_a_balance_typed_before_its_date_needs_no_name(
        self, client, seed_user, card, payoff,
    ):
        """$800.00 typed Jan 10: the dates say it, and the card keeps Jan 16 (ruling#4906)."""
        row = _row_of(payoff, _JAN_16)
        _true_up(card, "800.00", _JAN_10)
        _paid(client, row)

        assert _not_yet_in(row, card) is None
        assert _ends_at(seed_user, card, payoff) == _CLEARED
        assert _sides(row)[card.id][0] == _JAN_16

    def test_the_ledger_books_what_the_card_reads(self, client, seed_user, card, payoff):
        """Records, corrections and all, the card's books end Jan 17 at $0.00."""
        _marked(client, card, payoff)
        db.session.expire_all()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_17)
        books = card_books(card, ctx)
        walk = cash_ledger.walk_cash_ledger(card, seed_user["scenario"].id)

        steps = [
            *((item.day, item.net) for item in books.on_their_dates),
            *cash_ledger.dated_deltas(walk),
            *((c.observed_on.civil, c.delta) for c in books.corrections),
        ]
        for day, owed in ((_JAN_16, "800.00"), (_JAN_17, "0.00")):
            held = walk.opening.opening_equity + sum(
                (net for on, net in steps if on <= day), _ZERO,
            )
            assert held == cash_balance_at(card, ctx, day) == -Decimal(owed), day


class TestALaterChangeKeepsIt:
    """The balance it came after is written once, so no later save puts it back in."""

    @pytest.mark.parametrize("figure", ["790.00", "810.00"])
    def test_a_corrected_amount(self, client, seed_user, card, payoff, figure):
        """$790.00 typed after: owes 800 - 790 = $10.00.  $810.00: $10.00 in credit.

        Checking on Jan 30: 1,000 - 790 - 10 = $200.00; 1,000 - 810 = $190.00.  The control
        read $800.00 owed for both, the correction alone undoing a payment marked Jan 18.
        """
        row, balance = _marked(client, card, payoff)
        _saved(client, row, settled_amount=figure)

        owed = {"790.00": Decimal("10.00"), "810.00": Decimal("-10.00")}[figure]
        assert _ends_at(seed_user, card, payoff) == (
            min(_CLEARED[0], _CLEARED[0] + owed), owed, max(owed, _ZERO),
        )
        assert _not_yet_in(row, card) == balance

    def test_undone_and_paid_again(self, client, seed_user, card, payoff):
        """$790.00 typed, back to Projected, Paid again: the $800.00 asked, nothing owed.

        In between the payoff is worked out again: $800.00 asked, $800.00 owed.
        The $790.00 went with the undo (step#6229, ruling#2030), so Paid books
        what the payoff asks: 800 - 800 = $0.00, and checking 1,000 - 800 =
        $200.00.  Until then it booked $790.00 again and left $10.00 owed.
        """
        row, balance = _marked(client, card, payoff)
        _saved(client, row, settled_amount="790.00")
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        assert _ends_at(seed_user, card, payoff) == (
            Decimal("200.00"), Decimal("800.00"), _ZERO,
        )
        assert _reads(row, _JAN_17) == Decimal("800.00")

        _paid(client, row)
        assert _ends_at(seed_user, card, payoff) == _CLEARED
        assert _not_yet_in(row, card) == balance

    def test_reverted_and_typed_over_the_plan_reads_it_too(
        self, client, seed_user, card, payoff,
    ):
        """Back to Projected and $500.00 typed over it: $300.00 left, marked or not.

        Unmarked it leaves tomorrow, so the card owes $800.00 today and 800 - 500 = $300.00
        by Jan 30, which its payoff asks: checking 1,000 - 500 - 300 = $200.00.
        """
        row, _ = _marked(client, card, payoff)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        _saved(client, row, amount="500.00")
        assert _ends_at(seed_user, card, payoff) == (
            Decimal("200.00"), Decimal("800.00"), Decimal("300.00"),
        )
        _paid(client, row)
        assert _ends_at(seed_user, card, payoff) == (
            Decimal("200.00"), Decimal("300.00"), Decimal("300.00"),
        )

    def test_unmarked_no_later_balance_holds_it(self, client, seed_user, card, payoff):
        """The same row, still unmarked, and $300.00 typed Jan 24: the $500.00 is still to come.

        Nothing says the $300.00 holds it (ruling#6516), so the card reads $800.00 to Jan
        23 and $300.00 on Jan 24, and the $500.00 leaves tomorrow: Jan 30 asks nothing, as
        300 - 500 is below zero, and checking reads 1,000 - 500 = $500.00.  The save that
        types the $300.00 asks.
        """
        row, _ = _marked(client, card, payoff)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        _saved(client, row, amount="500.00")
        with _held_at(_JAN_24):
            _true_up(card, "300.00", _JAN_24)
            assert _ends_at(seed_user, card, payoff, as_of=_JAN_24) == (
                Decimal("500.00"), Decimal("300.00"), _ZERO,
            )
            days = [
                -_balances(seed_user, card, _JAN_24, day)[1]
                for day in (_JAN_16, _JAN_17, _JAN_20)
            ]
        assert days == [Decimal("800.00")] * 3

    def test_marked_after_that_later_balance_it_stays_in_it(
        self, client, seed_user, card, payoff,
    ):
        """$500.00 over the unpaid row, $300.00 typed Jan 24, Paid Jan 27: still $300.00 owed.

        Marking it moves nothing on the card (task#5129), so it counts from Jan 17, the
        day it did unmarked.  Checking: 1,000 - 500 - 300 = $200.00 on Jan 30.  The control,
        measured at 1acc8d187, dated it Jan 27: 300 - 500 = -$200.00 owed, and Jan 30 asked
        $0.00, so checking read $500.00.
        """
        row, _ = _marked(client, card, payoff)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        _saved(client, row, amount="500.00")
        with _held_at(_JAN_24):
            _true_up(card, "300.00", _JAN_24)
        _paid_on(_JAN_27, row)

        with _held_at(_JAN_27):
            assert _ends_at(seed_user, card, payoff, as_of=_JAN_27) == (
                Decimal("200.00"), Decimal("300.00"), Decimal("300.00"),
            )
        assert _sides(row)[card.id][0] == _JAN_17

    def test_a_balance_typed_since_for_an_earlier_day_holds_it_at_once(
        self, client, seed_user, card, payoff,
    ):
        """finding#6793: $300.00 sent after the $800.00, Paid Jan 20, then $500.00 typed for Jan 19.

        800 - 300 = $500.00, so the $500.00 has the payment and the card owes it: Jan 30 asks
        $500.00, and checking ends 1,000 - 300 - 500 = $200.00.  The control stored the day
        worked out at the press, Jan 20, so the $300.00 came off the $500.00 as well, and the
        card owed $200.00 until the payment was saved again.
        """
        row, balance = _row_of(payoff, _JAN_16), _balance_typed(card, "800.00")
        _saved(client, row, amount="300.00", balance_answer=_said(balance, False))
        _paid_on(_JAN_20, row)
        with _held_at(_JAN_20):
            assert _sides(row)[card.id][0] == _JAN_20
            _balance_typed(card, "500.00", on=_JAN_19)
            assert _ends_at(seed_user, card, payoff, as_of=_JAN_20) == (
                Decimal("200.00"), Decimal("500.00"), Decimal("500.00"),
            )
        assert _sides(row)[card.id][0] == _JAN_17

    @pytest.mark.parametrize("figure, left", [
        ("300.00", (Decimal("200.00"), Decimal("500.00"), Decimal("500.00"))),
        (None, (Decimal("500.00"), _ZERO, _ZERO)),
    ])
    def test_set_back_and_paid_again_after_a_later_balance(
        self, client, seed_user, card, payoff, figure, left,
    ):
        """Paid $300.00, $500.00 typed Jan 24, set back and Paid again Jan 27.

        The $300.00 typed again: the $500.00 already held it, so $500.00 is owed
        and checking ends 1,000 - 300 - 500 = $200.00 on Jan 30.  (The control,
        measured at 1acc8d187: $200.00 owed, and checking $500.00.)

        Nothing typed: the $300.00 went with the undo (step#6229, ruling#2030),
        so Paid books the $500.00 the payoff asks on Jan 27, sent after the
        balance it was worked out from (ruling#4906).  500 - 500 = $0.00 owed,
        and checking ends 1,000 - 500 = $500.00.  Until then Paid booked the
        $300.00 again with nothing typed.
        """
        row, _ = _marked(client, card, payoff)
        _saved(client, row, settled_amount="300.00")
        with _held_at(_JAN_24):
            _true_up(card, "500.00", _JAN_24)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        assert _reads(row, _JAN_27) == Decimal("500.00")
        with _held_at(_JAN_27):
            transfer_service.settle_transfer(
                row.id, row.user_id,
                submitted=None if figure is None else typed(Decimal(figure)),
            )
            db.session.commit()
            db.session.refresh(row)
            assert _ends_at(seed_user, card, payoff, as_of=_JAN_27) == left

    @pytest.mark.parametrize("days", [(_JAN_16, _JAN_17), (_JAN_19, _JAN_19)])
    def test_a_bank_line_on_checking(self, client, seed_user, card, payoff, days):
        """Checking's bank shows Jan 16 or Jan 19: still $0.00, never before the balance's day."""
        bank_day, counted = days
        row, balance = _marked(client, card, payoff)
        with _held_at(_JAN_20):
            shown(row, Decimal("-800.00"), bank_day, account=seed_user["account"])
            db.session.commit()
            assert _ends_at(seed_user, card, payoff, as_of=_JAN_20) == _CLEARED
        db.session.refresh(row)
        assert _not_yet_in(row, card) == balance
        assert _sides(row)[card.id][0] == counted

    def test_a_day_typed_before_the_balance_puts_it_inside(
        self, client, seed_user, card, payoff,
    ):
        """He types that the money left Jan 16: the Jan 17 balance held it (ruling#6700).

        The card owes the $800.00 he typed and Jan 30 asks it, as for any payment made
        before a balance was typed.
        """
        row, _ = _marked(client, card, payoff)
        _type_its_day(row, row.from_account_id, _JAN_16)
        db.session.refresh(row)

        assert _not_yet_in(row, card) is None
        assert _ends_at(seed_user, card, payoff) == _STILL_OWED

    def test_closed_at_zero_it_names_none(self, client, seed_user, card, payoff):
        """$0.00 typed: nothing moved, so nothing came after the balance; $800.00 is owed."""
        row, _ = _marked(client, card, payoff)
        _saved(client, row, settled_amount="0.00")

        assert (events_of(row), row.after_balance_id) == ((), None)
        assert _ends_at(seed_user, card, payoff) == (
            Decimal("200.00"), Decimal("800.00"), Decimal("800.00"),
        )


class TestThePlanSaysWhichPaymentsComeAfter:
    """What was planned past the paycheck after the balance's comes off it."""

    def test_a_one_time_payment_sent_early(self, client, seed_user, seed_periods, card):
        """$200.00 dated Feb 13, paid Jan 17 after the balance: owes 800 - 200 = $600.00.

        The control read $800.00 owed.  One planned nearer is asked about (step#6682,
        ``test_a_payment_sent_early_asks``).
        """
        extra = _one_off(seed_user, card, seed_periods[3], "200.00", _FEB_13)
        balance = _balance_typed(card, "800.00")
        _paid(client, extra)

        checking, held = _balances(seed_user, card, _JAN_17, _JAN_17)
        assert (checking, -held) == (Decimal("800.00"), Decimal("600.00"))
        assert _not_yet_in(extra, card) == balance

    def test_one_dated_the_balances_day_is_inside_it(
        self, seed_user, seed_periods, card,
    ):
        """$200.00 dated Jan 17, matched to checking's line and in it: that day's $800.00.

        The match asks (``test_a_match_asks_about_a_payment.py``), as Paid pressed does
        (``test_an_unpaid_payment_asks_before_paid.py``).
        """
        extra = _one_off(seed_user, card, seed_periods[1], "200.00", _JAN_17)
        _true_up(card, "800.00", _JAN_17)
        shown(
            extra, Decimal("-200.00"), _JAN_17, account=seed_user["account"], already_in=True,
        )
        db.session.commit()

        checking, held = _balances(seed_user, card, _JAN_17, _JAN_17)
        assert (checking, -held) == (Decimal("800.00"), Decimal("800.00"))
        assert _not_yet_in(extra, card) is None

    @pytest.mark.parametrize("day,owes,next_asks", [
        (_JAN_20, _ZERO, _ZERO),
        (_JAN_27, Decimal("800.00"), Decimal("800.00")),
    ])
    def test_a_payment_on_the_due_date(self, seed_user, card, day, owes, next_asks):
        """Due Jan 27, the balance typed as it is paid: early it comes off, on the date not.

        Paid Jan 20 the plan had it a week ahead: $0.00 owed and Feb 27 asks $0.00, where the
        control read $800.00 for both.  Paid Jan 27 it keeps that date, which that day's
        balance closes (ruling#2889), as before.
        """
        due = _scheduled(seed_user, card)
        row = _row_of(due, _JAN_27)
        with _held_at(day):
            _true_up(card, "800.00", day)
        _paid_on(day, row)
        with _held_at(day):
            db.session.expire_all()
            assert -_balances(seed_user, card, day, day)[1] == owes
            assert _price(due, _FEB_27, day) == next_asks

    @pytest.mark.parametrize("on", [_JAN_16, _JAN_17])
    def test_a_tick_on_the_cards_own_list_names_none(self, seed_user, card, payoff, on):
        """The card's balance showed it and he ticks it there: it is inside (ruling#3046).

        Typed for Jan 16 too, the payment's own date, which the tick records.
        """
        row = _row_of(payoff, _JAN_16)
        _true_up(card, "800.00", on)
        assert _tick(_statement(seed_user, card), transfers={row.id}) == 1
        db.session.refresh(row)

        assert _not_yet_in(row, card) is None
        assert _ends_at(seed_user, card, payoff) == _STILL_OWED

    def test_the_cards_own_bank_line_names_it(self, seed_user, card, payoff):
        """Unmarked, matched to the card's Jan 17 line: posted that day, after the balance.

        The plan had the $800.00 still to leave, and a line dated the balance's own day does
        not say otherwise, so it comes off as it does by Paid.
        """
        row = _row_of(payoff, _JAN_16)
        balance = _balance_typed(card, "800.00")
        shown(row, Decimal("800.00"), _JAN_17, account=card)
        db.session.commit()
        db.session.refresh(row)

        assert _not_yet_in(row, card) == balance
        assert _ends_at(seed_user, card, payoff) == _CLEARED


class TestTheNextBalanceHoldsIt:
    """Only a balance typed after it was marked can hold it."""

    @pytest.mark.parametrize("on", [_JAN_17, _JAN_24])
    def test_typed_at_nothing_owed_it_agrees(self, client, seed_user, card, payoff, on):
        """$0.00 typed the same day or Jan 24: $0.00 owed, and the records agree."""
        _marked(client, card, payoff)
        with _held_at(on):
            ctx = BalanceContext.build(seed_user["user"].id, as_of=on)
            records = records_balance_at(card, ctx, on)
            assert (records.balance, records.on_top) == (_ZERO, _ZERO)

            _true_up(card, "0.00", on)
            assert _ends_at(seed_user, card, payoff, as_of=on) == _CLEARED

    def test_the_difference_card_says_what_it_leaves_out(
        self, client, seed_user, card, payoff,
    ):
        """$800.00 typed over $800.00 of records: no difference, and $800.00 paid since.

        The control read the books at $0.00 and $800.00 unexplained.
        """
        _marked(client, card, payoff)
        db.session.expire_all()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_17)
        read = cash_outstanding_difference(card, ctx)

        assert (read.books, read.on_top, read.paid_since, read.amount) == (
            Decimal("-800.00"), _ZERO, Decimal("800.00"), _ZERO,
        )
        assert read.leaves_payments_out and not read.leaves_purchases_out
        page = client.get(f"/accounts/{card.id}/outstanding-difference")
        assert page.status_code == 200
        words = " ".join(page.get_data(as_text=True).split())
        assert (
            "Leaves out $800.00 paid to the card after you recorded that balance. "
            "It comes off what the card owes."
        ) in words


class TestTheBalanceNamedIsTheCardsOwn:
    """The database holds the name to the account the payment goes into."""

    def test_a_payment_moved_to_another_card_lets_go_of_it(
        self, client, seed_user, card, payoff,
    ):
        """Back to Projected and moved to a second card: the first card's balance is dropped."""
        row, _ = _marked(client, card, payoff)
        _saved(client, row, status_id=_status(StatusEnum.PROJECTED))
        second = create_account_via_service(
            seed_user, db.session, "Credit Card", "Second", _ZERO, _JAN_3,
        )
        transfer_service.update_transfer(
            row.id, row.user_id, to_account_id=second.id,
        )
        db.session.commit()

        db.session.refresh(row)
        assert (row.to_account_id, row.after_balance_id) == (second.id, None)

    def test_another_accounts_balance_is_refused(self, seed_user, card, payoff):
        """Checking's balance named by a payment into the card: the key refuses it."""
        row = _row_of(payoff, _JAN_16)
        checking = db.session.query(AccountAnchorHistory.id).filter_by(
            account_id=seed_user["account"].id,
        ).first()
        with pytest.raises(db.exc.IntegrityError, match="fk_transfers_after_balance"):
            db.session.query(Transfer).filter_by(id=row.id).update(
                {"after_balance_id": checking.id},
            )
        db.session.rollback()
        assert card.id != seed_user["account"].id
