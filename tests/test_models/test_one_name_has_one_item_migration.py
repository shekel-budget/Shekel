"""
Shekel Budget App -- migration ``f4b81c6d2e97``: one name has one item

task#8012, task#8076, **ruling#6571**, **ruling#8003**, **ruling#8004**, **ruling#8075**.  What is
pinned, each on a test's own clone:

* the UPGRADE puts every purchase of a name's items in one of them, and no balance moves;
* an earlier paycheck keeps what it said about money left over, as where its owner joins two
  himself, and a purchase in a paycheck where the joined row is a bill is that row's payment;
* a bank charge its owner approved is a second payment of the bill beside it, and no other is;
* it stops, naming the items, where its owner was not shown the name or the two cannot be one;
* the database lets no two items share a name as a transaction ends;
* the DOWNGRADE takes that rule off and leaves the joined item joined.

``seed_periods_today``'s ten paychecks, today in the fifth.
"""

from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy.exc import IntegrityError

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.joined_item import JoinedItem
from app.models.merchant_rule import MerchantRule
from app.models.statement_match import StatementMatchCreation
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.amount_ownership import state_own_amount
from app.services.statement_match import (
    NewEnvelope,
    PurchaseCreation,
    UndoneKind,
    release_match,
)
from app.utils.leftover import LeftoverChange, LeftoverSetting
from tests._cards import add_savings
from tests._carried_envelopes import answer_from, press_carry_forward, spend_on_payday
from tests._events import Kind, all_made, bought, events_of, paid, paid_in_part
from tests._every_balance import every_balance
from tests._filed_lines import add_purchase
from tests._recurring_items import moved_to
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    constraint_name_from,
    generate_row_of,
    load_migration_module,
    make_expense_template,
    money_of,
    one_off_row_of,
    resolved_amount,
    run_migration_callable,
)

_MIGRATION = load_migration_module("f4b81c6d2e97_one_name_has_one_item.py")
_RULE = "ex_transaction_templates_one_item_of_a_name"

BILL = LeftoverAnswerEnum.UNPAID_UNTIL_PAID
CARRIES = LeftoverAnswerEnum.CARRIES_OVER


@pytest.fixture(name="paychecks")
def _paychecks(seed_periods_today):
    """The ten, below the revision: two items may share a name."""
    run_migration_callable(_MIGRATION.downgrade, db.session)
    return seed_periods_today


@pytest.fixture(name="add")
def _add(seed_user):
    """Adds a purchase as an item of its own, whatever has its name: the older code's way.

    It is named once it is placed, since a purchase now goes on the row that has its name.
    """
    def add(period, amount, name="Kobo", account=seed_user["account"], **item):
        row = one_off_row_of(
            period, name=f"Item {len(_items())}", amount=amount, user_id=seed_user["user"].id,
            scenario_id=seed_user["scenario"].id, account_id=account.id,
            category_id=seed_user["categories"]["Groceries"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE), **item,
        )
        row.name = row.template.name = name
        db.session.commit()
        return row
    return add


def _repeating(seed_user, *periods, **item):
    """A Kobo that repeats, $9.99 in each of *periods*."""
    kobo = make_expense_template(
        db.session, seed_user, name="Kobo", amount="9.99", category_key="Groceries", **item,
    )
    for period in periods:
        generate_row_of(kobo, period)
    db.session.commit()
    return kobo


def _charged(seed_user, period):
    """The $3.00 a bank's line shows on *period*'s payday, added as a Kobo of its own."""
    statement = an_import(seed_user, declared=(period.start_date, period.start_date))
    line = a_bank_line(seed_user, statement, amount="-3.00", posted_on=period.start_date)
    made = add_purchase(seed_user, PurchaseCreation(line_id=line.id, new_envelope=NewEnvelope(
        name="Item of the line", category_id=seed_user["categories"]["Groceries"].id,
    )))
    row = db.session.get(Transaction, made.transaction_id)
    row.name = row.template.name = "Kobo"
    db.session.commit()
    return row


@pytest.fixture(name="up")
def _up(monkeypatch):
    """Runs the upgrade, its owner having been shown the names of the items given."""
    def up(*shown, older=(), further=()):
        monkeypatch.setattr(_MIGRATION, "SHOWN", frozenset(item.id for item in shown))
        monkeypatch.setattr(_MIGRATION, "OLDER_STAYS", frozenset(item.id for item in older))
        monkeypatch.setattr(_MIGRATION, "SECOND_PAYMENTS", frozenset(row.id for row in further))
        run_migration_callable(_MIGRATION.upgrade, db.session)
        db.session.expire_all()
    return up


def _items():
    """Every item's id, and its rows' ids."""
    db.session.expire_all()
    return {
        item_id: {row_id for (row_id,) in db.session.query(Transaction.id).filter_by(
            template_id=item_id,
        )}
        for (item_id,) in db.session.query(TransactionTemplate.id)
    }


class TestTheJoin:
    """Every purchase of the name in one item, as it was."""

    def test_the_newest_stays_where_none_repeats(self, seed_user, paychecks, add, up):
        """Three: $12.99 paid, $5.00 paid and $25.00 to pay, written in three ways."""
        first, second, third = (
            add(paychecks[1], "12.99", "Kobo Plus"), add(paychecks[3], "5.00", "KOBO PLUS"),
            add(paychecks[5], "25.00", " Kobo  Plus"),
        )
        for row in (first, second):
            paid(row, on=row.payday)
        db.session.commit()
        rows, kept = (first, second, third), third.template_id
        gone = {first.template_id, second.template_id}
        payments, drawn_at = [events_of(row) for row in rows], first.version_id
        balances = every_balance(seed_user, paychecks)

        up(first.template)

        assert _items() == {kept: {row.id for row in rows}}
        assert {
            (joined.gone_item_id, joined.transaction_template_id)
            for joined in db.session.query(JoinedItem)
        } == {(item_id, kept) for item_id in gone}
        assert [resolved_amount(row) for row in rows] == [
            Decimal("12.99"), Decimal("5.00"), Decimal("25.00"),
        ]
        assert {row.name for row in rows} == {" Kobo  Plus"}
        assert [events_of(row) for row in rows] == payments
        assert every_balance(seed_user, paychecks) == balances
        assert first.changed_since(drawn_at)

    def test_one_that_repeats_stays(self, seed_user, paychecks, add, up):
        """Though the one-time one is newer."""
        kobo = _repeating(seed_user, *paychecks[4:6])
        row = add(paychecks[2], "12.99")
        balances = every_balance(seed_user, paychecks)

        up(kobo)

        assert set(_items()) == {kobo.id}
        assert row.template_id == kobo.id
        assert every_balance(seed_user, paychecks) == balances

    def test_an_older_one_named_to_stay(self, paychecks, add, up):
        """The one exception he was told of."""
        older, newer = add(paychecks[2], "12.99"), add(paychecks[3], "5.00")
        stays = older.template_id

        up(older.template, older=[older.template])

        assert _items() == {stays: {older.id, newer.id}}

    def test_another_name_or_category_is_another_item(self, seed_user, paychecks, add, up):
        """Four items of near names, each as it was, and none of them asked about."""
        add(paychecks[2], "12.99")
        add(paychecks[2], "12.99", "Kobo Plus")
        elsewhere, unfiled = (add(paychecks[2], "12.99") for _ in range(2))
        elsewhere.template.category_id = seed_user["categories"]["Rent"].id
        unfiled.template.category_id = None
        db.session.commit()
        before = _items()

        up()

        assert _items() == before

    def test_who_sees_it_and_where_its_merchant_goes(self, seed_user, paychecks, add, up):
        """His wife saw one of the two; the bank's KOBO US named the other."""
        seen = add(paychecks[2], "12.99", is_envelope=True, companion_visible=True)
        newer = add(paychecks[3], "5.00", is_envelope=True)
        rule_id = a_rule(seed_user, "KOBO US", template_id=seen.template_id).id
        db.session.commit()

        up(seen.template)

        assert newer.template.companion_visible
        assert db.session.get(MerchantRule, rule_id).template_id == newer.template_id

    def test_carried_money_goes_with_its_purchase(self, seed_user, paychecks, add, up):
        """$40.00 with $12.99 spent: the next paycheck still holds the $27.01."""
        first = add(paychecks[3], "40.00", is_envelope=True)
        spend_on_payday(first, "12.99")
        assert press_carry_forward(seed_user, paychecks[3], paychecks[4]) == 1
        holds = first.rolled_into
        kobo = _repeating(seed_user, paychecks[4], is_envelope=True)

        up(kobo)

        assert first.template_id == holds.template_id == kobo.id
        assert first.rolled_into is holds
        assert resolved_amount(holds) == Decimal("27.01")


class TestMoneyLeftOver:
    """What each paycheck of the joined row says, and what it holds by it."""

    def test_an_earlier_paycheck_keeps_what_it_said(self, seed_user, paychecks, add, up):
        """Bought from spending money in the third paycheck; a bill from the fifth on."""
        kobo = _repeating(seed_user, *paychecks[4:6])
        row = add(paychecks[2], "30.00", is_envelope=True)
        bought(row, Decimal("12.99"), row.payday)
        db.session.commit()
        balances = every_balance(seed_user, paychecks)

        up(kobo)

        assert kobo.leftover_setting == LeftoverSetting(
            ref_cache.leftover_answer_id(CARRIES),
            (LeftoverChange(paychecks[4].start_date, ref_cache.leftover_answer_id(BILL)),),
        )
        assert row.tracks_purchases
        assert every_balance(seed_user, paychecks) == balances

    def test_a_change_of_its_own_stands_beside_it(self, seed_user, paychecks, add, up):
        """Spending money again from the seventh, as he had said."""
        kobo = _repeating(seed_user, *paychecks[4:8])
        answer_from(kobo, CARRIES, paychecks[6])
        db.session.commit()
        add(paychecks[2], "30.00", is_envelope=True)

        up(kobo)

        answers = [kobo.leftover_setting.is_envelope_on(period.start_date)
                   for period in paychecks]
        assert answers == [True] * 4 + [False] * 2 + [True] * 4

    def test_one_answer_throughout_is_no_change(self, seed_user, paychecks, add, up):
        """A bill in the first paycheck alone, which he deleted, and the rest spending money."""
        kobo = _repeating(seed_user, paychecks[0], *paychecks[4:6])
        answer_from(kobo, CARRIES, paychecks[1])
        db.session.delete(db.session.query(Transaction).filter_by(
            template_id=kobo.id, pay_period_id=paychecks[0].id,
        ).one())
        db.session.commit()
        assert len(kobo.leftover_setting.changes) == 1
        add(paychecks[0], "30.00", is_envelope=True)

        up(kobo)

        assert kobo.leftover_setting == LeftoverSetting(
            ref_cache.leftover_answer_id(CARRIES), (),
        )

    def test_several_are_joined_the_newest_first(self, paychecks, add, up):
        """A bill in the second, spending money in the fourth and a bill in the sixth."""
        oldest = add(paychecks[1], "12.99")
        add(paychecks[3], "30.00", is_envelope=True)
        newest = add(paychecks[5], "5.00")

        up(oldest.template)

        item = newest.template
        assert [item.leftover_setting.is_envelope_on(period.start_date)
                for period in paychecks] == [False] * 3 + [True] * 2 + [False] * 5

    def test_a_banks_second_charge_is_a_payment_of_a_bill(self, seed_user, paychecks, up):
        """$9.99 paid, and the $3.00 the bank took beside it, in spending money of $0.00."""
        kobo = _repeating(seed_user, paychecks[4])
        bill = db.session.query(Transaction).filter_by(template_id=kobo.id).one()
        paid(bill, on=bill.payday)
        charge = _charged(seed_user, paychecks[4])
        balances = every_balance(seed_user, paychecks)
        (was,) = events_of(charge)
        assert charge.closed_on is not None

        up(kobo)

        assert kobo.leftover_setting == LeftoverSetting(ref_cache.leftover_answer_id(BILL), ())
        assert (charge.tracks_purchases, charge.closed_on) == (False, None)
        (now,) = events_of(charge)
        assert (was.kind, now.kind) == (Kind.PURCHASE, Kind.PAYMENT)
        assert (now.record, now.sides, now.shares) == (was.record, was.sides, was.shares)
        assert every_balance(seed_user, paychecks) == balances

    def test_undoing_that_charges_match_takes_the_charge_alone(self, seed_user, paychecks, up):
        """The $3.00 and its row go, as they did unjoined.  The bill stays paid, at $9.99."""
        kobo = _repeating(seed_user, paychecks[4])
        bill = db.session.query(Transaction).filter_by(template_id=kobo.id).one()
        paid(bill, on=bill.payday)
        charge = _charged(seed_user, paychecks[4])
        match_id = db.session.query(StatementMatchCreation.match_id).filter_by(
            transaction_id=charge.id,
        ).scalar()
        up(kobo)
        assert _items() == {kobo.id: {bill.id, charge.id}}

        undone = release_match(match_id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()

        assert [(item.kind, item.amount) for item in undone.removed] == [
            (UndoneKind.PLAN, Decimal("-3.00")),
        ]
        assert _items() == {kobo.id: {bill.id}}
        assert (bill.status.is_settled, resolved_amount(bill)) == (True, Decimal("9.99"))


class _Short(NamedTuple):
    """A bill paid short, and the bank's other charge of it beside it."""

    kobo: TransactionTemplate
    bill: Transaction
    charge: Transaction


@pytest.fixture(name="short")
def _short(seed_user, paychecks):
    """A Kobo of $9.99, Paid at $6.99, and the $3.00 the bank took beside it, filed by itself."""
    kobo = _repeating(seed_user)
    bill = generate_row_of(kobo, paychecks[4])
    paid(bill, on=bill.payday, amount=Decimal("6.99"))
    db.session.commit()
    return _Short(kobo, bill, _charged(seed_user, paychecks[4]))


def _stops(up, says, *shown, ids, further=()):
    """The upgrade stops, saying *says* of the items *ids*, and every item is as it was."""
    before = _items()
    with pytest.raises(RuntimeError) as stopped:
        up(*shown, further=further)
    db.session.rollback()
    assert str(sorted(ids)) in str(stopped.value)
    assert says in str(stopped.value)
    assert _items() == before


class TestASecondPayment:
    """A charge its owner approved, paid to the bill it was the rest of (ruling#8075)."""

    def test_the_bill_holds_both(self, seed_user, paychecks, short, up):
        """$6.99 and $3.00 are $9.99: each as it was, and the $0.00 row that held one gone."""
        (first,), (second,) = events_of(short.bill), events_of(short.charge)
        balances, drawn_at = every_balance(seed_user, paychecks), short.bill.version_id

        up(short.kobo, further=[short.charge])

        assert _items() == {short.kobo.id: {short.bill.id}}
        now = {event.ref: event for event in events_of(short.bill)}
        assert now.pop(first.ref) == first
        added = now.pop(second.ref)
        assert not now
        assert (added.kind, added.amount) == (Kind.PAYMENT, Decimal("3.00"))
        assert (added.record, added.sides, added.happened_on) == (
            second.record, second.sides, second.happened_on,
        )
        money = money_of(short.bill)
        assert (money.planned, money.spent) == (Decimal("9.99"), Decimal("9.99"))
        assert short.bill.changed_since(drawn_at)
        assert every_balance(seed_user, paychecks) == balances

    def test_its_match_made_the_charge_alone(self, short, up):
        """As where the app adds a charge to a paid bill: the record of the row goes with it."""
        (charge,) = events_of(short.charge)
        assert len(all_made()) == 2

        up(short.kobo, further=[short.charge])

        assert [made.what for made in all_made()] == [charge.ref]

    def test_undoing_its_match_takes_it_back_alone(self, seed_user, short, up):
        """The bill stays Paid, at the $6.99 it was paid first."""
        match_id = db.session.query(StatementMatchCreation.match_id).filter_by(
            transaction_id=short.charge.id,
        ).scalar()
        up(short.kobo, further=[short.charge])

        undone = release_match(match_id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()

        assert [(item.kind, item.amount) for item in undone.removed] == [
            (UndoneKind.ADDED_CHARGE, Decimal("-3.00")),
        ]
        assert _items() == {short.kobo.id: {short.bill.id}}
        assert short.bill.status.is_settled
        assert [event.amount for event in events_of(short.bill)] == [Decimal("6.99")]

    def test_one_of_a_name_not_joined_is_left(self, short, up):
        """He gave its item another name since."""
        short.charge.template.name = short.charge.name = "Kobo extra"
        db.session.commit()
        before = _items()

        up(further=[short.charge])

        assert _items() == before

    def test_it_stops_where_the_bill_is_not_paid(self, seed_user, paychecks, up):
        """$5.00 of it is, and the rest is still to pay."""
        kobo = _repeating(seed_user)
        paid_in_part(
            generate_row_of(kobo, paychecks[4]), Decimal("5.00"), on=paychecks[4].start_date,
        )
        db.session.commit()
        charge = _charged(seed_user, paychecks[4])

        _stops(
            up, f"plan {charge.id} is no longer a charge", kobo,
            ids=[kobo.id, charge.template_id], further=[charge],
        )

    def test_it_stops_where_the_bill_was_paid_from_another_account(
        self, seed_user, paychecks, up,
    ):
        """The bank took the charge from checking, and savings paid the bill."""
        kobo = _repeating(seed_user)
        bill = generate_row_of(kobo, paychecks[4])
        savings = add_savings(seed_user, observed_on=paychecks[0].start_date)
        paid(bill, on=bill.payday, account=savings)
        db.session.commit()
        charge = _charged(seed_user, paychecks[4])

        _stops(
            up, f"plan {charge.id} is no longer a charge", kobo,
            ids=[kobo.id, charge.template_id], further=[charge],
        )

    def test_it_stops_where_something_was_planned_for_it(self, short, up):
        """He set $3.00 aside for it since, so it is no charge of nothing planned."""
        state_own_amount(short.charge, Decimal("3.00"))
        db.session.commit()

        _stops(
            up, f"plan {short.charge.id} is no longer a charge", short.kobo,
            ids=[short.kobo.id, short.charge.template_id], further=[short.charge],
        )


class TestWhatStopsIt:
    """Each leaves every item as it was, and names the two."""

    def test_a_name_he_was_not_shown(self, paychecks, add, up):
        """One made since."""
        ids = [add(paychecks[n], "5.00").template_id for n in (2, 3)]

        _stops(up, "none of the names approved", ids=ids)

    def test_two_that_repeat(self, seed_user, paychecks, up):
        """Each plans what is owed."""
        two = [_repeating(seed_user, paychecks[4]) for _ in range(2)]

        _stops(up, "more than one of them repeats", *two, ids=[one.id for one in two])

    def test_one_shekel_runs(self, seed_user, paychecks, add, up):
        """The money set aside for one-time expenses."""
        kobo = _repeating(seed_user, paychecks[4], is_envelope=True)
        kobo.takes_one_time_expenses = True
        db.session.commit()
        row = add(paychecks[3], "5.00")

        _stops(up, "Shekel runs one", kobo, ids=[kobo.id, row.template_id])

    def test_an_unpaid_one_that_would_turn(self, seed_user, paychecks, add, up):
        """A bill to pay, joined into spending money."""
        kobo = _repeating(seed_user, *paychecks[4:6], is_envelope=True)
        row = add(paychecks[5], "5.00")

        _stops(
            up, f"plan {row.id} is unpaid and would change", kobo,
            ids=[kobo.id, row.template_id],
        )

    def test_an_unpaid_one_that_would_change_account(self, seed_user, paychecks, add, up):
        """The one that repeats was on checking until the fifth paycheck, and is on savings now."""
        kobo = _repeating(seed_user)
        savings = add_savings(seed_user, observed_on=paychecks[0].start_date)
        moved_to(kobo, savings, since=paychecks[4].start_date)
        row = add(paychecks[3], "5.00", account=savings)

        _stops(
            up, f"plan {row.id} is unpaid and would change", kobo,
            ids=[kobo.id, row.template_id],
        )

    def test_an_unpaid_one_that_is_hidden(self, paychecks, add, up):
        """An archived item's: on a row in use it would show again, or never."""
        hidden, newer = add(paychecks[3], "5.00"), add(paychecks[4], "5.00")
        hidden.is_deleted = True
        db.session.commit()

        _stops(
            up, f"plan {hidden.id} is unpaid and would change", newer.template,
            ids=[hidden.template_id, newer.template_id],
        )

    def test_carried_money_where_the_joined_row_is_a_bill(self, seed_user, paychecks, add, up):
        """$40.00 with $12.99 spent, whose $27.01 went on to a paycheck of bills."""
        first = add(paychecks[3], "40.00", is_envelope=True)
        spend_on_payday(first, "12.99")
        press_carry_forward(seed_user, paychecks[3], paychecks[4])
        kobo = _repeating(seed_user, *paychecks[3:6])

        _stops(
            up, f"plan {first.id} holds money carried", kobo, ids=[kobo.id, first.template_id],
        )

    def test_a_purchase_no_bank_line_shows(self, seed_user, paychecks, add, up):
        """$3.00 he typed, in a paycheck of bills: a payment says the day the bank took it."""
        kobo = _repeating(seed_user, paychecks[4])
        row = add(paychecks[4], "3.00", is_envelope=True)
        spend_on_payday(row, "3.00")
        transaction_service.settle_transaction(row)
        db.session.commit()

        _stops(
            up, f"plan {row.id} would be a bill, and no bank line shows", kobo,
            ids=[kobo.id, row.template_id],
        )

    def test_one_that_goes_with_a_history_of_its_own(self, paychecks, add, up):
        """An answer he changed from the fourth paycheck on."""
        older, newer = add(paychecks[2], "5.00"), add(paychecks[4], "5.00")
        answer_from(older.template, CARRIES, paychecks[3])
        db.session.commit()

        _stops(
            up, "has a history of its own", older.template,
            ids=[older.template_id, newer.template_id],
        )


@pytest.mark.usefixtures("paychecks")
class TestTheRule:
    """One item to a name, asked as a transaction ends."""

    def test_a_second_of_a_name_is_refused_as_it_is_saved(self, seed_user, up):
        """In any letter case, with any spaces, filed or not; until then the two may stand."""
        up()
        kobo = _repeating(seed_user)
        kobo.name = "Kobo Plus"
        for category_id in (kobo.category_id, None):
            kobo.category_id = category_id
            db.session.commit()
            second = make_expense_template(
                db.session, seed_user, name="KOBO  PLUS ", amount="5.00", category_key="Groceries",
            )
            second.category_id = category_id
            db.session.flush()
            with pytest.raises(IntegrityError) as refused:
                db.session.commit()
            db.session.rollback()
            assert constraint_name_from(refused.value) == _RULE

    def test_the_downgrade_takes_it_off_and_leaves_them_joined(self, seed_user, up):
        """Two share a name again, and a joined one is one still."""
        up()
        kobo = _repeating(seed_user)

        run_migration_callable(_MIGRATION.downgrade, db.session)

        again = _repeating(seed_user)
        assert set(_items()) == {kobo.id, again.id}

    def test_the_downgrade_leaves_a_bill_its_two_payments(self, short, up):
        """$6.99 and $3.00, on the one row."""
        up(short.kobo, further=[short.charge])

        run_migration_callable(_MIGRATION.downgrade, db.session)

        assert _items() == {short.kobo.id: {short.bill.id}}
        assert sorted(event.amount for event in events_of(short.bill)) == [
            Decimal("3.00"), Decimal("6.99"),
        ]
