"""The one reader of money that moved: how much, on which account, on which day, for what.

:mod:`app.services.money_moved` is read here against money made through the app's own doors
(:mod:`tests._events`), and every figure and day it answers is compared with a literal.

One paycheck holds everything, its first day being day 0:

* **Groceries**, an envelope on checking, holds three purchases: Kroger, $40.25, made on day 2
  and taken by the bank on day 3; a $7.10 refund made on day 4 that the bank has not shown;
  and Target, $30.00, made on day 2 on the Visa, which has not shown it either.
* **Electric**, $120.00, was paid from checking on day 3.
* **Paycheck**, $2,572.78, reached checking on day 4.
* **A $500.00 transfer** to Savings was sent on day 2; checking's bank line shows it on day 4
  and Savings' on day 5.

Electric is recorded after the paycheck, whose day is later, so the order recorded is not the
bank's.
"""

from collections import defaultdict, namedtuple
from datetime import timezone
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import entry_service, transaction_service
from app.services.money_moved import (
    DayKnown,
    HappenedDay,
    NamedLine,
    by_account,
    days_typed,
    explained,
    holds_money,
    lines_explaining_money_on,
    matches_of,
    may_count_in,
    moved_for_owner,
    moved_on,
    on_its_way,
    other_sides_explained,
    payment_of,
    purchases_of,
    recorded_for,
    recorded_load,
    recorded_on,
    rows_moving_money_on,
    share_of,
    share_owned_by,
    shares_of,
    spent_on,
)
from app.services.pay_calendar import calendar_for
from app.services.settle_day import SettleDay
from app.services.transfer_legs import TransferLeg, parent_of, transfer_sides
from app.utils.dates import display_today
from tests._cards import add_card
from tests import _events as events
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import (
    bought,
    in_balance,
    match_on,
    matched,
    paid,
    paid_in_part,
    reopened,
    transferred,
    undone_by,
)
from tests._filed_lines import filed_by
from tests._ledger_rows import an_assertion
from tests._plans import a_plan, day_of, savings_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    a_later_period,
    an_entered_day,
    capture_sql_statements,
    create_transfer,
    leftover_answer_for,
    one_off_row_of,
)


World = namedtuple("World", "checking card savings groceries electric paycheck transfer")


def _line(seed_user, account, amount, posted_on):
    """A bank line of *account*'s."""
    return a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount, posted_on=posted_on,
    )


@pytest.fixture(name="world")
def _world(seed_user):
    """The paycheck the module's docstring describes."""
    checking, card, savings = seed_user["account"], add_card(seed_user), savings_of(seed_user)
    groceries = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
    electric = a_plan(seed_user, "Electric", "120.00")
    paycheck = a_plan(seed_user, "Paycheck", "2572.78", is_income=True)
    transfer = create_transfer(
        seed_user, checking, savings, seed_user["bootstrap_period"], amount=Decimal("500.00"),
    )
    bought(
        groceries, Decimal("40.25"), day_of(seed_user, 2),
        bank_day=day_of(seed_user, 3), description="Kroger",
    )
    bought(groceries, Decimal("-7.10"), day_of(seed_user, 4), description="Kroger refund")
    bought(
        groceries, Decimal("30.00"), day_of(seed_user, 2), account=card, description="Target",
    )
    paid(paycheck, on=day_of(seed_user, 4))
    paid(electric, on=day_of(seed_user, 3))
    transferred(transfer, on=day_of(seed_user, 2))
    matched(_line(seed_user, checking, "-500.00", day_of(seed_user, 4)), transfer)
    matched(_line(seed_user, savings, "500.00", day_of(seed_user, 5)), transfer)
    db.session.commit()
    return World(checking, card, savings, groceries, electric, paycheck, transfer)


def _one(shares, name):
    """The share called *name*; fails where there is not exactly one."""
    (share,) = [share for share in shares if share.name == name]
    return share


def _read(shares):
    """What each share was called and what it moved its account by, in the order read."""
    return [(share.name, share.amount) for share in shares]


def _taken(share):
    """The day the bank took *share* and how it is known, as a door is told a day."""
    return SettleDay(share.side.bank_day.civil, share.side.bank_day.basis)


def _amounts(shares):
    """What each share moved its account by, smallest first."""
    return sorted(share.amount for share in shares)


class TestWhichMoney:
    """``moved_on`` is what the bank took through one account, ``on_its_way`` the rest."""

    def test_checking(self, world, seed_user):
        """In the bank's order: day 3's $40.25 and $120.00 out, day 4's paycheck and transfer.

        The refund is a purchase that comes back, so $7.10 is on its way IN.  The Visa's
        $30.00 is for a checking envelope and moves nothing on checking.
        """
        scenario_id = seed_user["scenario"].id

        moved = moved_on(world.checking.id, scenario_id)

        assert _read(moved)[:2] == [
            ("Kroger", Decimal("-40.25")), ("Electric", Decimal("-120.00")),
        ]
        assert _amounts(moved[2:]) == [Decimal("-500.00"), Decimal("2572.78")]
        assert [share.side.bank_day.civil for share in moved] == [
            day_of(seed_user, 3), day_of(seed_user, 3),
            day_of(seed_user, 4), day_of(seed_user, 4),
        ]
        assert _read(on_its_way(world.checking.id, scenario_id)) == [
            ("Kroger refund", Decimal("7.10")),
        ]

    def test_the_card(self, world, seed_user):
        """$30.00 of the checking envelope's spending is on the Visa, and only there."""
        scenario_id = seed_user["scenario"].id

        assert moved_on(world.card.id, scenario_id) == EMPTY_LIST
        (share,) = on_its_way(world.card.id, scenario_id)

        assert (share.name, share.amount, share.side.bank_day) == (
            "Target", Decimal("-30.00"), None,
        )
        assert share.plan is world.groceries
        assert (share.side.account_id, share.plan.account_id) == (
            world.card.id, world.checking.id,
        )

    def test_savings(self, world, seed_user):
        """The transfer's other side: $500.00 in, on the day Savings' own bank shows."""
        scenario_id = seed_user["scenario"].id

        (share,) = moved_on(world.savings.id, scenario_id)

        assert (share.amount, share.side.bank_day.civil) == (
            Decimal("500.00"), day_of(seed_user, 5),
        )
        assert share.plan.transfer is world.transfer
        assert on_its_way(world.savings.id, scenario_id) == EMPTY_LIST

    def test_every_account_of_the_owners_at_once(self, world, seed_user):
        """One load of the owner's money, filed by account, is each account's own list."""
        scenario_id = seed_user["scenario"].id

        shares = moved_for_owner(seed_user["user"].id, scenario_id)

        assert _amounts(shares) == [
            Decimal("-500.00"), Decimal("-120.00"), Decimal("-40.25"),
            Decimal("500.00"), Decimal("2572.78"),
        ]
        assert [share.side.id for share in shares] == sorted(
            share.side.id for share in shares
        )
        assert by_account(shares) == {
            world.checking.id: moved_on(world.checking.id, scenario_id),
            world.savings.id: moved_on(world.savings.id, scenario_id),
        }

    def test_only_the_scenarios_own(self, world, seed_user):
        """A what-if's spending is in no baseline read, taken or on its way, and the reverse."""
        what_if = Scenario(
            user_id=seed_user["user"].id, name="What if", is_baseline=False,
        )
        db.session.add(what_if)
        db.session.flush()
        period = seed_user["bootstrap_period"]
        envelope = one_off_row_of(
            period, name="What-if groceries", amount="200.00",
            user_id=seed_user["user"].id, account_id=world.checking.id,
            scenario_id=what_if.id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            is_envelope=True,
        )
        bought(envelope, Decimal("11.00"), day_of(seed_user, 1), bank_day=day_of(seed_user, 1))
        bought(envelope, Decimal("12.00"), day_of(seed_user, 1))
        sent = create_transfer(
            seed_user, world.checking, world.savings, period, amount=Decimal("13.00"),
            scenario=what_if,
        )
        transferred(sent, on=day_of(seed_user, 1))
        db.session.commit()
        baseline_id, owner_id = seed_user["scenario"].id, seed_user["user"].id

        assert _amounts(moved_on(world.checking.id, what_if.id)) == [
            Decimal("-13.00"), Decimal("-11.00"),
        ]
        assert _amounts(moved_for_owner(owner_id, what_if.id)) == [
            Decimal("-13.00"), Decimal("-11.00"), Decimal("13.00"),
        ]
        assert _amounts(on_its_way(world.checking.id, what_if.id)) == [Decimal("-12.00")]
        assert _amounts(moved_on(world.checking.id, baseline_id)) == [
            Decimal("-500.00"), Decimal("-120.00"), Decimal("-40.25"), Decimal("2572.78"),
        ]
        assert len(moved_for_owner(owner_id, baseline_id)) == 5
        assert _amounts(on_its_way(world.checking.id, baseline_id)) == [Decimal("7.10")]
        assert _amounts(recorded_on((world.checking.id,), what_if.id)) == [
            Decimal("-13.00"), Decimal("-12.00"), Decimal("-11.00"),
        ]
        assert _amounts(recorded_on((world.checking.id,), baseline_id)) == [
            Decimal("-500.00"), Decimal("-120.00"), Decimal("-40.25"),
            Decimal("7.10"), Decimal("2572.78"),
        ]

    def test_the_plans_with_money_on_an_account(self, world):
        """Groceries is a checking plan with money on both; Electric's is on checking alone.

        Asked of two accounts, the plans with money on either, each once.
        """
        def rows_on(*accounts):
            return sorted(
                row.name for row in db.session.query(Transaction).filter(
                    rows_moving_money_on(*(account.id for account in accounts)),
                )
            )

        assert rows_on(world.checking) == ["Electric", "Groceries", "Paycheck"]
        assert rows_on(world.card) == ["Groceries"]
        assert rows_on(world.savings) == EMPTY_LIST
        assert rows_on(world.checking, world.card) == ["Electric", "Groceries", "Paycheck"]
        assert rows_on(world.savings, world.card) == ["Groceries"]


class TestTheTwoDays:
    """The day it happened and the day the bank took it, each with how it is known."""

    def test_a_purchase_has_a_day_of_its_own(self, world, seed_user):
        """Kroger was bought on day 2 and reached the bank on day 3."""
        kroger = _one(moved_on(world.checking.id, seed_user["scenario"].id), "Kroger")

        assert kroger.is_purchase
        assert kroger.happened == HappenedDay(day_of(seed_user, 2), DayKnown.OWN)
        assert _taken(kroger) == an_entered_day(day_of(seed_user, 3))

    def test_a_purchase_on_its_way_has_that_day_alone(self, world, seed_user):
        """The refund came back on day 4, and the bank has not shown it."""
        (refund,) = on_its_way(world.checking.id, seed_user["scenario"].id)

        assert refund.is_purchase
        assert refund.happened == HappenedDay(day_of(seed_user, 4), DayKnown.OWN)
        assert refund.side.bank_day is None

    def test_a_payment_happened_on_the_day_he_gave(self, world, seed_user):
        """Electric was marked Paid for day 3, and no bank line says otherwise (step#6537)."""
        electric = _one(moved_on(world.checking.id, seed_user["scenario"].id), "Electric")

        assert not electric.is_purchase
        assert electric.happened == HappenedDay(day_of(seed_user, 3), DayKnown.OWN)
        assert _taken(electric) == an_entered_day(day_of(seed_user, 3))

    def test_both_sides_of_a_transfer_were_paid_on_one_day(self, world, seed_user):
        """Checking's bank says day 4 and Savings' says day 5, and he paid it on day 2."""
        scenario_id = seed_user["scenario"].id
        (left,) = [
            share for share in moved_on(world.checking.id, scenario_id)
            if share.amount == Decimal("-500.00")
        ]
        (reached,) = moved_on(world.savings.id, scenario_id)

        assert [share.side.bank_day.civil for share in (left, reached)] == [
            day_of(seed_user, 4), day_of(seed_user, 5),
        ]
        assert [share.happened for share in (left, reached)] == [
            HappenedDay(day_of(seed_user, 2), DayKnown.OWN),
        ] * 2

    def test_the_days_he_typed_himself(self, world, seed_user):
        """Kroger on day 3, Electric on day 3 and the paycheck on day 4.

        He gave the $500.00 no day, so the bank's own is its only one, and the refund has
        none yet.
        """
        scenario_id = seed_user["scenario"].id
        moved = moved_on(world.checking.id, scenario_id)
        shares = [*moved, *on_its_way(world.checking.id, scenario_id)]

        assert days_typed([share.side.id for share in shares]) == {
            _one(moved, name).side.id: day_of(seed_user, after)
            for name, after in (("Kroger", 3), ("Electric", 3), ("Paycheck", 4))
        }

    def test_no_side_named_reads_nothing(self):
        """A page with no suggested item asks the database nothing."""
        typed, statements = capture_sql_statements(lambda: days_typed([]))

        assert (typed, statements) == (EMPTY_DICT, EMPTY_LIST)


class TestOneMovementInHand:
    """``share_of`` answers for one movement what the loads answer for all."""

    def test_a_side_of_a_transfer(self, world, seed_user):
        """Each side's record, in hand, is the share its account's list holds."""
        scenario_id = seed_user["scenario"].id
        listed = {
            share.side.id: share
            for account in (world.checking, world.savings)
            for share in moved_on(account.id, scenario_id)
        }

        in_hand = [share_of(leg.record) for leg in transfer_sides(world.transfer)]

        assert [share.amount for share in in_hand] == [Decimal("-500.00"), Decimal("500.00")]
        assert in_hand == [listed[share.side.id] for share in in_hand]


class TestWhatAPlanHolds:
    """``spent_on``, ``purchases_of`` and ``payment_of`` start from a plan, whatever its state."""

    def test_an_open_envelope(self, world):
        """$40.25 + $30.00 - $7.10 = $63.15: the bank's day and the Visa change nothing.

        By the day each was bought and then the order recorded, a purchase's money going out.
        """

        assert spent_on(world.groceries) == Decimal("63.15")
        assert _read(purchases_of(world.groceries)) == [
            ("Kroger", Decimal("-40.25")), ("Target", Decimal("-30.00")),
            ("Kroger refund", Decimal("7.10")),
        ]
        assert payment_of(world.groceries) is None
        assert recorded_for(world.groceries) == purchases_of(world.groceries)

    def test_a_closed_envelope(self, world):
        """Paid, it still holds its three purchases and no payment: $63.15."""
        paid(world.groceries)

        assert spent_on(world.groceries) == Decimal("63.15")
        assert len(purchases_of(world.groceries)) == 3
        assert payment_of(world.groceries) is None

    def test_a_bill_and_a_paycheck(self, world, seed_user):
        """Each holds one payment, and what was spent is above zero for both.

        The money's own sign is not: a bill's leaves the account.
        """
        electric, paycheck = payment_of(world.electric), payment_of(world.paycheck)

        assert (spent_on(world.electric), electric.amount) == (
            Decimal("120.00"), Decimal("-120.00"),
        )
        assert (spent_on(world.paycheck), paycheck.amount) == (
            Decimal("2572.78"), Decimal("2572.78"),
        )
        assert electric.side.bank_day.civil == day_of(seed_user, 3)
        assert electric == _one(moved_on(world.checking.id, seed_user["scenario"].id), "Electric")
        assert purchases_of(world.electric) == EMPTY_LIST
        assert recorded_for(world.electric) == [electric]

    def test_a_payment_its_own_save_has_not_stored_yet(self, seed_user):
        """It has no id and no recording time until then, and reading it stores nothing.

        A Credit press asks what it has just put on the card before the save ends.  The time
        was read off a record that had none, so every press failed (step#1226 merged).
        """
        start = seed_user["bootstrap_period"].start_date
        water = a_plan(seed_user, "Water", "80.00")
        transaction_service.settle_transaction(water, settle_day=an_entered_day(start))

        payment = payment_of(water)
        assert (payment.amount, payment.happened.day) == (Decimal("-80.00"), start)
        assert (payment.side.id, payment.side.recorded_at) == (None, None)

        db.session.commit()
        stored = payment_of(water)
        assert (stored.amount, stored.happened.day) == (Decimal("-80.00"), start)
        assert stored.side.id is not None
        assert stored.side.recorded_at.tzinfo is timezone.utc
        assert stored == shares_of([stored.side.id])[stored.side.id]

    def test_an_envelope_closed_on_one_payment(self, seed_user):
        """Closed at a typed $100.00 with nothing bought, it holds that payment."""
        gift = a_plan(seed_user, "Mother's Day", "100.00", is_envelope=True)
        paid(gift, amount=Decimal("100.00"))

        assert spent_on(gift) == Decimal("100.00")
        assert payment_of(gift).amount == Decimal("-100.00")
        assert purchases_of(gift) == EMPTY_LIST

    def test_part_of_an_open_bill(self, seed_user):
        """$70.00 of a $120.00 bill is its payment before the bill is paid, on the day he gave.

        It stays one when the bill is made an envelope: what the plan is, or becomes, says
        nothing of what the money was (the first Decision on step#6239).
        """
        electric = a_plan(seed_user, "Electric", "120.00")
        part = paid_in_part(electric, Decimal("70.00"), on=day_of(seed_user, 3))
        db.session.commit()

        for is_envelope in (False, True):
            electric.template.leftover_answer_id = leftover_answer_for(is_envelope=is_envelope)
            db.session.commit()
            assert electric.tracks_purchases is is_envelope
            payment = payment_of(electric)
            assert (payment.side.id, payment.amount) == (part.ref, Decimal("-70.00"))
            assert payment.happened == HappenedDay(day_of(seed_user, 3), DayKnown.OWN)
            assert spent_on(electric) == Decimal("70.00")
            assert purchases_of(electric) == EMPTY_LIST

    def test_a_transfer(self, world, seed_user):
        """One figure, $500.00, and a payment on each account on that account's own day."""
        out, into = (payment_of(leg) for leg in transfer_sides(world.transfer))

        assert spent_on(world.transfer) == Decimal("500.00")
        assert (out.amount, out.side.account_id, out.side.bank_day.civil) == (
            Decimal("-500.00"), world.checking.id, day_of(seed_user, 4),
        )
        assert (into.amount, into.side.account_id, into.side.bank_day.civil) == (
            Decimal("500.00"), world.savings.id, day_of(seed_user, 5),
        )
        assert purchases_of(world.transfer) == EMPTY_LIST

    def test_nothing_recorded(self, world, seed_user):
        """An unpaid bill, a bill closed at $0.00, an unpaid transfer: nothing, no payment."""
        unpaid = a_plan(seed_user, "Internet", "60.00")
        closed = a_plan(seed_user, "Gym", "50.00")
        paid(closed, amount=Decimal("0.00"))
        planned = create_transfer(
            seed_user, world.checking, world.savings, seed_user["bootstrap_period"],
            amount=Decimal("25.00"),
        )

        assert [spent_on(plan) for plan in (unpaid, closed, planned)] == [Decimal("0")] * 3
        assert [
            payment_of(plan) for plan in (unpaid, closed, *transfer_sides(planned))
        ] == [None] * 4

    def test_which_plans_hold_money(self, world, seed_user):
        """Money recorded, not money spent: $10.00 bought and refunded is held, $0.00 paid is not.

        Each clause and its opposite split the plans of its table between them.
        """
        a_plan(seed_user, "Internet", "60.00")
        paid(a_plan(seed_user, "Gym", "50.00"), amount=Decimal("0.00"))
        shoes = a_plan(seed_user, "Shoes", "80.00", is_envelope=True)
        for amount in ("10.00", "-10.00"):
            bought(shoes, Decimal(amount), day_of(seed_user, 1))
        planned, nothing_sent = (
            create_transfer(
                seed_user, world.checking, world.savings, seed_user["bootstrap_period"],
                amount=Decimal(amount),
            ) for amount in ("25.00", "30.00")
        )
        transferred(nothing_sent, amount=Decimal("0.00"))
        db.session.commit()

        def which(plan, said_by, clause):
            return {getattr(row, said_by) for row in db.session.query(plan).filter(clause)}

        held, sent = holds_money(Transaction), holds_money(Transfer)
        assert which(Transaction, "name", held) == {
            "Groceries", "Electric", "Paycheck", "Shoes",
        }
        assert which(Transaction, "name", ~held) == {"Internet", "Gym"}
        assert which(Transfer, "id", sent) == {world.transfer.id}
        assert which(Transfer, "id", ~sent) == {planned.id, nothing_sent.id}

    def test_a_share_carries_its_version(self, world, seed_user):
        """The count a form posts back: 1 for Target, untouched, and 2 once it is saved again."""
        target = _one(purchases_of(world.groceries), "Target")
        assert target.version == 1

        entry_service.update_entry(
            target.side.id, seed_user["user"].id, description="Target run",
        )
        db.session.commit()

        assert _one(purchases_of(world.groceries), "Target run").version == 2

    def test_the_loads(self, world):
        """``recorded_load`` brings every plan's record in one statement; a transfer reads its own.

        A page of transfers reads theirs together (``preload_side_records``).
        """
        ids = [world.groceries.id, world.electric.id, world.paycheck.id]
        transfer_id = world.transfer.id
        db.session.expire_all()
        db.session.expunge_all()

        def spent():
            rows = (
                db.session.query(Transaction).options(recorded_load())
                .filter(Transaction.id.in_(ids)).order_by(Transaction.id)
            )
            return [spent_on(row) for row in rows]

        figures, statements = capture_sql_statements(spent)
        assert figures == [Decimal("63.15"), Decimal("120.00"), Decimal("2572.78")]
        # The three plans, and then all that was recorded for them.
        assert len(statements) == 2

        transfer = db.session.get(Transfer, transfer_id)
        figure, statements = capture_sql_statements(lambda: spent_on(transfer))
        # What moved, and the share of it that says how much.
        assert (figure, len(statements)) == (Decimal("500.00"), 2)


def test_the_balance_it_was_ticked_in(world, seed_user):
    """Target, ticked in today's balance of the Visa, names it and keeps the day it was bought."""
    scenario_id = seed_user["scenario"].id
    (target,) = [
        moved for moved in events.purchases_of(world.groceries)
        if moved.side.account_id == world.card.id
    ]
    balance = an_assertion(seed_user, observed_on=display_today(), account=world.card)

    in_balance(balance, target)

    (share,) = moved_on(world.card.id, scenario_id)
    assert (share.name, share.side.balance_id, share.side.bank_day.civil) == (
        "Target", balance.id, day_of(seed_user, 2),
    )
    assert on_its_way(world.card.id, scenario_id) == EMPTY_LIST


class TestEverythingRecorded:
    """``recorded_on`` is an account's money taken and on its way, as the match page offers it."""

    def test_one_account(self, world, seed_user):
        """Checking's five, by side: what the bank took and the refund it has not shown."""
        scenario_id = seed_user["scenario"].id

        recorded = recorded_on((world.checking.id,), scenario_id)

        assert recorded == sorted(
            moved_on(world.checking.id, scenario_id)
            + on_its_way(world.checking.id, scenario_id),
            key=lambda share: share.side.id,
        )
        assert _amounts(recorded) == [
            Decimal("-500.00"), Decimal("-120.00"), Decimal("-40.25"),
            Decimal("7.10"), Decimal("2572.78"),
        ]

    def test_several_accounts_at_once(self, world, seed_user):
        """The Visa's $30.00 and Savings' $500.00, each on its own account, and none of
        checking's.
        """
        recorded = recorded_on((world.card.id, world.savings.id), seed_user["scenario"].id)

        assert {(share.side.account_id, share.amount) for share in recorded} == {
            (world.card.id, Decimal("-30.00")), (world.savings.id, Decimal("500.00")),
        }
        assert recorded_on((), seed_user["scenario"].id) == EMPTY_LIST


class TestWhichPaycheck:
    """``counted_in`` is the paycheck money counts in, and ``may_count_in`` finds it in SQL."""

    @pytest.fixture(name="in_two")
    def _in_two(self, world, seed_user):
        """The world's paycheck, and another holding a $12.00 bill paid and $30.00 sent.

        Returns:
            Everything recorded in the two, and the other paycheck.
        """
        later = a_later_period(seed_user)
        paid(one_off_row_of(
            later, name="Parking", amount="12.00", user_id=seed_user["user"].id,
            account_id=world.checking.id, scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        ), on=day_of(seed_user, 1))
        transferred(
            create_transfer(
                seed_user, world.checking, world.savings, later, amount=Decimal("30.00"),
            ), on=day_of(seed_user, 1),
        )
        db.session.commit()
        shares = recorded_on(
            (world.checking.id, world.card.id, world.savings.id), seed_user["scenario"].id,
        )
        return shares, later

    def test_it_counts_in_its_plans_paycheck(self, in_two, seed_user):
        """Whatever day it moved on: $12.00 and both sides of $30.00 in the later one.

        Both were paid in the first paycheck, and the first's seven are its own.
        """
        shares, later = in_two
        calendar = calendar_for(seed_user["user"].id)
        counted = {
            period_id: _amounts(
                share for share in shares if share.counted_in(calendar).period_id == period_id
            ) for period_id in (seed_user["bootstrap_period"].id, later.id)
        }

        assert counted == {
            seed_user["bootstrap_period"].id: [
                Decimal("-500.00"), Decimal("-120.00"), Decimal("-40.25"), Decimal("-30.00"),
                Decimal("7.10"), Decimal("500.00"), Decimal("2572.78"),
            ],
            later.id: [Decimal("-30.00"), Decimal("-12.00"), Decimal("30.00")],
        }

    @pytest.mark.parametrize("plan", [Transaction, Transfer])
    def test_the_clause_finds_all_that_counts_there(self, in_two, seed_user, plan):
        """Of every plan holding money, in SQL: never one too few in any paycheck."""
        shares, _later = in_two
        calendar = calendar_for(seed_user["user"].id)
        counts_in = defaultdict(set)
        for share in shares:
            parent = parent_of(share.plan)
            if isinstance(parent, plan):
                counts_in[share.counted_in(calendar).period_id].add(parent.id)
        assert len(counts_in) == 2, "both paychecks hold one"

        for period_id, plan_ids in counts_in.items():
            found = db.session.query(plan.id).filter(may_count_in(plan, {period_id}))
            assert plan_ids <= {plan_id for (plan_id,) in found}


class TestReadAgain:
    """``shares_of`` is a few records named by id, as they are stored now."""

    def test_each_kind(self, world, seed_user):
        """A purchase, a payment and a transfer's side come back as the lists hold them."""
        listed = {
            share.side.id: share
            for share in recorded_on((world.checking.id,), seed_user["scenario"].id)
        }

        assert shares_of(listed) == listed
        assert shares_of(()) == EMPTY_DICT

    def test_a_change_made_since_is_seen(self, world, seed_user):
        """Kroger is renamed and Electric's payment undone after the page was read.

        The rename saves the purchase again, so its version is one higher: that is what
        refuses a form drawn before it.  A payment that is gone is absent.
        """
        listed = recorded_on((world.checking.id,), seed_user["scenario"].id)
        kroger, electric = _one(listed, "Kroger"), _one(listed, "Electric")

        entry_service.update_entry(kroger.side.id, seed_user["user"].id, description="Kroger fuel")
        reopened(world.electric)
        again = shares_of((kroger.side.id, electric.side.id))

        assert set(again) == {kroger.side.id}
        renamed = again[kroger.side.id]
        assert (renamed.name, renamed.amount) == ("Kroger fuel", Decimal("-40.25"))
        assert renamed.version == kroger.version + 1

    def test_one_by_its_owner(self, world, seed_user, seed_second_user):
        """Each record is its owner's to read by id, and to anyone else is not there."""
        listed = recorded_on((world.checking.id,), seed_user["scenario"].id)
        assert {share.is_purchase for share in listed} == {True, False}, "both kinds of record"
        assert any(isinstance(share.plan, TransferLeg) for share in listed), "and a transfer's"

        for share in listed:
            assert share_owned_by(seed_user["user"].id, share.side.id) == share
            assert share_owned_by(seed_second_user["user"].id, share.side.id) is None


class TestWhatABankLineExplains:
    """One place says whether a bank line already explains recorded money, and which are taken."""

    def test_only_what_a_match_names(self, world, seed_user):
        """The transfer's checking side is matched.  Kroger has a bank day and no match."""
        recorded = recorded_on((world.checking.id,), seed_user["scenario"].id)
        (sent,) = [share for share in recorded if share.amount == Decimal("-500.00")]

        assert explained([share.side.id for share in recorded]) == {sent.side.id}
        assert explained([_one(recorded, "Kroger").side.id]) == frozenset()
        assert explained(()) == frozenset()

    def test_a_match_made_since_is_seen(self, world, seed_user):
        """Matching Kroger to its line explains it, for the next act in the same request."""
        recorded = recorded_on((world.checking.id,), seed_user["scenario"].id)
        kroger = _one(recorded, "Kroger")

        matched(
            _line(seed_user, world.checking, "-40.25", day_of(seed_user, 3)),
            *[
                bought_ for bought_ in events.purchases_of(world.groceries)
                if bought_.amount == Decimal("40.25")
            ],
        )

        assert explained([kroger.side.id]) == {kroger.side.id}

    def test_the_other_side_of_a_transfer(self, world, seed_user):
        """Asked of a second transfer's two sides, where checking's line alone is matched.

        Savings' side is the one whose other side is explained.  The first transfer has both
        matched, so each of its sides answers yes.  A purchase and a bill have no other side.
        """
        scenario_id = seed_user["scenario"].id
        second = create_transfer(
            seed_user, world.checking, world.savings, seed_user["bootstrap_period"],
            amount=Decimal("75.00"),
        )
        transferred(second, on=day_of(seed_user, 6))
        matched(_line(seed_user, world.checking, "-75.00", day_of(seed_user, 6)), second)
        recorded = recorded_on((world.checking.id, world.savings.id), scenario_id)

        found = other_sides_explained(recorded)

        assert _amounts([share for share in recorded if share.side.id in found]) == [
            Decimal("-500.00"), Decimal("75.00"), Decimal("500.00"),
        ]
        assert other_sides_explained([_one(recorded, "Kroger")]) == frozenset()

    def test_the_lines_taken(self, world, seed_user):
        """Checking's one matched line is taken; a new line, and Savings' line, are not its."""
        free = _line(seed_user, world.checking, "-9.99", day_of(seed_user, 5))

        def lines(clause):
            return db.session.query(BankStatementLine).filter(
                BankStatementLine.account_id == world.checking.id, clause,
            ).all()

        taken = lines_explaining_money_on(world.checking.id)
        (line,) = lines(taken)
        assert (line.amount, line.posted_on) == (Decimal("-500.00"), day_of(seed_user, 4))
        assert lines(~taken) == [free]
        assert lines(lines_explaining_money_on(world.card.id)) == EMPTY_LIST


class TestTheMatchARecordIsIn:
    """``matches_of``: the line a page names an item by, and where their match is undone."""

    def test_each_side_of_a_transfer_is_in_its_own_accounts(self, world, seed_user):
        """Checking's line on day 4 and Savings' on day 5, two matches of one transfer."""
        found = {
            leg.account_id: matches_of((leg.record.id,))[leg.record.id]
            for leg in transfer_sides(world.transfer)
        }

        assert {
            account_id: (
                match.account_id, match.filed_at_import, match.others,
                (match.line.posted_on, match.line.amount),
            ) for account_id, match in found.items()
        } == {
            world.checking.id: (
                world.checking.id, False, 0, (day_of(seed_user, 4), Decimal("-500.00")),
            ),
            world.savings.id: (
                world.savings.id, False, 0, (day_of(seed_user, 5), Decimal("500.00")),
            ),
        }

    def test_one_line_that_is_two_things(self, world, seed_user):
        """Kroger and Electric, $160.25 together: each is in the one match, with one other."""
        line = _line(seed_user, world.checking, "-160.25", day_of(seed_user, 3))
        kroger = _one(purchases_of(world.groceries), "Kroger").side.id
        electric = payment_of(world.electric).side.id
        matched(
            line, events.payment_of(world.electric),
            *[one for one in events.purchases_of(world.groceries) if one.ref == kroger],
        )

        found = matches_of((kroger, electric))

        assert found[kroger] == found[electric]
        assert found[kroger].match_id == undone_by(match_on(line.id))
        assert found[kroger].others == 1
        assert found[kroger].line == NamedLine(
            line_id=line.id, posted_on=line.posted_on, spent_on=line.posted_on,
            amount=Decimal("-160.25"),
        )

    def test_one_an_import_filed_says_so(self, seed_user):
        """A rule's own match is listed on another tab than one the owner accepted."""
        gifts = a_plan(seed_user, "Gifts", "50.00", is_envelope=True)
        line = _line(seed_user, seed_user["account"], "-12.00", day_of(seed_user, 3))
        db.session.commit()
        filed_by(seed_user, line, gifts, by_rule=True)
        (filed,) = match_on(line.id).event_refs

        assert matches_of((filed,))[filed].filed_at_import

    def test_what_no_line_is_matched_to_is_left_out(self, world):
        """Kroger has a bank day and no match, asked in one query; nothing asked takes none."""
        kroger = _one(purchases_of(world.groceries), "Kroger").side.id
        db.session.commit()

        assert capture_sql_statements(lambda: matches_of(())) == (EMPTY_DICT, EMPTY_LIST)
        found, asked = capture_sql_statements(lambda: matches_of((kroger,)))
        assert found == EMPTY_DICT
        assert len(asked) == 1
