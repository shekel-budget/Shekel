"""Money carried into a paycheck where its item is a bill waits beside it (step#6530).

And money carried into an envelope keeps it one: made a bill it would add the money to
what the bill cost.  Two of the step's Decisions on the first, which are step#1101's Decision 14: what a paycheck does with an
expense is dated, so an envelope can carry into a paycheck where its item is a bill.  The
money left over waits there on a line of its own and is never added to the bill, or
pressing Paid would record more than the bill cost.  A one-time item holds one row a
paycheck, so there the window refuses before the press and names the way out.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum, TxnTypeEnum
from app.exceptions import RecurrenceConflict, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    carry_forward_service,
    entry_service,
    recurrence_engine,
    transaction_service,
)
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.one_off import place_row_of
from app.services.row_valuation import settled_figure
from app.utils.dates import day_with_year_if_not_this
from tests import _events
from tests._test_helpers import (
    bare_expense_template,
    derived_span,
    freeze_today,
    generate_row_of,
    make_cadence_rule,
    make_expense_template,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_services.test_card_payment_price import _card

from ._helpers import _assert_rolled_into, _plan_of

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID


def _set(template, answer, period):
    """Change what *template*'s item does from *period*'s paycheck on, flushed."""
    save_answer(template, AnswerSave(
        answer_id=ref_cache.leftover_answer_id(answer),
        type_id=template.transaction_type_id, payday=period.start_date,
    ))
    db.session.flush()


def _gas(seed_user, envelopes, bill_from, *, account=None):
    """Return an $80.00 "Gas" with a row in each of *envelopes*, a bill from *bill_from*.

    On checking, or on *account*.
    """
    template = make_expense_template(
        db.session, seed_user, name="Gas", amount="80.00",
        category_key="Groceries", is_envelope=True, account=account,
    )
    rows = [generate_row_of(template, period) for period in envelopes]
    _set(template, _UNPAID, bill_from)
    db.session.commit()
    return template, rows


def _trip(seed_user, placed, bill_from, *, account=None):
    """Return the rows of an $80.00 one-time "Trip", one in each paycheck of *placed*.

    An envelope, and a bill from *bill_from* on; on checking, or on *account*.
    """
    template = bare_expense_template(
        db.session, seed_user, name="Trip", is_envelope=True, account=account,
    )
    state_template_price(template, "80.00", effective_on=placed[0].start_date)
    calendar = BalanceContext.build(seed_user["user"].id).calendar()
    rows = [
        place_row_of(
            template, calendar.period_by_id(period.id),
            scenario_id=seed_user["scenario"].id,
        )
        for period in placed
    ]
    _set(template, _UNPAID, bill_from)
    db.session.commit()
    return rows


def _type_zero(row):
    """Type *row*'s amount down to $0.00, as the grid's box does, committed."""
    state_own_amount(row, Decimal("0.00"))
    row.is_override = True
    db.session.commit()


def _spend(row, amount):
    """Record a purchase of *amount* under *row* on its payday, committed."""
    _events.bought(row, Decimal(amount), row.payday)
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


def _live_rows(template, period):
    """Return *template*'s live rows in *period*, oldest first."""
    return (
        db.session.query(Transaction)
        .filter_by(
            template_id=template.id, pay_period_id=period.id, is_deleted=False,
        )
        .order_by(Transaction.id)
        .all()
    )


def _engine_pass(seed_user, template, periods):
    """Run the pass an edit of *template* runs over *periods*, committed.

    Returns:
        The rows it names as changed by hand, which the edit's page asks about.
    """
    with pytest.raises(RecurrenceConflict) as asked:
        recurrence_engine.regenerate_for_template(
            template,
            GenerationSchedule.for_period_ids(
                BalanceContext.build(seed_user["user"].id), {p.id for p in periods},
            ),
            seed_user["scenario"].id,
        )
    db.session.commit()
    db.session.expire_all()
    return list(asked.value.overridden)


class TestTheMoneyWaitsOnALineOfItsOwn:
    """$80.00 of Gas, $52.10 spent: $27.90 carried into a paycheck where Gas is a bill."""

    def test_the_bill_keeps_its_price(self, app, db, seed_user, seed_periods_today):
        """The bill plans $80.00 and the line beside it $27.90, and the window says so."""
        with app.app_context():
            here, there = seed_periods_today[:2]
            template, (source, bill) = _gas(seed_user, [here, there], there)
            _spend(source, "52.10")

            (plan,) = _window(seed_user, here, there).plans
            assert _carry(seed_user, here, there) == 1

            assert (plan.kind, plan.beside_a_bill, plan.blocked) == (
                carry_forward_service.PLAN_KIND_ENVELOPE, True, False,
            )
            assert plan.leftover == Decimal("27.90")
            assert settled_figure(source) == Decimal("52.10")
            assert _live_rows(template, there) == [bill, source.rolled_into]
            assert _plan_of(bill) == Decimal("80.00")
            assert bill.carried_from == []
            _assert_rolled_into(source.rolled_into, "27.90", source, own="0.00")
            assert source.rolled_into.occurs_on is None
            assert source.rolled_into.tracks_purchases is False

    def test_paid_on_the_bill_records_its_price_alone(
        self, app, db, seed_user, seed_periods_today,
    ):
        """$80.00 left checking, not $107.90, and the $27.90 still waits."""
        with app.app_context():
            here, there = seed_periods_today[:2]
            _template, (source, bill) = _gas(seed_user, [here, there], there)
            _spend(source, "52.10")
            _carry(seed_user, here, there)

            transaction_service.settle_transaction(bill)
            db.session.commit()

            assert settled_figure(bill) == Decimal("80.00")
            assert source.rolled_into.status_id == ref_cache.status_id(
                StatusEnum.PROJECTED,
            )
            assert _plan_of(source.rolled_into) == Decimal("27.90")

    def test_the_line_moves_whole_next_time(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The bill is paid; the line is carried on as a bill is, still worth $27.90."""
        with app.app_context():
            here, there, after = seed_periods_today[:3]
            template, (source, bill, next_bill) = _gas(
                seed_user, [here, there, after], there,
            )
            _spend(source, "52.10")
            _carry(seed_user, here, there)
            line = source.rolled_into
            transaction_service.settle_transaction(bill)
            db.session.commit()

            (plan,) = _window(seed_user, there, after).plans
            _carry(seed_user, there, after)

            assert plan.kind == carry_forward_service.PLAN_KIND_DISCRETE
            assert _live_rows(template, after) == [next_bill, line]
            assert _plan_of(next_bill) == Decimal("80.00")
            _assert_rolled_into(line, "27.90", source, own="0.00")

    def test_a_second_envelopes_money_joins_the_first(
        self, app, db, seed_user, seed_periods_today,
    ):
        """27.90 from the first and 80.00 - 30.00 from the second: one line of $77.90."""
        with app.app_context():
            first_pay, second_pay, there = seed_periods_today[:3]
            template, (first, second, bill) = _gas(
                seed_user, [first_pay, second_pay, there], there,
            )
            _spend(first, "52.10")
            _spend(second, "30.00")

            _carry(seed_user, first_pay, there)
            line = first.rolled_into
            _carry(seed_user, second_pay, there)

            assert _live_rows(template, there) == [bill, line]
            _assert_rolled_into(line, "77.90", first, second, own="0.00")
            assert _plan_of(bill) == Decimal("80.00")

    def test_a_bill_typed_down_to_nothing_is_still_the_bill(
        self, app, db, seed_user, seed_periods_today,
    ):
        """This month's Gas is $0.00, so it plans $0.00 and the $27.90 waits beside it."""
        with app.app_context():
            here, there = seed_periods_today[:2]
            template, (source, bill) = _gas(seed_user, [here, there], there)
            _type_zero(bill)
            _spend(source, "52.10")
            _carry(seed_user, here, there)

            assert _live_rows(template, there) == [bill, source.rolled_into]
            assert _plan_of(bill) == Decimal("0.00")
            assert bill.carried_from == []
            _assert_rolled_into(source.rolled_into, "27.90", source, own="0.00")

    def test_one_fully_spent_is_followed_by_an_empty_line(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A purchase removed later still reaches the paycheck (ruling#3976): $52.10."""
        with app.app_context():
            here, there = seed_periods_today[:2]
            _template, (source, bill) = _gas(seed_user, [here, there], there)
            _spend(source, "27.90")
            _spend(source, "52.10")
            _carry(seed_user, here, there)
            line = source.rolled_into
            _assert_rolled_into(line, "0.00", source, own="0.00")

            (removed,) = [
                event for event in _events.purchases_of(source)
                if event.amount == Decimal("52.10")
            ]
            entry_service.delete_entry(removed.ref, seed_user["user"].id)
            db.session.commit()
            db.session.expire_all()

            _assert_rolled_into(line, "52.10", source, own="0.00")
            assert _plan_of(bill) == Decimal("80.00")


class TestTheDayTheLineIsDue:
    """A card counts a bill from its date, so on one the line is due no earlier than today.

    Carried on Jan 22 out of Jan 2's paycheck into Jan 16's.  Dated Jan 16 on a card, a
    balance entered on Jan 20 would be read as already holding the $27.90.
    """

    @pytest.mark.parametrize(("on_a_card", "due"), [
        (True, date(2026, 1, 22)), (False, date(2026, 1, 16)),
    ])
    def test_a_card_dates_it_today(  # pylint: disable=too-many-arguments
        self, app, db, monkeypatch, seed_user, seed_periods, on_a_card, due,
    ):
        """Jan 22 on the card, and the paycheck's first day in checking.

        Pylint: ``too-many-arguments`` (8/5) -- five fixtures and the case's two values.
        """
        freeze_today(monkeypatch, date(2026, 1, 22))
        with app.app_context():
            here, there = seed_periods[:2]
            _template, (source, _bill) = _gas(
                seed_user, [here, there], there,
                account=_card(seed_user) if on_a_card else None,
            )
            _spend(source, "52.10")
            _carry(seed_user, here, there)

            _assert_rolled_into(source.rolled_into, "27.90", source, own="0.00")
            assert source.rolled_into.due_date == due

    @pytest.mark.parametrize(("on_a_card", "due"), [
        (True, date(2026, 1, 22)), (False, date(2026, 1, 16)),
    ])
    def test_a_one_time_items_line_too(  # pylint: disable=too-many-arguments
        self, app, db, monkeypatch, seed_user, seed_periods, on_a_card, due,
    ):
        """With no bill placed there, its one row there is the line: 80.00 - 52.10.

        Pylint: ``too-many-arguments`` (8/5) -- five fixtures and the case's two values.
        """
        freeze_today(monkeypatch, date(2026, 1, 22))
        with app.app_context():
            here, there = seed_periods[:2]
            (source,) = _trip(
                seed_user, [here], there,
                account=_card(seed_user) if on_a_card else None,
            )
            _spend(source, "52.10")
            _carry(seed_user, here, there)

            _assert_rolled_into(source.rolled_into, "27.90", source, own="0.00")
            assert source.rolled_into.due_date == due

    @pytest.mark.parametrize("make", [_gas, _trip], ids=["repeating", "one-time"])
    def test_an_empty_envelope_that_moves_there_too(  # pylint: disable=too-many-arguments
        self, app, db, monkeypatch, seed_user, seed_periods, make,
    ):
        """An untouched $0.00 envelope moves to be the line, due Jan 22 on the card.

        Left on its own day it would be due by Jan 16, before the Jan 20 balance.

        Pylint: ``too-many-arguments`` (7/5) -- five fixtures and the item's kind.
        """
        freeze_today(monkeypatch, date(2026, 1, 22))
        with app.app_context():
            here, there = seed_periods[:2]
            made = make(seed_user, [here], there, account=_card(seed_user))
            (empty,) = made[1] if isinstance(made, tuple) else made
            _type_zero(empty)

            _carry(seed_user, here, there)

            assert empty.pay_period_id == there.id
            assert empty.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert empty.due_date == date(2026, 1, 22)


class TestTheBillIsStillPlanned:
    """The waiting line never stops the schedule planning the bill beside it."""

    def test_a_bill_not_written_yet_is_written_later(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The paycheck held no row of Gas when the money came: its $80.00 comes too."""
        with app.app_context():
            here, there = seed_periods_today[:2]
            template, (source,) = _gas(seed_user, [here], there)
            _spend(source, "52.10")
            _carry(seed_user, here, there)
            line = source.rolled_into
            assert _live_rows(template, there) == [line]

            bill = generate_row_of(template, there)
            db.session.commit()

            assert _plan_of(bill) == Decimal("80.00")
            _assert_rolled_into(line, "27.90", source, own="0.00")

    def test_a_bill_whose_day_moves_is_kept(
        self, app, db, seed_user, seed_periods,
    ):
        """Gas moves from every paycheck to the 15th: Jan 2 to 15's holds bill and line.

        The pass takes the old row out and writes the new one.  Read as holding the
        paycheck, the line refused it and the paycheck planned $27.90 with no bill.
        """
        with app.app_context():
            here, there = seed_periods[0], next(
                period for period in seed_periods[1:]
                if any(
                    day.day == 15 for day in _days_of(period)
                )
            )
            template, (source, bill) = _gas(seed_user, [here, there], there)
            _spend(source, "52.10")
            _carry(seed_user, here, there)
            line = source.rolled_into
            assert bill.occurs_on.day != 15

            template.recurrence_rule = None
            db.session.flush()
            make_cadence_rule(template, MONTHLY, fires_on_day=15)
            db.session.refresh(template)
            assert _engine_pass(seed_user, template, [there]) == [line.id]

            rows = _live_rows(template, there)
            assert line in rows
            (moved,) = [row for row in rows if row is not line]
            assert moved.occurs_on.day == 15
            assert _plan_of(moved) == Decimal("80.00")
            _assert_rolled_into(line, "27.90", source, own="0.00")


    def test_following_the_template_leaves_the_line_as_it_is(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Gas goes to $90.00 from there on and he follows it: $90.00 beside $27.90.

        Given the bill's price as well, the line would plan 90.00 + 27.90 = $117.90
        beside a bill already planned.
        """
        with app.app_context():
            here, there = seed_periods_today[:2]
            template, (source, bill) = _gas(seed_user, [here, there], there)
            _spend(source, "52.10")
            _carry(seed_user, here, there)
            line = source.rolled_into
            state_template_price(template, "90.00", effective_on=there.start_date)
            db.session.commit()

            asked = _engine_pass(seed_user, template, [there])
            recurrence_engine.resolve_conflicts(
                asked, action="update",
                ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()
            db.session.expire_all()

            assert asked == [line.id]
            assert _plan_of(bill) == Decimal("90.00")
            _assert_rolled_into(line, "27.90", source, own="0.00")


def _days_of(period):
    """Return every day of the saved paycheck *period*."""
    span = derived_span(period)
    return [
        span.start_date.fromordinal(day)
        for day in range(span.start_date.toordinal(), span.end_date.toordinal() + 1)
    ]


class TestAOneTimeItem:
    """It holds one row a paycheck, so its money has no line to wait on beside a bill."""

    def test_the_window_stops_it_and_says_what_to_press(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Blocked before the press, refused by it, and nothing is written."""
        with app.app_context():
            here, there = seed_periods_today[:2]
            source, bill = _trip(seed_user, [here, there], there)
            _spend(source, "52.10")

            (plan,) = _window(seed_user, here, there).plans
            assert plan.blocked is True
            assert "Back to checking" in plan.block_reason
            with pytest.raises(ValidationError, match="Back to checking"):
                _carry(seed_user, here, there)
            db.session.rollback()

            assert source.rolled_into_id is None
            assert source.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert _plan_of(bill) == Decimal("80.00")

    def test_what_it_says_to_press_lets_it_through(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Set to go back on its card, it closes at $52.10 and the bill is still a bill.

        A one-time item's card edits the item's own answer, from its paycheck to the
        next one already set.
        """
        with app.app_context():
            here, there = seed_periods_today[:2]
            source, bill = _trip(seed_user, [here, there], there)
            _spend(source, "52.10")

            _set(source.template, _BACK, here)
            db.session.commit()

            assert _window(seed_user, here, there).any_blocked is False
            _carry(seed_user, here, there)
            assert settled_figure(source) == Decimal("52.10")
            assert source.rolled_into_id is None
            assert bill.tracks_purchases is False
            assert _plan_of(bill) == Decimal("80.00")


class TestAnEnvelopeMoneyWasCarriedIntoStaysOne:
    """$80.00 of Gas, $12.10 spent: $67.90 carried into the next paycheck's envelope."""

    @staticmethod
    def _carried(seed_user, here, there, *, spent="12.10"):
        """Return the item and its two rows, *here*'s left over carried into *there*'s."""
        template = make_expense_template(
            db.session, seed_user, name="Gas", amount="80.00",
            category_key="Groceries", is_envelope=True,
        )
        source, target = (generate_row_of(template, period) for period in (here, there))
        db.session.commit()
        _spend(source, spent)
        _carry(seed_user, here, there)
        assert source.rolled_into is target
        return template, source, target

    def test_it_is_refused_there_and_named_the_next_paycheck(
        self, app, db, seed_user, seed_periods,
    ):
        """Paid would record 80.00 + 67.90 = $147.90 for an $80.00 bill."""
        with app.app_context():
            template, source, target = self._carried(seed_user, *seed_periods[:2])

            with pytest.raises(ValidationError) as refused:
                _set(template, _UNPAID, seed_periods[1])

            assert str(refused.value) == (
                f'"Gas" holds money carried into the '
                f"{day_with_year_if_not_this(date(2026, 1, 16))} paycheck, so it can be "
                f'"Unpaid until paid" from the '
                f"{day_with_year_if_not_this(date(2026, 1, 30))} paycheck on, not before."
            )
            assert target.tracks_purchases is True
            _assert_rolled_into(target, "147.90", source)

    def test_it_is_taken_from_the_paycheck_the_refusal_names(
        self, app, db, seed_user, seed_periods,
    ):
        """The envelope keeps its $147.90, and the next paycheck's Gas is a bill."""
        with app.app_context():
            template, source, target = self._carried(seed_user, *seed_periods[:2])
            bill = generate_row_of(template, seed_periods[2])

            _set(template, _UNPAID, seed_periods[2])
            db.session.commit()

            _assert_rolled_into(target, "147.90", source)
            assert [row.tracks_purchases for row in (target, bill)] == [True, False]
            assert _plan_of(bill) == Decimal("80.00")

    def test_a_fully_spent_envelope_carried_into_it_is_refused_too(
        self, app, db, seed_user, seed_periods,
    ):
        """$0.00 today, but a purchase of it lowered later would reach the bill."""
        with app.app_context():
            template, _source, target = self._carried(
                seed_user, *seed_periods[:2], spent="80.00",
            )
            assert _plan_of(target) == Decimal("80.00")

            with pytest.raises(ValidationError, match="holds money carried into the"):
                _set(template, _UNPAID, seed_periods[1])

    def test_a_one_time_envelope_given_no_date_is_refused_too(
        self, app, db, seed_user, seed_periods,
    ):
        """Trip's row there is $0.00 of its own, given no day, and holds 80.00 - 12.10.

        A repeating item's row like it is the line money waits on beside its bill, which
        holds nobody back; a one-time item has no bill beside it (step#6536).
        """
        with app.app_context():
            here, there, later = seed_periods[:3]
            (source,) = _trip(seed_user, [here], later)
            _spend(source, "12.10")
            _carry(seed_user, here, there)
            target = source.rolled_into
            _assert_rolled_into(target, "67.90", source, own="0.00")
            assert (target.stated_due_date, target.occurs_on) == (None, None)

            with pytest.raises(ValidationError, match="holds money carried into the"):
                _set(source.template, _UNPAID, there)

    def test_it_can_not_become_income_either(
        self, app, db, seed_user, seed_periods,
    ):
        """Income holds no money left over."""
        with app.app_context():
            template, _source, _target = self._carried(seed_user, *seed_periods[:2])

            # The last such paycheck is named: Jan 2's holds the $12.10 purchase.
            with pytest.raises(
                ValidationError,
                match="money carried into the Jan 16.* so it can't become income",
            ):
                save_answer(template, AnswerSave(
                    answer_id=ref_cache.leftover_answer_id(_UNPAID),
                    type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
                    payday=seed_periods[1].start_date,
                ))

    def test_the_line_beside_a_bill_holds_nobody_back(
        self, app, db, seed_user, seed_periods,
    ):
        """A wrong press put right: the bill is $80.00 again and the line still $67.90."""
        with app.app_context():
            here, there = seed_periods[:2]
            template, (source, bill) = _gas(seed_user, [here, there], there)
            _spend(source, "12.10")
            _carry(seed_user, here, there)

            _set(template, _BACK, there)
            _set(template, _UNPAID, there)
            db.session.commit()

            assert bill.tracks_purchases is False
            assert _plan_of(bill) == Decimal("80.00")
            _assert_rolled_into(source.rolled_into, "67.90", source, own="0.00")
