"""A bank line filed under a bill's name is a purchase of its own in that bill's row (step#6532).

One name is one item (ruling#6571), and a bill holds no purchases.  So the line is a plan of the
bill's own item, planned at $0.00 and paid by the line, and the two are one box of the grid
(ruling#7985).  The bill is not touched, and the money comes out of Unplanned as for any purchase.

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned.  Electric repeats at
$120.00 and the bank took $70.00 on Jan 17, which paid it.  A charge of $50.00 on Jan 19 is
something extra, read on Jan 20: Unplanned holds $350.00 - $50.00 = $300.00.  Money back of $50.00
in its place leaves it $350.00 + $50.00 = $400.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, OneTimeAnswerEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.statement_match import Afterwards, MintedEnvelopes, file_new_swipes
from app.services.status_seam import Settlement, recorded_settlement
from tests._another_charge import (
    JAN_19,
    a_line,
    add_charge,
    bank_took,
    left_in_unplanned,
    on_a_card_paid_later,
    paid_at_its_first_charge,
    under_the_name,
)
from tests._carried_envelopes import answer_from
from tests._electric_in_parts import FIFTY, JAN_16, JAN_17, JAN_20, held, stands_at
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import match_on, payment_of, payments_of, purchases_of, unmatched
from tests._filed_lines import add_purchase
from tests._review_pass import a_scope
from tests._statement_rows import a_rule, an_import
from tests._test_helpers import (
    freeze_today,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
    resolved_amount,
)
from tests._undo_outcomes import outcomes

_TWENTY = Decimal("20.00")
_FIFTEEN = Decimal("15.00")
_ZERO = Decimal("0.00")
#: Over two weeks after the bank took Electric, so a line then is asked about no bill.
_FEB_1 = date(2026, 2, 1)


@pytest.fixture(name="books", params=["checking", "card"])
def _books(request, seed_user, seed_periods, monkeypatch):
    """Electric, planned at $120.00 on checking and paid by the bank's $70.00 of Jan 17.

    The line is of checking's statement or of a card's; $350.00 is in Unplanned.
    """
    freeze_today(monkeypatch, JAN_20)
    paid_from = paid_at_its_first_charge if request.param == "checking" else on_a_card_paid_later
    return paid_from(seed_user, seed_periods[1])


@pytest.fixture(name="on_checking")
def _on_checking(seed_user, seed_periods, monkeypatch):
    """The same, of checking's statement."""
    freeze_today(monkeypatch, JAN_20)
    return paid_at_its_first_charge(seed_user, seed_periods[1])


@pytest.fixture(name="on_the_card")
def _on_the_card(seed_user, seed_periods, monkeypatch):
    """The same, of a card's statement."""
    freeze_today(monkeypatch, JAN_20)
    return on_a_card_paid_later(seed_user, seed_periods[1])


def _filed(books, line, **more):
    """File *line* under Electric as something extra, committed; the plan it is."""
    made = add_purchase(
        books.seed_user,
        under_the_name(books.seed_user, line, no_part_of=frozenset({books.bill.id})),
        account=books.account, **more,
    )
    db.session.commit()
    return db.session.get(Transaction, made.transaction_id)


def _paid_at(plan):
    """What the bank took for *plan* and when, money back below zero."""
    return [(one.side.bank_day.day, one.amount) for one in payments_of(plan)]


def _in_electrics_row(books):
    """The plans of the bill's item beside the bill, oldest first."""
    db.session.expire_all()
    return db.session.query(Transaction).filter(
        Transaction.template_id == books.bill.template_id, Transaction.id != books.bill.id,
    ).order_by(Transaction.id).all()


def _as_it_is(books):
    """Electric's bill and its item, as their own pages would find them."""
    db.session.expire_all()
    bill, item = books.bill, books.bill.template
    return (
        bill.version_id, resolved_amount(bill), bill.status_id, bank_took(bill),
        item.version_id, item.name, item.archived_on, item.leftover_setting,
    )


class TestACharge:
    """$50.00 that is no part of the bill."""

    def test_it_is_a_plan_of_its_own_in_the_bills_row(self, books):
        """Planned at $0.00 and paid by the line, from the account the line is on."""
        items, before = db.session.query(TransactionTemplate).count(), _as_it_is(books)

        plan = _filed(books, books.second)

        assert plan.template_id == books.bill.template_id
        assert (plan.id, plan.is_placed) != (books.bill.id, False)
        assert (plan.estimated_amount, resolved_amount(plan)) == (_ZERO, _ZERO)
        assert stands_at(plan, StatusEnum.DONE)
        assert _paid_at(plan) == [(JAN_19, FIFTY)]
        assert payment_of(plan).side.account_id == books.account.id
        assert purchases_of(plan) == EMPTY_TUPLE
        assert plan.one_time_answer_id == ref_cache.one_time_answer_id(
            OneTimeAnswerEnum.COMES_OUT,
        )
        assert left_in_unplanned(books) == Decimal("300.00")
        assert _as_it_is(books) == before
        assert db.session.query(TransactionTemplate).count() == items

    def test_its_match_is_with_the_line(self, books):
        """The line is answered, and the bill's own match is as it was."""
        first = match_on(books.first.id)

        plan = _filed(books, books.second)

        assert match_on(books.second.id).event_refs == {payment_of(plan).ref}
        assert match_on(books.first.id) == first

    def test_it_shows_its_payday_as_its_date(self, books):
        """Nobody said when it was due; the plan is checking's, whatever card paid it."""
        plan = _filed(books, books.second)

        assert plan.account_id == books.seed_user["account"].id
        assert (plan.stated_due_date, plan.due_date) == (None, JAN_16)

    def test_an_archived_bill_stays_archived(self, on_checking):
        """Added under an archived name, it goes on that row."""
        item = on_checking.bill.template
        item.archived_on = JAN_19
        db.session.commit()

        plan = _filed(on_checking, on_checking.second)

        assert plan.template_id == item.id
        assert (item.archived_on, plan.is_deleted) == (JAN_19, False)

    @pytest.mark.parametrize("was_spending_money", [True, False])
    def test_what_the_item_was_that_paycheck_decides(
        self, on_checking, seed_periods, was_spending_money,
    ):
        """Water changes on Jan 30, from spending money to a bill or the other way.

        The $50.00 is of the paycheck before, so what it was then says how it is recorded.
        """
        water = make_expense_template(
            db.session, on_checking.seed_user, amount="40.00", name="Water",
            category_key="Groceries", is_envelope=was_spending_money,
        )
        generate_row_of(water, seed_periods[0])
        answer_from(
            water, LeftoverAnswerEnum.UNPAID_UNTIL_PAID if was_spending_money
            else LeftoverAnswerEnum.CARRIES_OVER, seed_periods[2],
        )
        db.session.commit()

        made = add_purchase(
            on_checking.seed_user,
            under_the_name(on_checking.seed_user, on_checking.second, "Water"),
        )

        plan = db.session.get(Transaction, made.transaction_id)
        assert plan.template_id == water.id
        assert [len(purchases_of(plan)), len(payments_of(plan))] == (
            [1, 0] if was_spending_money else [0, 1]
        )


class TestSeveralLines:
    """Two lines are two plans, and none of them is a bill a later line could be part of."""

    @pytest.mark.parametrize("in_one_press", [True, False])
    def test_each_is_a_plan_of_its_own(self, on_checking, in_one_press):
        """$50.00 and $20.00, in one press of several and in two."""
        twenty = a_line(on_checking, "-20.00", JAN_20)
        press = MintedEnvelopes.none_yet()

        for line in (on_checking.second, twenty):
            _filed(
                on_checking, line,
                minted=press if in_one_press else MintedEnvelopes.none_yet(),
            )

        assert [_paid_at(plan) for plan in _in_electrics_row(on_checking)] == [
            [(JAN_19, FIFTY)], [(JAN_20, _TWENTY)],
        ]
        # 350.00 - 50.00 - 20.00.
        assert left_in_unplanned(on_checking) == Decimal("280.00")

    def test_a_third_is_asked_about_the_bill_alone(self, on_checking):
        """The $50.00 is called Electric and is Paid, and nothing was planned for it."""
        _filed(on_checking, on_checking.second)
        line = a_line(on_checking, "-20.00", JAN_20)

        with pytest.raises(ValidationError, match=(
            r"Electric is also the name of a bill your bank took\..*more of that bill\.$"
        )):
            add_purchase(on_checking.seed_user, under_the_name(on_checking.seed_user, line))

    def test_it_takes_no_other_charge_as_its_own(self, on_checking):
        """A page that named it is told why not."""
        plan = _filed(on_checking, on_checking.second)
        line = a_line(on_checking, "-20.00", JAN_20)

        with pytest.raises(ValidationError, match="Nothing was planned for Electric"):
            add_charge(on_checking.seed_user, line, plan)


class TestMoneyBack:
    """A refund under a bill's name is a payment below zero."""

    def test_on_a_card(self, on_the_card):
        """$50.00 back on the card, which asks about no bill."""
        before = _as_it_is(on_the_card)
        line = a_line(on_the_card, "50.00")

        plan = _filed(on_the_card, line)

        assert plan.template_id == on_the_card.bill.template_id
        assert _paid_at(plan) == [(JAN_19, -FIFTY)]
        assert resolved_amount(plan) == _ZERO
        assert left_in_unplanned(on_the_card) == Decimal("400.00")
        assert _as_it_is(on_the_card) == before

    def test_it_is_read_back_as_it_was_recorded(self, on_the_card):
        """What a save of its note hands on, with its match there and with none."""
        plan = _filed(on_the_card, a_line(on_the_card, "50.00"))

        assert recorded_settlement(plan) == Settlement(-FIFTY, by_a_line=True)


class TestARuleOfTheBillsName:
    """Power Co always goes under Electric: each of its lines is a purchase in Electric's row."""

    def test_it_goes_by_the_name_of_a_one_time_bill_too(self, on_checking):
        """Mower is a one-time bill of $40.00: named by its item, the rule would file nothing."""
        mower = one_off_row_of(
            on_checking.bill.pay_period, name="Mower", amount="40.00",
            user_id=on_checking.seed_user["user"].id, account_id=on_checking.account.id,
            scenario_id=on_checking.seed_user["scenario"].id,
            transaction_type_id=on_checking.bill.transaction_type_id,
            category_id=on_checking.seed_user["categories"]["Groceries"].id,
        )
        rule = a_rule(
            on_checking.seed_user, "Yard Shop", envelope_name="Mower",
            category_id=mower.category_id,
        )
        line = a_line(on_checking, "-20.00", merchant="Yard Shop")

        made = add_purchase(
            on_checking.seed_user, under_the_name(on_checking.seed_user, line, "Mower"),
        )
        db.session.commit()

        assert made.template_id == mower.template_id
        assert (rule.envelope_name, rule.template_id) == ("Mower", None)

    @pytest.fixture(name="later")
    def _later(self, on_checking, monkeypatch):
        """Feb 2, the rule stated, and a later import's three lines of Feb 1."""
        freeze_today(monkeypatch, date(2026, 2, 2))
        on_checking.statement = an_import(on_checking.seed_user)
        on_checking.rule = a_rule(
            on_checking.seed_user, "Power Co", envelope_name="Electric",
            category_id=on_checking.seed_user["categories"]["Groceries"].id,
        )
        on_checking.lines = [
            a_line(on_checking, amount, _FEB_1, merchant="Power Co")
            for amount in ("-50.00", "-20.00", "15.00")
        ]
        return on_checking

    def _file(self, books):
        """File what the import brought, as the import does; how many lines went in."""
        filing = file_new_swipes(a_scope(books.seed_user), books.statement.id)
        db.session.commit()
        assert filing.outcome.refused == EMPTY_TUPLE
        return filing.filed_count

    def test_each_line_is_filed_by_itself(self, later):
        """Two charges and a refund on checking, and the rule still goes by the name."""
        assert self._file(later) == 3

        plans = _in_electrics_row(later)
        assert [_paid_at(plan) for plan in plans] == [
            [(_FEB_1, FIFTY)], [(_FEB_1, _TWENTY)], [(_FEB_1, -_FIFTEEN)],
        ]
        assert {plan.pay_period.start_date for plan in plans} == {date(2026, 1, 30)}
        assert (later.rule.envelope_name, later.rule.template_id) == ("Electric", None)

    def test_the_undo_of_one_leaves_the_rule(self, later):
        """And the item, the bill and the other two."""
        self._file(later)
        before = _as_it_is(later)

        undone = unmatched(match_on(later.lines[0].id))
        db.session.commit()

        assert outcomes(undone) == {Afterwards.REMOVED: [("Electric", -FIFTY)]}
        assert [_paid_at(plan) for plan in _in_electrics_row(later)] == [
            [(_FEB_1, _TWENTY)], [(_FEB_1, -_FIFTEEN)],
        ]
        assert (later.rule.envelope_name, later.rule.template_id) == ("Electric", None)
        assert _as_it_is(later) == before


class TestItsUndo:
    """The plan the match made goes, and nothing else in the row does."""

    def test_the_bill_is_as_it_was(self, books):
        """Its line is free again, and filed again it is a purchase again."""
        before = _as_it_is(books)
        for _again in range(2):
            _filed(books, books.second)

            unmatched(match_on(books.second.id))
            db.session.commit()

            assert _in_electrics_row(books) == EMPTY_LIST
            assert _as_it_is(books) == before
            assert match_on(books.second.id) is None
            assert left_in_unplanned(books) == Decimal("350.00")

    def test_a_refunds(self, on_the_card):
        """Unplanned gives the $50.00 back."""
        line = a_line(on_the_card, "50.00")
        _filed(on_the_card, line)

        undone = unmatched(match_on(line.id))
        db.session.commit()

        assert outcomes(undone) == {Afterwards.REMOVED: [("Electric", FIFTY)]}
        assert left_in_unplanned(on_the_card) == Decimal("350.00")

    def test_the_bills_own_match_undone_leaves_the_charge(self, on_checking):
        """The $70.00 is undone: Electric is the $120.00 he typed, and the $50.00 stays."""
        plan = _filed(on_checking, on_checking.second)

        unmatched(match_on(on_checking.first.id))
        db.session.commit()

        assert held(on_checking.bill) == [(JAN_17, Decimal("120.00"))]
        assert _paid_at(plan) == [(JAN_19, FIFTY)]


def test_a_bill_waiting_to_be_paid_is_beside_it(on_checking, seed_periods):
    """Electric's next bill is still to come, and a charge of its paycheck leaves it so."""
    waiting = generate_row_of(on_checking.bill.template, seed_periods[0])
    db.session.commit()

    _filed(on_checking, on_checking.second)

    assert stands_at(waiting, StatusEnum.PROJECTED)
    assert resolved_amount(waiting) == Decimal("120.00")
