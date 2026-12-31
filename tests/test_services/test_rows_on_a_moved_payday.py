"""
Shekel Budget App -- where each row goes when one payday is put on another day

Step#7747, its task#7792.  Paydays are every second Friday from Jan 2 to May 8, and the
paycheck of Jan 30 really came on Thursday, Jan 29: its owner says so on Feb 2.  The paycheck is
the same one, so nothing filed in it leaves it by that alone; what is dated by the payday takes
its new day, and what has a day of its own is in the paycheck that holds that day now.

Every case is over a bill and over a transfer where the two differ by nothing but their kind.
"""

from contextlib import suppress
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, PeriodPlacementEnum, RecurrenceUnitEnum
from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.models.transfer import Transfer
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext, balance_at, cash_balance_at
from app.services.definition_accounts import NO_GOALS, accounts_of, moved, write_accounts
from app.services.pay_calendar import calendar_for
from app.services.pay_period_admin import payday_put_on
from app.services.paycheck_leftover_service import choose_for_the_paycheck
from app.services.recurrence import reauthor_rule, recurrence_spec
from app.services.spending_report_service import SpendingWindow, compute_spending_report
from tests._cadences import EVERY_PERIOD, MONTHLY
from tests._card_payments import (
    cancel_payment,
    generated_on_a_fresh_pass,
    type_over_payment,
)
from tests._card_terms import a_visa, named_card
from tests._events import event_of, paid, reopened, transferred
from tests._every_balance import every_balance
from tests._moved_paydays import put_payday_on
from tests._recurring_items import (
    every_row_of,
    fund_from,
    monthly_bill,
    monthly_item,
    recurring_item,
    repeating_transfer,
    row_answering,
    schedule_of,
)
from tests._test_helpers import (
    LoanSpec,
    add_txn,
    bare_expense_template,
    cancelled_by_hand,
    create_loan_account,
    create_transfer,
    freeze_today,
    insert_trueup_event,
    make_cadence_rule,
    make_income_template,
    state_template_price,
)
from tests._typed_balances import true_up_card

#: A day of 2026, by its month.
_jan, _feb, _mar = (partial(date, 2026, month) for month in (1, 2, 3))

pytestmark = pytest.mark.usefixtures("seed_periods")


class _Typed(NamedTuple):
    """A balance typed between Jan 30 and the day its payday goes to, and what is owed after."""

    now: date
    typed_on: date
    owes: str


@pytest.fixture(name="on_feb_2", autouse=True)
def _on_feb_2(monkeypatch):
    """Today is Feb 2, inside Jan 30's paycheck."""
    freeze_today(monkeypatch, _feb(2))


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which kind of row the case is over."""
    return request.param


def _by_paycheck(seed_user, kind, starts_on=_jan(2), **rule):
    """A $100.00 *kind* every paycheck from *starts_on*, its rows generated and committed."""
    return recurring_item(seed_user, kind, EVERY_PERIOD, starts_on, "100.00", **rule)


def _pay(row, on=None):
    """Press Paid on *row*, a bill or a transfer, and commit."""
    (transferred if isinstance(row, Transfer) else paid)(row, on=on)
    db.session.commit()


def _put(seed_user, payday, now):
    """Put *payday*'s paycheck on *now*."""
    return put_payday_on(seed_user["user"].id, payday, now)


def _dates(row):
    """The date *row* answers, the day it is due, the day its schedule gave it: read back."""
    db.session.refresh(row)
    return row.occurs_on, row.due_date, row.first_due_on


def _all_on(day):
    """:func:`_dates` of a row whose every date is *day*."""
    return day, day, day


def _paycheck(row):
    """The payday of the paycheck *row* is in, read back."""
    db.session.expire_all()
    return row.payday


def _in_order(definition):
    """``[(date, day due, its paycheck's payday)]`` of *definition*'s rows, by place."""
    rows = sorted(every_row_of(definition).values(), key=lambda row: row.place_in_line)
    return [(row.occurs_on, row.due_date, row.payday) for row in rows]


def _charged_every_paycheck(seed_user, card, price, *, is_envelope=False):
    """A bill of *price* on *card* every paycheck from Jan 2, its rows generated."""
    bill = bare_expense_template(
        db.session, seed_user, name="Phone", account=card, is_envelope=is_envelope,
    )
    state_template_price(bill, Decimal(price), effective_on=_jan(2))
    make_cadence_rule(bill, EVERY_PERIOD, starts_on=_jan(2))
    db.session.commit()
    return generated_on_a_fresh_pass(
        seed_user, recurrence_engine.generate_for_template, bill,
    )


def _owed(seed_user, card, day):
    """What *card* owes at the end of *day*, read afresh."""
    db.session.expire_all()
    return -cash_balance_at(card, BalanceContext.build(seed_user["user"].id), day)


class TestARowOnThePayday:
    """It takes the payday's new day, and the rows of every other payday stay."""

    @pytest.mark.parametrize("now", [_jan(29), _jan(31)])
    def test_an_unpaid_one_moves_and_no_other_does(self, seed_user, kind, now):
        """Jan 30's $100.00 is due on *now*; the other nine are as they were."""
        definition = _by_paycheck(seed_user, kind)
        before = _in_order(definition)

        _put(seed_user, _jan(30), now)

        assert _in_order(definition) == [*before[:2], (now, now, now), *before[3:]]

    def test_received_pay_keeps_its_money_and_its_day(self, seed_user, seed_periods):
        """$2,000.00 received Jan 29 is due Jan 29, and moved back it is as it began."""
        pay = make_income_template(db.session, seed_user, "2000.00")
        db.session.commit()
        generated_on_a_fresh_pass(seed_user, recurrence_engine.generate_for_template, pay)
        row = row_answering(pay, _jan(30))
        _pay(row, on=_jan(29))
        balances = every_balance(seed_user, seed_periods)

        _put(seed_user, _jan(30), _jan(29))
        assert _dates(row) == _all_on(_jan(29))
        assert _paycheck(row) == _jan(29)
        assert event_of(row).happened_on == _jan(29)

        _put(seed_user, _jan(29), _jan(30))
        assert _dates(row) == _all_on(_jan(30))
        assert every_balance(seed_user, seed_periods) == balances

    def test_paid_before_or_after_it_reads_the_same(self, seed_user, kind):
        """Paid and then moved, or moved and then paid: one set of dates."""
        first = _by_paycheck(seed_user, kind)
        row = row_answering(first, _jan(30))
        _pay(row, on=_jan(29))
        _put(seed_user, _jan(30), _jan(29))
        paid_first = _dates(row), row.payday, row.status_id
        reopened(row)
        db.session.commit()
        _put(seed_user, _jan(29), _jan(30))

        _put(seed_user, _jan(30), _jan(29))
        _pay(row, on=_jan(29))

        assert (_dates(row), row.payday, row.status_id) == paid_first
        assert paid_first[0] == _all_on(_jan(29))

    def test_a_cancelled_one_and_a_hidden_one_move_too(self, seed_user, kind):
        """Neither is owed, and each is still the payday's."""
        definition = _by_paycheck(seed_user, kind)
        cancelled, hidden = (row_answering(definition, day) for day in (_jan(30), _feb(13)))
        if kind == "transfer":
            cancel_payment(cancelled)
        else:
            cancelled_by_hand(db.session, cancelled)
        hidden.is_deleted = True
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))
        _put(seed_user, _feb(13), _feb(12))

        assert _dates(cancelled) == _all_on(_jan(29))
        assert _dates(hidden) == _all_on(_feb(12))

    def test_a_paid_one_stays_on_the_account_it_was_paid_from(self, seed_user):
        """Its item is on another account from Jan 29 on, and the $100.00 left checking."""
        bill = _by_paycheck(seed_user, "bill")
        row = row_answering(bill, _jan(30))
        _pay(row, on=_jan(30))
        bill.newest_account_id = a_visa(seed_user).id
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == _all_on(_jan(29))
        assert row.account_id == seed_user["account"].id

    def test_a_day_its_owner_gave_it_stands(self, seed_user, kind):
        """Due Feb 5 by its owner's word: only the payday it answers is another day."""
        row = row_answering(_by_paycheck(seed_user, kind), _jan(30))
        row.stated_due_date, row.is_override = _feb(5), True
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == (_jan(29), _feb(5), _jan(29))
        assert _paycheck(row) == _jan(29)

    def test_one_put_in_another_paycheck_by_hand_stays_in_it(
        self, seed_user, seed_periods, kind,
    ):
        """Jan 30's, moved to Feb 13's paycheck, is in it still and answers Jan 29."""
        row = row_answering(_by_paycheck(seed_user, kind), _jan(30))
        row.pay_period_id, row.is_override = seed_periods[3].id, True
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == _all_on(_jan(29))
        assert _paycheck(row) == _feb(13)

    def test_one_given_a_price_of_its_own_moves_with_the_others(self, seed_user):
        """$75.00 typed on Jan 30's alone is $75.00 due Jan 29, marked as changed still."""
        row = row_answering(_by_paycheck(seed_user, "transfer"), _jan(30))
        type_over_payment(row, "75.00")

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == _all_on(_jan(29))
        assert (row.amount, row.is_override) == (Decimal("75.00"), True)


class TestARowOnADayOfItsOwn:
    """Its day stands, and its paycheck is the one that holds that day."""

    @pytest.mark.parametrize("is_paid", [False, True])
    def test_it_goes_to_the_paycheck_that_holds_its_day_now(self, seed_user, kind, is_paid):
        """Due the 29th, in Jan 16's paycheck until Jan 29 is a payday itself."""
        row = row_answering(monthly_item(seed_user, kind, _jan(29)), _jan(29))
        if is_paid:
            _pay(row, on=_jan(29))
        assert _paycheck(row) == _jan(16)

        _put(seed_user, _jan(30), _jan(29))
        assert _dates(row) == _all_on(_jan(29))
        assert _paycheck(row) == _jan(29)

        _put(seed_user, _jan(29), _jan(30))
        assert _paycheck(row) == _jan(16)

    @pytest.mark.parametrize("is_paid", [False, True])
    def test_a_monthly_one_due_on_the_old_payday_is_not_the_paydays(
        self, seed_user, kind, is_paid,
    ):
        """Due the 30th, paid or not: due the 30th still, in the same paycheck."""
        row = row_answering(monthly_item(seed_user, kind, _jan(30)), _jan(30))
        if is_paid:
            _pay(row, on=_jan(30))

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == _all_on(_jan(30))
        assert _paycheck(row) == _jan(29)

    @pytest.mark.parametrize("is_paid", [False, True])
    def test_so_is_one_whose_item_repeated_by_paycheck_before(self, seed_user, kind, is_paid):
        """Every paycheck through Jan 16's, then monthly on the 30th: due Jan 30 still."""
        definition = _by_paycheck(seed_user, kind)
        rule = definition.recurrence_rule
        reauthor_rule(rule, replace(
            recurrence_spec(rule), unit=RecurrenceUnitEnum.MONTH, starts_on=_jan(30),
            starts_at_place=3,
        ), calendar_for(definition.user_id))
        db.session.commit()
        by_paycheck, monthly = (row_answering(definition, day) for day in (_jan(16), _jan(30)))
        if is_paid:
            _pay(by_paycheck, on=_jan(16))
            _pay(monthly, on=_jan(30))

        _put(seed_user, _jan(30), _jan(29))
        _put(seed_user, _jan(16), _jan(15))

        assert _dates(monthly) == _all_on(_jan(30))
        assert _dates(by_paycheck) == _all_on(_jan(15))

    def test_what_was_chosen_for_its_money_left_over_goes_with_it(self, seed_user):
        """This one paycheck's goes back to checking, wherever the envelope is filed."""
        water = bare_expense_template(
            db.session, seed_user, name="Water", is_envelope=True,
        )
        make_cadence_rule(water, MONTHLY, starts_on=_jan(29))
        db.session.commit()
        row = row_answering(generated_on_a_fresh_pass(
            seed_user, recurrence_engine.generate_for_template, water,
        ), _jan(29))
        goes_back = ref_cache.leftover_answer_id(LeftoverAnswerEnum.BACK_TO_CHECKING)
        choose_for_the_paycheck(row, goes_back)
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))

        assert _paycheck(row) == _jan(29)
        assert row.leftover_choice.leftover_answer_id == goes_back

    def test_one_put_in_its_paycheck_by_hand_stays_there(self, seed_user, seed_periods, kind):
        """Due the 29th and put in Feb 13's paycheck: in it still."""
        row = row_answering(monthly_item(seed_user, kind, _jan(29)), _jan(29))
        row.pay_period_id, row.is_override = seed_periods[3].id, True
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == _all_on(_jan(29))
        assert _paycheck(row) == _feb(13)


class TestARowThatWaitsForTheNextPayday:
    """Dated the 30th and paid by the first payday on or after it, so due on that payday."""

    @pytest.fixture(name="row")
    def _row(self, seed_user, kind):
        """January's, dated Jan 30, due on Jan 30's payday and in its paycheck."""
        definition = monthly_item(seed_user, kind, _jan(30))
        fund_from(definition, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)
        row = row_answering(definition, _jan(30))
        assert (_dates(row), _paycheck(row)) == (_all_on(_jan(30)), _jan(30))
        return row

    def test_unpaid_it_waits_for_the_next(self, seed_user, row):
        """No payday on or after Jan 30 before Feb 13's, so that one pays it."""
        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == (_jan(30), _feb(13), _feb(13))
        assert _paycheck(row) == _feb(13)

    def test_paid_it_is_in_the_paycheck_that_paid_it(self, seed_user, row):
        """Due on that paycheck's payday, which is Jan 29 now."""
        _pay(row, on=_jan(30))

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(row) == (_jan(30), _jan(29), _jan(29))
        assert _paycheck(row) == _jan(29)


class TestALimitOfSoManyAMonth:
    """Twice a month: Jan 2, Jan 16, Feb 13, Feb 27, Mar 13.  Jan 30 becomes Feb 1."""

    def test_unpaid_rows_go_to_the_paydays_the_limit_gives_them(self, seed_user, kind):
        """February's two are its first two paydays, now Feb 1 and Feb 13."""
        definition = _by_paycheck(seed_user, kind, max_per_month=2)
        assert [day for day, _due, _payday in _in_order(definition)][:5] == [
            _jan(2), _jan(16), _feb(13), _feb(27), _mar(13),
        ]

        _put(seed_user, _jan(30), _feb(1))

        assert _in_order(definition)[:5] == [
            _all_on(day) for day in (_jan(2), _jan(16), _feb(1), _feb(13), _mar(13))
        ]

    def test_one_paid_stays_in_the_paycheck_that_paid_it(self, monkeypatch, seed_user, kind):
        """Feb 13's, paid, is not carried back to a paycheck it was not paid from."""
        definition = _by_paycheck(seed_user, kind, max_per_month=2)
        row = row_answering(definition, _feb(13))
        freeze_today(monkeypatch, _feb(13))
        _pay(row, on=_feb(13))

        _put(seed_user, _jan(30), _feb(1))

        assert _dates(row) == _all_on(_feb(13))
        assert _paycheck(row) == _feb(13)


class TestAChargeOnACard:
    """$300.00 on the card each payday, and $800.00 typed as what the card owes."""

    @pytest.fixture(name="card")
    def _card(self, seed_user):
        """The card, owing nothing on Jan 2."""
        return a_visa(seed_user)

    @pytest.fixture(name="charge")
    def _charge(self, seed_user, card):
        """Jan 30's."""
        return row_answering(_charged_every_paycheck(seed_user, card, "300.00"), _jan(30))

    def test_with_no_balance_typed_between_it_takes_the_new_day(self, seed_user, charge):
        """Nothing was typed on Jan 29, so its day decides nothing."""
        _put(seed_user, _jan(30), _jan(29))

        assert _dates(charge) == _all_on(_jan(29))

    def test_one_the_balance_was_typed_without_is_still_owed_on_top(
        self, seed_user, card, charge,
    ):
        """$800.00 typed Jan 29: due Jan 29 it would be read as inside it, and never paid.

        So it is due Jan 30 still, and the card owes 800.00 + 300.00 = $1,100.00.
        """
        true_up_card(card, "800.00", _jan(29))
        assert _owed(seed_user, card, _feb(1)) == Decimal("1100.00")

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(charge) == (_jan(29), _jan(30), _jan(29))
        assert _paycheck(charge) == _jan(29)
        assert _owed(seed_user, card, _feb(1)) == Decimal("1100.00")
        assert charge.is_override is False

    def test_one_the_balance_holds_is_not_owed_twice(self, seed_user, card, charge):
        """$800.00 typed Jan 30 holds the $300.00; the payday goes to Jan 31.

        Due Jan 31 it would be owed on top, $1,100.00.
        """
        true_up_card(card, "800.00", _jan(30))

        _put(seed_user, _jan(30), _jan(31))

        assert _dates(charge) == (_jan(31), _jan(30), _jan(31))
        assert _owed(seed_user, card, _feb(1)) == Decimal("800.00")

    def test_one_put_back_onto_the_card_before_comes_onto_it_today(self, seed_user, card, charge):
        """On the store card until Jan 28 and this one since; the payday goes to Jan 28.

        What was typed for the store card since then was typed without it, so it is due there
        on Feb 2, the day of the press, as a charge moved from one card to another is.
        """
        store, bill = named_card(seed_user, "Store card"), charge.template
        on_this_one = accounts_of(bill)
        on_the_store_card = moved(
            on_this_one, on_this_one.newest._replace(account_id=store.id), None,
        )
        write_accounts(bill, moved(on_the_store_card, on_this_one.newest, _jan(29)), NO_GOALS)
        fund_from(bill, PeriodPlacementEnum.CONTAINING_DATE)
        row = row_answering(bill, _jan(30))
        assert (row.account_id, row.on_card_from) == (card.id, _jan(30))

        _put(seed_user, _jan(30), _jan(28))

        assert _dates(row) == (_jan(28), _feb(2), _jan(28))
        assert (row.account_id, row.on_card_from) == (store.id, _feb(2))

    @pytest.mark.parametrize("days", [(_jan(30), _jan(29)), (_jan(29), _jan(30))])
    def test_one_the_balance_holds_on_either_day_takes_the_new_one(
        self, seed_user, card, charge, days,
    ):
        """$800.00 typed on the later of the two days holds a charge due on the earlier too."""
        was, now = days
        _put(seed_user, _jan(30), was)
        true_up_card(card, "800.00", _jan(30))

        _put(seed_user, was, now)

        assert _dates(charge) == _all_on(now)
        assert _owed(seed_user, card, _feb(1)) == Decimal("800.00")

    @pytest.mark.parametrize("case", [
        _Typed(_jan(29), _jan(29), "1100.00"), _Typed(_jan(31), _jan(30), "800.00"),
    ])
    def test_a_save_of_its_item_leaves_the_day_it_kept(self, seed_user, card, charge, case):
        """The pass every save of the item runs dates it again, and keeps Jan 30.

        One held to the day by its mark is what that save asks its owner about.
        """
        true_up_card(card, "800.00", case.typed_on)
        _put(seed_user, _jan(30), case.now)

        with suppress(RecurrenceConflict):
            recurrence_engine.regenerate_for_template(
                charge.template, schedule_of(seed_user["user"].id), seed_user["scenario"].id,
            )
        db.session.commit()

        assert _dates(charge) == (case.now, _jan(30), case.now)
        assert _owed(seed_user, card, _feb(1)) == Decimal(case.owes)

    def test_a_paid_one_keeps_its_day_too(self, seed_user, card, charge):
        """Marked unpaid afterwards it is owed on top of the $800.00, as it was before."""
        _pay(charge, on=_jan(30))
        true_up_card(card, "800.00", _jan(29))

        _put(seed_user, _jan(30), _jan(29))
        assert _dates(charge) == (_jan(29), _jan(30), _jan(29))
        assert charge.is_override is False

        reopened(charge)
        db.session.commit()
        assert _owed(seed_user, card, _feb(1)) == Decimal("1100.00")

    def test_an_envelope_takes_the_new_day_whatever_was_typed(self, seed_user, card):
        """Money not spent yet has no day, so no balance of the card holds it."""
        gas = row_answering(
            _charged_every_paycheck(seed_user, card, "80.00", is_envelope=True), _jan(30),
        )
        true_up_card(card, "800.00", _jan(29))
        owed = _owed(seed_user, card, _feb(13))

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(gas) == _all_on(_jan(29))
        assert _owed(seed_user, card, _feb(13)) == owed

    def test_one_that_came_onto_the_card_on_the_payday_moves(self, seed_user, card):
        """Its day on the card was a copy of the payday: kept, it would be due Jan 30."""
        charge = row_answering(_charged_every_paycheck(seed_user, card, "300.00"), _jan(30))
        assert charge.on_card_from == _jan(30)

        _put(seed_user, _jan(30), _jan(29))

        assert (_dates(charge), charge.on_card_from) == (_all_on(_jan(29)), _jan(29))

    @pytest.mark.parametrize("came", [_jan(30), _feb(1)])
    def test_and_from_a_day_ahead_back_to_one_that_has_passed(self, seed_user, card, charge, came):
        """Put on Feb 4 on Feb 2, by mistake or as planned, and then on the day it came.

        A row that comes onto a card today is due no earlier than today, but this one's day was
        the payday's all along.  Due Feb 2, the day of the press, it would be missing from what
        the card owes until then.  The card owed nothing on Jan 2, that day's own $300.00 in it,
        so it owes Jan 16's $300.00 the day before and 300.00 + 300.00 = $600.00 on the day.
        """
        _put(seed_user, _jan(30), _feb(4))
        assert (_dates(charge), charge.on_card_from) == (_all_on(_feb(4)), _feb(4))

        _put(seed_user, _feb(4), came)

        assert (_dates(charge), charge.on_card_from) == (_all_on(came), came)
        assert [_owed(seed_user, card, day) for day in (came - timedelta(days=1), came)] == [
            Decimal("300.00"), Decimal("600.00"),
        ]

    @pytest.mark.parametrize("case", [
        _Typed(_jan(29), _jan(29), "850.00"), _Typed(_jan(31), _jan(30), "800.00"),
    ])
    def test_an_undated_one_time_charge_is_counted_as_it_was(
        self, seed_user, seed_periods, card, case,
    ):
        """$50.00 nobody gave a day, due on its payday; $800.00 typed without it, or with it."""
        charge = add_txn(
            db.session, seed_user, seed_periods[2], "Shoes", "50.00", account=card,
        )
        db.session.commit()
        true_up_card(card, "800.00", case.typed_on)
        assert _owed(seed_user, card, _feb(1)) == Decimal(case.owes)

        _put(seed_user, _jan(30), case.now)

        assert _dates(charge)[1] == _jan(30)
        assert _owed(seed_user, card, _feb(1)) == Decimal(case.owes)

    def test_an_undated_one_with_no_balance_between_follows_by_itself(
        self, seed_user, seed_periods, card,
    ):
        """Nothing is written on it: it is due on its payday whatever day that is."""
        charge = add_txn(
            db.session, seed_user, seed_periods[2], "Shoes", "50.00", account=card,
        )
        db.session.commit()

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(charge) == (None, _jan(29), None)
        assert charge.stated_due_date is None


class TestAPaymentIntoACard:
    """$200.00 to the card each payday, $800.00 typed for the card on Jan 29."""

    @pytest.fixture(name="card")
    def _card(self, seed_user):
        """The card, owing nothing on Jan 2."""
        return a_visa(seed_user)

    @pytest.fixture(name="payment")
    def _payment(self, seed_user, card):
        """Jan 30's."""
        return row_answering(generated_on_a_fresh_pass(
            seed_user, transfer_recurrence.generate_for_template,
            repeating_transfer(
                seed_user, card, "200.00", EVERY_PERIOD, "Pay the Visa", starts_on=_jan(2),
            ),
        ), _jan(30))

    def test_unpaid_it_takes_the_new_day(self, seed_user, card, payment):
        """It is inside no typed balance until it is marked paid (ruling#6516)."""
        true_up_card(card, "800.00", _jan(29))
        owed = _owed(seed_user, card, _feb(13))

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(payment) == _all_on(_jan(29))
        assert _owed(seed_user, card, _feb(13)) == owed

    def test_paid_it_keeps_its_day(self, seed_user, card, payment):
        """The balance of Jan 29 was typed before the payment of Jan 30."""
        _pay(payment, on=_jan(30))
        true_up_card(card, "800.00", _jan(29))
        owed = _owed(seed_user, card, _feb(1))

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(payment) == (_jan(29), _jan(30), _jan(29))
        assert _owed(seed_user, card, _feb(1)) == owed
        assert payment.is_override is False


class TestAPaymentIntoALoan:
    """$500.00 to a loan with no interest each payday, $10,000.00 typed for it."""

    @pytest.fixture(name="loan")
    def _loan(self, seed_user):
        """The loan, begun Jan 1."""
        return create_loan_account(seed_user, db.session, LoanSpec(
            principal=Decimal("12000.00"), rate=Decimal("0.00000"),
        ))

    @pytest.fixture(name="payment")
    def _payment(self, seed_user, loan):
        """Jan 30's."""
        return row_answering(generated_on_a_fresh_pass(
            seed_user, transfer_recurrence.generate_for_template,
            repeating_transfer(
                seed_user, loan, "500.00", EVERY_PERIOD, "Pay the loan", starts_on=_jan(16),
            ),
        ), _jan(30))

    @staticmethod
    def _owes(seed_user, loan, day):
        """What *loan* owes at the end of *day*, read afresh."""
        db.session.expire_all()
        return abs(balance_at(loan, BalanceContext.build(seed_user["user"].id), day))

    @staticmethod
    def _type(loan, on):
        """Say *loan* owes $10,000.00 on *on*."""
        insert_trueup_event(loan.loan_params, Decimal("10000.00"), on)
        db.session.commit()

    @pytest.mark.parametrize("case", [
        _Typed(_jan(29), _jan(29), "9500.00"), _Typed(_jan(31), _jan(30), "10000.00"),
    ])
    def test_a_balance_typed_between_keeps_a_paid_ones_day(
        self, seed_user, loan, payment, case,
    ):
        """Typed the day before the payment, the loan owes 10,000.00 - 500.00 after it.

        Typed the day of it, the $10,000.00 has the payment in it already.
        """
        _pay(payment, on=_jan(30))
        self._type(loan, case.typed_on)
        assert self._owes(seed_user, loan, _feb(2)) == Decimal(case.owes)

        _put(seed_user, _jan(30), case.now)

        assert _dates(payment) == (case.now, _jan(30), case.now)
        assert payment.is_override is False
        assert self._owes(seed_user, loan, _feb(2)) == Decimal(case.owes)

    @pytest.mark.parametrize("now, typed_on", [
        (_jan(29), _jan(29)), (_jan(31), _jan(30)),
    ])
    def test_and_an_unpaid_ones(self, loan, payment, now, typed_on):
        """Marked as changed by hand, so no later save of its item dates it again."""
        self._type(loan, typed_on)

        put_payday_on(payment.user_id, _jan(30), now)

        assert _dates(payment) == (now, _jan(30), now)
        assert payment.is_override is True

    def test_with_none_typed_between_it_takes_the_new_day(self, seed_user, loan, payment):
        """$10,000.00 typed Jan 28 is before both days."""
        self._type(loan, _jan(28))

        _put(seed_user, _jan(30), _jan(29))

        assert _dates(payment) == _all_on(_jan(29))

    def test_an_undated_one_time_payment_is_counted_as_it_was(
        self, seed_user, seed_periods, loan,
    ):
        """$500.00 nobody gave a day, paid, and $10,000.00 typed on Jan 29."""
        payment = create_transfer(
            seed_user, seed_user["account"], loan, seed_periods[2], Decimal("500.00"),
        )
        _pay(payment, on=_jan(30))
        self._type(loan, _jan(29))
        owed = self._owes(seed_user, loan, _feb(2))

        _put(seed_user, _jan(30), _jan(29))

        assert self._owes(seed_user, loan, _feb(2)) == owed


def test_a_paid_bill_and_an_undated_one_change_month_together(seed_user, seed_periods):
    """Jan 30 becomes Feb 1: $100.00 and $50.00 are February's spending, neither January's."""
    row = row_answering(_by_paycheck(seed_user, "bill"), _jan(30))
    _pay(row, on=_jan(30))
    _pay(add_txn(db.session, seed_user, seed_periods[2], "Shoes", "50.00"), on=_jan(30))

    def spent(month):
        """What the Spending page says was spent in *month* of 2026."""
        return compute_spending_report(
            BalanceContext.build(seed_user["user"].id),
            SpendingWindow(window_type="month", year=2026, month=month), user_settings=None,
        ).hero.spent_total

    before = spent(1), spent(2)
    _put(seed_user, _jan(30), _feb(1))
    after = spent(1), spent(2)

    assert after == (before[0] - Decimal("150.00"), before[1] + Decimal("150.00"))


def test_a_bill_hidden_with_its_item_comes_back_on_the_new_payday(auth_client, seed_user):
    """$80.00 on the card, its item archived, the payday moved, and the item brought back."""
    card = a_visa(seed_user)
    bill = _charged_every_paycheck(seed_user, card, "80.00")
    row_id = row_answering(bill, _feb(13)).id
    assert auth_client.post(f"/templates/{bill.id}/archive").status_code == 302

    _put(seed_user, _feb(13), _feb(12))
    assert auth_client.post(f"/templates/{bill.id}/unarchive").status_code == 302

    row = every_row_of(bill)[row_id]
    assert row.is_deleted is False
    assert _dates(row) == _all_on(_feb(12))


def test_nothing_is_planned_where_no_payday_moves(seed_user):
    """The same day given again: no row is dated, filed or marked."""
    monthly_bill(seed_user, seed_user["account"], _jan(29))
    _by_paycheck(seed_user, "transfer")

    owner = seed_user["user"].id
    paycheck = calendar_for(owner).span_containing(_jan(30)).period_id

    plan = payday_put_on(owner, paycheck, _jan(30)).lines

    assert (plan.rows, plan.bills, plan.rules, plan.answers) == ((), (), (), ())
