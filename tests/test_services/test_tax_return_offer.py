"""Counting the tax refunds in checking from the Taxes tab's offer (step#7648).

``tests/_tax_returns.py`` works out the filer's figures by hand; forty saved paychecks end on
2027-07-15.  The seeded owner's records open in 2024, before the job's first payday: a case about
the records' own first year opens them where it says (:func:`_records_from`).
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.category import Category
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.category_service import category_named
from app.services.cash_ledger import amounts_by_key
from app.services.one_off import OneOffToPlace, item_for
from app.services.tax_return_items import live_items
from app.services.tax_return_offer import count_refunds, refund_offer
from tests._empty import EMPTY_LIST
from tests._events import payment_of, shown
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2026,
    STATE_2027,
    record,
    row_of,
    tax_return_item,
    the_four,
    years_of_pay,
)
from tests._test_helpers import (
    freeze_today,
    leftover_answer_for,
    make_full_year_periods,
    make_tax_profile,
    rebuild_calendar,
)

_REFUND = TxnTypeEnum.INCOME
_OWED = TxnTypeEnum.EXPENSE
_BEFORE = date(2026, 11, 20)


@pytest.fixture(name="today", params=[_BEFORE])
def _today(monkeypatch, request):
    """The day the test is on: late in 2026 but where the case says another."""
    freeze_today(monkeypatch, request.param)
    return request.param


@pytest.fixture(name="job")
def _job(today, seed_user):
    """The filer's job, with forty paychecks saved, today held first."""
    assert today
    return years_of_pay(seed_user, saved=40)


def _records_from(owner, first_payday):
    """The filer's job, with every record of the owner's opening on *first_payday*, committed."""
    rebuild_calendar(owner["user"].id, first_payday, 40, 14)
    make_tax_profile(
        owner, filing_status_name="married_jointly", pay="4000.00",
        first_payday=first_payday, extra_withholding=Decimal("5.00"),
    )
    db.session.commit()


def _pass_of(owner):
    """A read pass of its own, over what is committed."""
    db.session.expire_all()
    return BalanceContext.build(owner["user"].id)


def _offer(owner, picked=None):
    """What the owner is offered, in their checking."""
    return refund_offer(_pass_of(owner), owner["account"], picked)


def _offered(owner, picked=None):
    """``[(the return, its day, its tax year, what it comes to)]`` of what is offered."""
    return [
        (one.kind, one.day, one.year, one.refund) for one in _offer(owner, picked).choices
    ]


def _say_yes(owner, picked=None):
    """Count what is offered, committed."""
    ctx = _pass_of(owner)
    count_refunds(refund_offer(ctx, owner["account"], picked), ctx)
    db.session.commit()


def _archived(client, item):
    """Archive *item* by its own button."""
    assert client.post(f"/templates/{item.id}/archive").status_code == 302


class TestTheDaysItOpensOn:
    """Each refund's next usual day still to come, March 15 and April 15."""

    @pytest.mark.parametrize("today, offered, last", [
        pytest.param(
            _BEFORE,
            [(FEDERAL, date(2027, 3, 15), 2026, FEDERAL_2026),
             (STATE, date(2027, 4, 15), 2026, STATE_2026)],
            date(2027, 12, 31), id="the year before",
        ),
        pytest.param(
            date(2027, 3, 15),
            [(FEDERAL, date(2027, 3, 15), 2026, FEDERAL_2026),
             (STATE, date(2027, 4, 15), 2026, STATE_2026)],
            date(2028, 12, 31), id="the day itself",
        ),
        pytest.param(
            date(2027, 3, 16),
            [(FEDERAL, date(2028, 3, 15), 2027, -FEDERAL_OWED_2027),
             (STATE, date(2027, 4, 15), 2026, STATE_2026)],
            date(2028, 12, 31), id="federal's day gone",
        ),
        pytest.param(
            date(2027, 4, 16),
            [(FEDERAL, date(2028, 3, 15), 2027, -FEDERAL_OWED_2027),
             (STATE, date(2028, 4, 15), 2027, STATE_2027)],
            date(2028, 12, 31), id="both days gone",
        ),
    ], indirect=["today"])
    @pytest.mark.usefixtures("job")
    def test_the_next_one_that_can_be_worked_out(self, seed_user, today, offered, last):
        """The day says the tax year, and the year what it comes to."""
        assert _offered(seed_user) == offered
        offer = _offer(seed_user)
        assert offer.days == (today, last)
        assert offer.year_not_worked_out is None
        assert not offer.is_refused

    @pytest.mark.parametrize("today", [date(2027, 3, 2)], indirect=True)
    def test_one_that_came_early_is_passed_over(self, seed_user, job, auth_client):
        """Received on March 1 and then archived: the next is 2027's, not the same one again."""
        assert job
        refund = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        record(row_of(refund), "125.00", date(2027, 3, 1))
        _archived(auth_client, refund)

        assert _offered(seed_user) == [
            (FEDERAL, date(2028, 3, 15), 2027, -FEDERAL_OWED_2027),
            (STATE, date(2027, 4, 15), 2026, STATE_2026),
        ]

    @pytest.mark.usefixtures("today")
    @pytest.mark.parametrize("today", [date(2026, 2, 1)], indirect=True)
    def test_a_year_before_the_records_is_passed_over(self, seed_user):
        """March 15, 2026 would settle 2025, and the records hold no payday of it."""
        _records_from(seed_user, date(2026, 1, 2))

        assert _offered(seed_user) == [
            (FEDERAL, date(2027, 3, 15), 2026, FEDERAL_2026),
            (STATE, date(2027, 4, 15), 2026, STATE_2026),
        ]

    @pytest.mark.usefixtures("today")
    def test_a_year_waiting_for_a_pay_stub_is_waited_for(self, seed_user):
        """The records open on 2026-03-13, inside the year, and no stub says what came before."""
        _records_from(seed_user, date(2026, 3, 13))

        assert _offered(seed_user) == [
            (FEDERAL, date(2027, 3, 15), 2026, None), (STATE, date(2027, 4, 15), 2026, None),
        ]
        assert _offer(seed_user).year_not_worked_out == 2026


class TestWhatIsNotOffered:
    """Nothing twice, and nothing to someone who could not count it."""

    def test_a_refund_the_plan_counts(self, seed_user, job):
        """With the federal one in, the state's alone is left; with both, there is no offer."""
        assert job
        tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        assert [one.kind for one in _offer(seed_user).choices] == [STATE]

        tax_return_item(seed_user, STATE, date(2027, 4, 15))
        assert _offer(seed_user) is None

    def test_a_bill_alone_does_not_count_the_refund(self, seed_user, job):
        """The tax owed stands without its refund, whose item was archived."""
        assert job
        tax_return_item(seed_user, FEDERAL, date(2027, 4, 15), _OWED)

        assert [one.kind for one in _offer(seed_user).choices] == [FEDERAL, STATE]

    def test_nothing_where_there_is_no_account(self, seed_user, job):
        """No account a refund could be paid into."""
        assert job
        assert refund_offer(_pass_of(seed_user), None) is None

    @pytest.mark.usefixtures("today")
    def test_nothing_with_no_job(self, seed_user):
        """There is nothing to work a refund out from."""
        make_full_year_periods(seed_user["user"])
        db.session.commit()

        assert _offer(seed_user) is None

    def test_nothing_with_no_payday(self, seed_user, job):
        """No page takes the last payday away; an owner who never had one is the same."""
        assert job
        db.session.query(PayPeriod).filter_by(user_id=seed_user["user"].id).delete()
        db.session.commit()

        assert _offer(seed_user) is None


class TestADayPicked:
    """The day moves the year and its figure, or is refused in words."""

    def test_a_day_in_the_same_year_keeps_the_figure(self, seed_user, job):
        """December 1, 2027 still settles 2026; the state's stays on its usual day."""
        assert job
        assert _offered(seed_user, {FEDERAL: date(2027, 12, 1)}) == [
            (FEDERAL, date(2027, 12, 1), 2026, FEDERAL_2026),
            (STATE, date(2027, 4, 15), 2026, STATE_2026),
        ]

    @pytest.mark.parametrize("today", [date(2027, 3, 20)], indirect=True)
    def test_a_day_in_another_year_is_another_years_refund(self, seed_user, job):
        """Late: the box opens on 2028, and April 2 of this year is 2026's."""
        assert job
        assert _offered(seed_user, {FEDERAL: date(2027, 4, 2)})[0] == (
            FEDERAL, date(2027, 4, 2), 2026, FEDERAL_2026,
        )

    @pytest.mark.parametrize("day", [
        pytest.param(None, id="no day"),
        pytest.param(date(2026, 11, 19), id="yesterday"),
        pytest.param(date(2028, 1, 1), id="past next year"),
    ])
    def test_out_of_reach_it_says_which_days_there_are(self, seed_user, job, day):
        """The other return's day is judged on its own."""
        assert job
        offer = _offer(seed_user, {FEDERAL: day})
        federal, state = offer.choices

        assert offer.is_refused
        assert federal.refusal == "Pick a day from Nov 20, 2026 to Dec 31, 2027."
        assert (federal.day, federal.refund, state.refusal) == (day, None, None)

    @pytest.mark.parametrize("day", [_BEFORE, date(2027, 12, 31)])
    def test_its_first_and_last_days_are_days(self, seed_user, job, day):
        """The bounds are among them."""
        assert job
        assert _offer(seed_user, {STATE: day}).choices[1].refusal is None

    @pytest.mark.usefixtures("today")
    def test_a_year_that_cannot_be_worked_out_is_named(self, seed_user):
        """December 15, 2026 settles 2025, which the records hold no payday of."""
        _records_from(seed_user, date(2026, 1, 2))
        offer = _offer(seed_user, {STATE: date(2026, 12, 15)})

        assert offer.is_refused
        assert [one.refusal for one in offer.choices] == [
            None, "Shekel can't work out your 2025 NC refund. Pick a day in another year.",
        ]

    @pytest.mark.parametrize("today", [date(2027, 4, 20)], indirect=True)
    @pytest.mark.parametrize("half, sentence", [
        (_REFUND, "Your 2026 federal refund came on Mar 17. Pick a day in 2028."),
        (_OWED, "You paid your 2026 federal tax on Mar 17. Pick a day in 2028."),
    ])
    def test_a_year_already_recorded_is_named(self, seed_user, job, auth_client, half, sentence):
        """He archived it after it came, and picks a day of the same year again."""
        assert job
        item = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15), half)
        record(row_of(item), "20.00", date(2027, 3, 17))
        _archived(auth_client, item)

        offer = _offer(seed_user, {FEDERAL: date(2027, 6, 1)})
        assert offer.choices[0].refusal == sentence
        assert offer.is_refused

    @pytest.mark.parametrize("today", [date(2027, 4, 20)], indirect=True)
    def test_it_is_named_by_the_day_it_came(self, seed_user, job, auth_client):
        """He said March 17, and its bank's line is of March 19."""
        assert job
        item = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        record(row_of(item), "20.00", date(2027, 3, 17))
        shown(payment_of(row_of(item)), Decimal("20.00"), date(2027, 3, 19))
        db.session.commit()
        _archived(auth_client, item)

        [federal, _state] = _offer(seed_user, {FEDERAL: date(2027, 6, 1)}).choices
        assert federal.refusal == (
            "Your 2026 federal refund came on Mar 17. Pick a day in 2028."
        )

    def test_a_day_for_a_refund_no_longer_offered_is_let_be(self, seed_user, job):
        """Another tab counted the federal one while the form was open."""
        assert job
        tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))

        assert _offered(seed_user, {FEDERAL: None, STATE: date(2027, 5, 1)}) == [
            (STATE, date(2027, 5, 1), 2026, STATE_2026),
        ]


@pytest.mark.usefixtures("job")
class TestTheYes:
    """What saying yes puts in the plan."""

    def test_each_return_gets_its_refund_and_its_bill(self, seed_user):
        """Four items, each yearly, none with a price of its own."""
        _say_yes(seed_user, {FEDERAL: date(2027, 3, 22)})

        made = (
            db.session.query(TransactionTemplate)
            .filter(TransactionTemplate.tax_return_kind_id.is_not(None))
            .order_by(TransactionTemplate.id).all()
        )
        yearly = ref_cache.recurrence_unit_id(RecurrenceUnitEnum.YEAR)
        assert [
            (
                item.name, item.tax_return_kind_id, item.transaction_type_id,
                item.category.display_name, item.recurrence_rule.newest.starts_on,
            )
            for item in made
        ] == [
            (name, ref_cache.tax_return_kind_id(kind), ref_cache.txn_type_id(half), filed, day)
            for name, kind, half, filed, day in (
                ("Federal tax refund", FEDERAL, _REFUND, "Income: Tax Refund", date(2027, 3, 22)),
                ("Federal tax owed", FEDERAL, _OWED, "Financial: Income Tax", date(2027, 4, 15)),
                ("NC tax refund", STATE, _REFUND, "Income: Tax Refund", date(2027, 4, 15)),
                ("NC tax owed", STATE, _OWED, "Financial: Income Tax", date(2027, 4, 15)),
            )
        ]
        for item in made:
            newest = item.recurrence_rule.newest
            assert (newest.unit_id, newest.interval_n) == (yearly, 1)
            assert (item.user_id, item.newest_account_id) == (
                seed_user["user"].id, seed_user["account"].id,
            )
            assert item.is_active
            assert item.amount_versions == EMPTY_LIST

    def test_their_rows_stand_in_the_saved_paychecks_at_the_tabs_figures(self, seed_user):
        """One row each by July 2027: the refunds at theirs, the bills at nothing."""
        _say_yes(seed_user)

        rows = (
            db.session.query(Transaction).join(Transaction.template)
            .filter(TransactionTemplate.tax_return_kind_id.is_not(None))
            .order_by(Transaction.template_id).all()
        )
        worth = amounts_by_key(rows, _pass_of(seed_user).amounts())
        assert [(row.name, row.due_date, worth[row.id]) for row in rows] == [
            ("Federal tax refund", date(2027, 3, 15), FEDERAL_2026),
            ("Federal tax owed", date(2027, 4, 15), Decimal("0.00")),
            ("NC tax refund", date(2027, 4, 15), STATE_2026),
            ("NC tax owed", date(2027, 4, 15), Decimal("0.00")),
        ]

    def test_checking_rises_by_each_on_its_day_and_not_before(self, seed_user):
        """$130.06 from March 15 and $611.85 more from April 15; 2028 brings the other way."""
        days = [date(2027, 3, 14), date(2027, 3, 15), date(2027, 4, 14), date(2027, 4, 15)]
        checking = seed_user["account"]

        def _balances():
            ctx = _pass_of(seed_user)
            return [cash_balance_at(checking, ctx, day) for day in days]

        before = _balances()
        _say_yes(seed_user)

        both = FEDERAL_2026 + STATE_2026
        assert [after - was for after, was in zip(_balances(), before, strict=True)] == [
            Decimal("0.00"), FEDERAL_2026, FEDERAL_2026, both,
        ]

    def test_a_first_day_later_in_the_year_has_no_row_before_it(self, seed_user):
        """From December 1, 2027, past the saved paychecks: nothing stands in March."""
        _say_yes(seed_user, {FEDERAL: date(2027, 12, 1)})

        refund = live_items(seed_user["user"].id)[FEDERAL, True]
        assert db.session.query(Transaction).filter_by(template_id=refund.id).count() == 0
        assert refund.recurrence_rule.newest.starts_on == date(2027, 12, 1)

    def test_a_refund_picked_for_the_year_after_has_its_bill_due_then(self, seed_user):
        """The bill is of the same tax year as the refund beside it."""
        ctx = _pass_of(seed_user)
        offer = refund_offer(ctx, seed_user["account"], {STATE: date(2027, 12, 20)})

        assert [one.tax_due for one in offer.choices] == [date(2027, 4, 15), date(2027, 4, 15)]

    def test_the_half_the_plan_has_is_left_as_it_is(self, seed_user, auth_client):
        """The refund archived and counted again: one new item, and the bill is the old one."""
        four = the_four(seed_user)
        _archived(auth_client, four[FEDERAL, _REFUND])

        _say_yes(seed_user, {FEDERAL: date(2027, 3, 30)})

        live = live_items(seed_user["user"].id)
        assert live[FEDERAL, False] == four[FEDERAL, _OWED]
        assert live[STATE, True] == four[STATE, _REFUND]
        assert live[FEDERAL, True] != four[FEDERAL, _REFUND]
        assert live[FEDERAL, True].recurrence_rule.newest.starts_on == date(2027, 3, 30)
        assert len(live) == 4

    def test_an_archived_one_of_its_name_is_brought_back_and_not_made_again(
        self, seed_user, auth_client,
    ):
        """One name is one item (step#6532), so a yes after an archive says where it is."""
        _say_yes(seed_user)
        refund = live_items(seed_user["user"].id)[FEDERAL, True]
        _archived(auth_client, refund)

        offer = _offer(seed_user)

        assert [(one.kind, one.refusal) for one in offer.choices] == [(FEDERAL, (
            f"You already have {refund.name} in the Archived list on the Recurring page. "
            "Bring it back or delete it there, then try again."
        ))]
        assert offer.is_refused

    @pytest.mark.parametrize("his, in_the_way", [
        (("federal TAX refund", _REFUND, ("Income", "Tax Refund")), FEDERAL),
        (("NC tax owed", _OWED, ("Financial", "Income Tax")), STATE),
    ])
    def test_one_of_his_own_of_either_name_is_in_the_way(
        self, seed_user, his, in_the_way,
    ):
        """He typed in last year's himself: it is his to rename, and the other return is free."""
        name, kind, category = his
        filed = category_named(seed_user["user"].id, *category)
        item_for(OneOffToPlace(
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            transaction_type_id=ref_cache.txn_type_id(kind), name=name, category_id=filed.id,
            leftover_answer_id=leftover_answer_for(),
        ), _BEFORE)
        db.session.commit()

        offer = _offer(seed_user)

        refused = {one.kind: one.refusal for one in offer.choices}
        assert refused.pop(in_the_way) == (
            f"You already have {name} on {seed_user['account'].name}. Rename it, then try again."
        )
        assert set(refused.values()) == {None}

    def test_categories_of_those_names_are_used_as_they_stand(self, seed_user):
        """One of his own, and one he archived: neither is made twice."""
        user_id = seed_user["user"].id
        his = Category(user_id=user_id, group_name="Income", item_name="Tax Refund")
        put_away = Category(
            user_id=user_id, group_name="Financial", item_name="Income Tax", is_active=False,
        )
        db.session.add_all([his, put_away])
        db.session.commit()
        count = db.session.query(Category).filter_by(user_id=user_id).count()

        _say_yes(seed_user)

        live = live_items(user_id)
        assert live[FEDERAL, True].category_id == his.id
        assert live[STATE, False].category_id == put_away.id
        assert not put_away.is_active
        assert db.session.query(Category).filter_by(user_id=user_id).count() == count

    def test_nothing_is_left_to_offer(self, seed_user):
        """Said once, it is not asked again."""
        _say_yes(seed_user)

        assert _offer(seed_user) is None

    def test_another_owner_gets_nothing(self, seed_user, second_user):
        """Theirs is their own to say."""
        years_of_pay(second_user, saved=40)
        _say_yes(seed_user)

        assert not live_items(second_user["user"].id)
        assert [one.kind for one in _offer(second_user).choices] == [FEDERAL, STATE]
