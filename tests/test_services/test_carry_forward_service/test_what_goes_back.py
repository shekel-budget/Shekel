"""Carry Forward on an expense whose money left over goes back to checking (step#6530).

``docs/design/envelopes.md`` section 3: back to checking, carries over, or unpaid until
paid.  Carry Forward Unpaid asks the owner's choice for the paycheck, else the item's
setting.  Graded here: which envelopes close and carry nothing, what a close that carries
nothing leaves, and that the window plans what the press does.  Money that carries over
into a paycheck where its item is a bill is ``test_beside_a_bill``'s.
"""

import logging
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import carry_forward_service, entry_service, transaction_service
from app.services.balance_at import BalanceContext
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.one_off import place_row_of
from app.services.paycheck_leftover_service import choose_for_the_paycheck
from app.services.row_valuation import settled_figure
from app.utils.log_events import EVT_CARRY_FORWARD
from tests import _events
from tests._test_helpers import (
    bare_expense_template,
    generate_row_of,
    make_expense_template,
    repriced_by_the_owner,
    state_template_price,
)

from ._helpers import _assert_rolled_into, _plan_of

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER


def _gas(seed_user, periods, *, normally=_BACK, amount="80.00"):
    """Return the committed rows of a repeating "Gas" that normally does *normally*."""
    template = make_expense_template(
        db.session, seed_user, name="Gas", amount=amount,
        category_key="Groceries", is_envelope=True,
    )
    template.leftover_answer_id = ref_cache.leftover_answer_id(normally)
    rows = [generate_row_of(template, period) for period in periods]
    db.session.commit()
    return rows


def _spend(row, amount):
    """Record a purchase of *amount* under *row* on its payday, committed."""
    event = _events.bought(row, Decimal(amount), row.payday)
    db.session.commit()
    return event


def _choose(row, answer):
    """Choose *answer* for *row*'s paycheck alone, committed."""
    choose_for_the_paycheck(row, ref_cache.leftover_answer_id(answer))
    db.session.commit()


def _asked(seed_user, source, target):
    """Return the arguments both of Carry Forward's entry points take."""
    return (
        (source.id, target.id, seed_user["scenario"].id),
        {"balance_ctx": BalanceContext.build(seed_user["user"].id)},
    )


def _carry(seed_user, source, target):
    """Press Carry Forward from *source* to *target*, committed; the count it answers."""
    args, kwargs = _asked(seed_user, source, target)
    count = carry_forward_service.carry_forward_unpaid(*args, **kwargs)
    db.session.commit()
    db.session.expire_all()
    return count


def _window(seed_user, source, target):
    """Return the preview the window draws."""
    args, kwargs = _asked(seed_user, source, target)
    return carry_forward_service.preview_carry_forward(*args, **kwargs)


def _assert_closed_carrying_nothing(row, spent):
    """Assert *row* is Paid at *spent* and names no row its money went into."""
    assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
    assert settled_figure(row) == Decimal(spent)
    assert row.rolled_into_id is None


class TestAnEnvelopeThatGoesBack:
    """It closes at what was spent, and the next paycheck's is left as planned."""

    @pytest.mark.parametrize("spent, left", [
        ("52.10", "27.90"),   # 80.00 - 52.10
        ("80.00", "0.00"),    # all of it
        ("95.00", "0.00"),    # 15.00 over, which never comes off the next one
    ])
    def test_it_closes_at_what_was_spent(
        self, app, db, seed_user, seed_periods_today, spent, left,
    ):
        """An $80.00 Gas: closed at the purchases, the next one still $80.00."""
        with app.app_context():
            source, target = _gas(seed_user, seed_periods_today[:2])
            _spend(source, spent)

            window = _window(seed_user, *seed_periods_today[:2])
            assert _carry(seed_user, *seed_periods_today[:2]) == 1

            (plan,) = window.plans
            assert plan.kind == carry_forward_service.PLAN_KIND_RETURNING
            assert (plan.budget, plan.entries_sum, plan.leftover) == (
                Decimal("80.00"), Decimal(spent), Decimal(left),
            )
            _assert_closed_carrying_nothing(source, spent)
            assert _plan_of(target) == Decimal("80.00")
            assert target.carried_from == []

    def test_an_untouched_one_closes_too(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Nothing spent: it closes at $0.00 and all $80.00 stays in checking.

        The payment a door's Paid would book, $80.00, is not booked: no money moved.
        """
        with app.app_context():
            source, target = _gas(seed_user, seed_periods_today[:2])

            window = _window(seed_user, *seed_periods_today[:2])
            _carry(seed_user, *seed_periods_today[:2])

            assert window.plans[0].leftover == Decimal("80.00")
            _assert_closed_carrying_nothing(source, "0.00")
            assert _events.events_of(source) == ()
            assert _plan_of(target) == Decimal("80.00")

    def test_money_that_came_into_it_goes_back_with_the_rest(
        self, app, db, seed_user, seed_periods_today,
    ):
        """$27.90 came into an $80.00 Gas now set to go back; $20.00 of it is spent.

        107.90 - 20.00 = $87.90 stays in checking, and the paycheck after is $80.00.
        """
        with app.app_context():
            first, second, third = _gas(
                seed_user, seed_periods_today[:3], normally=_OVER,
            )
            _spend(first, "52.10")
            _carry(seed_user, *seed_periods_today[:2])
            _choose(second, _BACK)
            _spend(second, "20.00")

            window = _window(seed_user, *seed_periods_today[1:3])
            _carry(seed_user, *seed_periods_today[1:3])

            assert window.plans[0].budget == Decimal("107.90")
            assert window.plans[0].leftover == Decimal("87.90")
            _assert_closed_carrying_nothing(second, "20.00")
            assert _plan_of(third) == Decimal("80.00")

    def test_a_purchase_removed_later_brings_nothing_forward(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The $52.10 goes after the close: Gas closed at $0.00, the next still $80.00.

        One that carries over would roll the $52.10 on (ruling#3976).
        """
        with app.app_context():
            source, target = _gas(seed_user, seed_periods_today[:2])
            purchase = _spend(source, "52.10")
            _carry(seed_user, *seed_periods_today[:2])

            entry_service.delete_entry(purchase.ref, seed_user["user"].id)
            db.session.commit()
            db.session.expire_all()

            _assert_closed_carrying_nothing(source, "0.00")
            assert _plan_of(target) == Decimal("80.00")


class TestItAsksForNoPlaceToLand:
    """What refuses money that carries over does not reach money that goes back."""

    def test_two_open_rows_in_the_next_paycheck(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Next paycheck's Gas and one moved in beside it: no guess is needed."""
        with app.app_context():
            source, _target, moved = _gas(seed_user, seed_periods_today[:3])
            moved.pay_period_id = seed_periods_today[1].id
            moved.is_override = True
            _spend(source, "52.10")

            window = _window(seed_user, *seed_periods_today[:2])
            _carry(seed_user, *seed_periods_today[:2])

            assert not window.any_blocked
            _assert_closed_carrying_nothing(source, "52.10")

    def test_a_one_time_item_already_closed_there(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Its one row in the next paycheck is Paid, which refuses a carry."""
        with app.app_context():
            template = bare_expense_template(
                db.session, seed_user, name="Trip", is_envelope=True,
            )
            state_template_price(template, "80.00")
            template.leftover_answer_id = ref_cache.leftover_answer_id(_BACK)
            source, target = (
                place_row_of(template, period, scenario_id=seed_user["scenario"].id)
                for period in map(_derived(seed_user), seed_periods_today[:2])
            )
            transaction_service.settle_transaction(target)
            _spend(source, "52.10")

            window = _window(seed_user, *seed_periods_today[:2])
            _carry(seed_user, *seed_periods_today[:2])

            assert not window.any_blocked
            _assert_closed_carrying_nothing(source, "52.10")

    def test_an_empty_row_of_one_closes_where_it_is(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A $0.00 Gas set to go back is not the empty row that moves (ruling#4902)."""
        with app.app_context():
            (source,) = _gas(seed_user, seed_periods_today[:1])
            repriced_by_the_owner(source, Decimal("0.00"))
            db.session.commit()

            window = _window(seed_user, *seed_periods_today[:2])
            _carry(seed_user, *seed_periods_today[:2])

            assert window.plans[0].kind == carry_forward_service.PLAN_KIND_RETURNING
            _assert_closed_carrying_nothing(source, "0.00")
            assert source.pay_period_id == seed_periods_today[0].id


def _derived(seed_user):
    """Return a reader of a saved paycheck as the owner's calendar derives it."""
    calendar = BalanceContext.build(seed_user["user"].id).calendar()
    return lambda period: calendar.period_by_id(period.id)


class TestOnePaychecksChoice:
    """The choice for the paycheck decides, before what the item normally does."""

    def test_one_that_normally_carries_over_goes_back_once(
        self, app, db, seed_user, seed_periods_today,
    ):
        """$27.90 stays in checking this time, and the next paycheck carries as usual.

        The next Gas: 80.00 - 30.00 = $50.00 carried into the third's $80.00 = $130.00.
        """
        with app.app_context():
            first, second, third = _gas(
                seed_user, seed_periods_today[:3], normally=_OVER,
            )
            _choose(first, _BACK)
            _spend(first, "52.10")
            _carry(seed_user, *seed_periods_today[:2])
            _spend(second, "30.00")
            _carry(seed_user, *seed_periods_today[1:3])

            _assert_closed_carrying_nothing(first, "52.10")
            _assert_rolled_into(third, "130.00", second)

    def test_one_that_normally_goes_back_carries_over_once(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The $27.90 joins the next paycheck's $80.00: $107.90."""
        with app.app_context():
            source, target = _gas(seed_user, seed_periods_today[:2])
            _choose(source, _OVER)
            _spend(source, "52.10")

            window = _window(seed_user, *seed_periods_today[:2])
            _carry(seed_user, *seed_periods_today[:2])

            assert window.plans[0].kind == carry_forward_service.PLAN_KIND_ENVELOPE
            _assert_rolled_into(target, "107.90", source)

    def test_the_paycheck_it_leaves_decides_and_not_the_next(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The next paycheck is set to go back: what comes into it still comes."""
        with app.app_context():
            source, target = _gas(
                seed_user, seed_periods_today[:2], normally=_OVER,
            )
            _choose(target, _BACK)
            _spend(source, "52.10")

            _carry(seed_user, *seed_periods_today[:2])

            _assert_rolled_into(target, "107.90", source)

    def test_a_change_of_the_setting_decides_from_its_paycheck_on(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Gas goes back from the second paycheck on, so the first still carries over."""
        with app.app_context():
            first, second, third = _gas(
                seed_user, seed_periods_today[:3], normally=_OVER,
            )
            save_answer(first.template, AnswerSave(
                answer_id=ref_cache.leftover_answer_id(_BACK),
                type_id=first.transaction_type_id,
                payday=seed_periods_today[1].start_date,
            ))
            db.session.commit()
            _spend(first, "52.10")

            _carry(seed_user, *seed_periods_today[:2])
            _assert_rolled_into(second, "107.90", first)
            _carry(seed_user, *seed_periods_today[1:3])

            _assert_closed_carrying_nothing(second, "0.00")
            assert _plan_of(third) == Decimal("80.00")


class TestOneOfEachKind:
    """A paycheck holding every kind of row, in the window and by the press."""

    def test_the_window_counts_each_and_the_event_says_so(
        self, app, db, seed_user, seed_periods_today, caplog,
    ):
        """Gas goes back, Allowance carries over, Rent is a bill: three rows, one each."""
        with app.app_context():
            gas = _gas(seed_user, seed_periods_today[:1])[0]
            allowance = make_expense_template(
                db.session, seed_user, name="Allowance", amount="100.00",
                category_key="Groceries", is_envelope=True,
            )
            rent = make_expense_template(
                db.session, seed_user, name="Rent", amount="1200.00",
            )
            for template in (allowance, rent):
                generate_row_of(template, seed_periods_today[0])
            db.session.commit()
            _spend(gas, "52.10")

            window = _window(seed_user, *seed_periods_today[:2])
            with caplog.at_level(logging.INFO):
                count = _carry(seed_user, *seed_periods_today[:2])

            assert [(plan.item.name, plan.kind) for plan in window.plans] == [
                ("Gas", carry_forward_service.PLAN_KIND_RETURNING),
                ("Allowance", carry_forward_service.PLAN_KIND_ENVELOPE),
                ("Rent", carry_forward_service.PLAN_KIND_DISCRETE),
            ]
            assert (
                window.returning_count, window.envelope_count, window.discrete_count,
            ) == (1, 1, 1)
            assert count == 3
            (event,) = [
                record for record in caplog.records
                if getattr(record, "event", None) == EVT_CARRY_FORWARD
            ]
            assert (
                event.count, event.returning_count, event.envelope_count,
                event.discrete_count,
            ) == (3, 1, 1, 1)
            assert (
                db.session.query(Transaction)
                .filter_by(name="Gas", pay_period_id=seed_periods_today[1].id)
                .count()
            ) == 0
