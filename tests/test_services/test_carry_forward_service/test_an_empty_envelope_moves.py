"""An empty envelope row moves to the next paycheck instead of leaving one behind each payday.

Plan step balance:X-ax (ruling plan#4902, over plan#3976).  A fully spent envelope is linked
to a row of the next paycheck so a purchase removed later rolls forward, and where that
paycheck holds no row of it one is created at `$0.00`.  Each later Carry Forward closed that
empty row and created another.  Now a row that states `$0.00` of its own, records nothing and
is worth `$0.00` is moved wherever the carry would otherwise create a row, so there is one.

Every case makes its carries through ``carry_forward_unpaid``; the confirmation's half is
asserted beside the act it describes.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    carry_forward_service,
    entry_service,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.one_off import state_due_date
from app.services.row_valuation import settled_figure
from tests._test_helpers import (
    derived_span,
    generate_row_of,
    make_cadence_rule,
    moved_by_the_owner,
    populate_in_a_fresh_pass,
    repriced_by_the_owner,
    typed,
)
from tests.oracles.recurrence_baseline import MONTHLY

from ._helpers import (
    _add_entry,
    _assert_rolled_into,
    _create_envelope_template,
    _fires_in_no_seed_paycheck,
    _plan_of,
)


def _carry(seed_user, source_period, target_period):
    """Carry *source_period* into *target_period*, commit, and return the count."""
    count = carry_forward_service.carry_forward_unpaid(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()
    return count


def _preview(seed_user, source_period, target_period):
    """Return what the confirmation says carrying *source_period* would do."""
    return carry_forward_service.preview_carry_forward(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )


def _rows_of(template):
    """Return *template*'s live rows, oldest first."""
    return (
        db.session.query(Transaction)
        .filter_by(template_id=template.id, is_deleted=False)
        .order_by(Transaction.id)
        .all()
    )


def _spent_then_carried(seed_user, seed_periods, *purchases):
    """Return ``(spent, empty)``: a yearly `$100.00` envelope carried one paycheck on.

    *purchases* default to the whole `$100.00`.  The definition fires in no
    seed paycheck, so the carry creates the row it links to, in the second.
    """
    template = _create_envelope_template(seed_user, name="Father's Day")
    spent = generate_row_of(template, seed_periods[0])
    _fires_in_no_seed_paycheck(template)
    for amount in purchases or ("60.00", "40.00"):
        _add_entry(spent, seed_user, amount)
    db.session.commit()
    _carry(seed_user, seed_periods[0], seed_periods[1])
    return spent, spent.rolled_into


class TestOneEmptyRowFollowsTheSpentEnvelope:
    """Ruling plan#4902: however many paydays pass, one empty row."""

    def test_four_paydays_leave_two_rows(self, app, db, seed_user, seed_periods):
        """`$100.00` spent whole, carried four times: the paid row and one empty one.

        It was five: each press closed the last empty row at `$0.00` and made
        another.  The one row is the same row throughout, dated on the payday
        of the paycheck it reached, still linked from the envelope it follows.
        """
        with app.app_context():
            spent, empty = _spent_then_carried(seed_user, seed_periods)
            empty_id = empty.id

            for source, target in zip(seed_periods[1:4], seed_periods[2:5]):
                assert _carry(seed_user, source, target) == 1

            db.session.expire_all()
            assert [row.id for row in _rows_of(spent.template)] == [
                spent.id, empty_id,
            ]
            assert spent.pay_period_id == seed_periods[0].id
            assert settled_figure(spent) == Decimal("100.00")
            assert empty.pay_period_id == seed_periods[4].id
            assert empty.due_date == derived_span(seed_periods[4]).start_date
            assert empty.occurs_on is None
            assert empty.status.is_immutable is False
            _assert_rolled_into(empty, "0.00", spent, own="0.00")

    def test_a_purchase_removed_later_reaches_the_row_where_it_is(
        self, app, db, seed_user, seed_periods,
    ):
        """The `$40.00` removed two paydays on: the moved row is worth `100 - 60 = $40.00`."""
        with app.app_context():
            spent, empty = _spent_then_carried(seed_user, seed_periods)
            _carry(seed_user, seed_periods[1], seed_periods[2])
            errant = next(
                entry for entry in spent.entries
                if entry.amount == Decimal("40.00")
            )

            entry_service.delete_entry(errant.id, seed_user["user"].id)
            db.session.commit()

            assert empty.pay_period_id == seed_periods[2].id
            _assert_rolled_into(empty, "40.00", spent, own="0.00")

    def test_the_confirmation_says_the_row_moves(
        self, app, db, seed_user, seed_periods,
    ):
        """One plan of the moving kind, and no envelope counted as settling."""
        with app.app_context():
            _, empty = _spent_then_carried(seed_user, seed_periods)

            preview = _preview(seed_user, seed_periods[1], seed_periods[2])

            [plan] = preview.plans
            assert plan.item is empty
            assert plan.kind == carry_forward_service.PLAN_KIND_EMPTY_ENVELOPE
            assert plan.budget == Decimal("0.00")
            assert plan.blocked is False
            assert plan.target_will_be_generated is False
            assert preview.moved_envelope_count == 1
            assert preview.envelope_count == 0


class TestARowHoldingAnythingStillCloses:
    """The three conditions, each on a row that meets the other two."""

    def test_one_worth_money_closes_and_rolls_it(
        self, app, db, seed_user, seed_periods,
    ):
        """`$60.00` of `$100.00` spent: the `$40.00` row closes and a new one holds it."""
        with app.app_context():
            spent, holding = _spent_then_carried(
                seed_user, seed_periods, "60.00",
            )
            _assert_rolled_into(holding, "40.00", spent, own="0.00")

            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert holding.pay_period_id == seed_periods[1].id
            assert holding.status.is_settled is True
            assert settled_figure(holding) == Decimal("0.00")
            _assert_rolled_into(
                holding.rolled_into, "40.00", holding, own="0.00",
            )

    def test_one_holding_a_purchase_closes_at_it(
        self, app, db, seed_user, seed_periods,
    ):
        """A `$5.00` purchase on the empty row is that paycheck's: it closes at `$5.00`."""
        with app.app_context():
            _, bought = _spent_then_carried(seed_user, seed_periods)
            _add_entry(bought, seed_user, "5.00")
            db.session.commit()
            assert _plan_of(bought) == Decimal("0.00")

            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert bought.pay_period_id == seed_periods[1].id
            assert settled_figure(bought) == Decimal("5.00")
            _assert_rolled_into(
                bought.rolled_into, "0.00", bought, own="0.00",
            )

    def test_one_holding_a_payment_a_revert_kept_closes(
        self, app, db, seed_user, seed_periods,
    ):
        """Paid at a typed `$20.00` and set back: the close takes that payment off the books.

        It is no purchase, so a row asked for its purchases alone would move
        with the withdrawn `$20.00` still on it.
        """
        with app.app_context():
            _, paid = _spent_then_carried(seed_user, seed_periods)
            projected_id = paid.status_id
            transaction_service.settle_transaction(
                paid, submitted=typed(Decimal("20.00")),
            )
            db.session.commit()
            transaction_service.apply_requested_status(paid, projected_id)
            db.session.commit()
            assert paid.purchases == []
            assert [entry.amount for entry in paid.entries] == [
                Decimal("20.00"),
            ]

            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert paid.pay_period_id == seed_periods[1].id
            assert paid.status.is_settled is True
            assert paid.entries == []

    def test_one_its_definition_prices_at_nothing_closes(
        self, app, db, seed_user, seed_periods,
    ):
        """Worth `$0.00` by its definition's price, which can change: it states none of its own."""
        with app.app_context():
            template = _create_envelope_template(seed_user, amount="0.00")
            priced = generate_row_of(template, seed_periods[0])
            _fires_in_no_seed_paycheck(template)
            db.session.commit()
            assert _plan_of(priced) == Decimal("0.00")
            assert priced.estimated_amount is None

            _carry(seed_user, seed_periods[0], seed_periods[1])

            assert priced.pay_period_id == seed_periods[0].id
            assert priced.status.is_settled is True
            assert priced.rolled_into is not None


class TestItMovesOnlyWhereARowWouldBeCreated:
    """Where the next paycheck has a row to carry into, the empty one closes into it."""

    def test_into_a_paycheck_holding_an_open_row(
        self, app, db, seed_user, seed_periods,
    ):
        """The definition's own `$100.00` row takes the link, and the chain still arrives.

        The `$40.00` purchase removed afterwards passes through the closed
        empty row: ``100 + max(0 + 40 - 0, 0) = $140.00``.
        """
        with app.app_context():
            template = _create_envelope_template(seed_user)
            spent = generate_row_of(template, seed_periods[0])
            following = generate_row_of(template, seed_periods[2])
            _fires_in_no_seed_paycheck(template)
            _add_entry(spent, seed_user, "60.00")
            errant = _add_entry(spent, seed_user, "40.00")
            db.session.commit()
            _carry(seed_user, seed_periods[0], seed_periods[1])
            empty = spent.rolled_into

            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert empty.pay_period_id == seed_periods[1].id
            assert empty.status.is_settled is True
            _assert_rolled_into(following, "100.00", empty)

            entry_service.delete_entry(errant.id, seed_user["user"].id)
            db.session.commit()
            _assert_rolled_into(following, "140.00", empty)

    def test_into_a_paycheck_the_definition_fills(
        self, app, db, seed_user, seed_periods,
    ):
        """The engine writes the paycheck's own `$100.00` row, and the empty one closes into it."""
        with app.app_context():
            spent, empty = _spent_then_carried(seed_user, seed_periods)
            template = spent.template
            template.recurrence_rule = None
            db.session.flush()
            make_cadence_rule(template, MONTHLY, fires_on_day=15)
            db.session.refresh(template)
            filled = next(
                period for period in seed_periods[2:]
                if any(
                    (period.start_date + timedelta(days=offset)).day == 15
                    for offset in range(14)
                )
            )
            db.session.commit()

            [plan] = _preview(seed_user, seed_periods[1], filled).plans
            assert plan.kind == carry_forward_service.PLAN_KIND_ENVELOPE
            assert plan.target_will_be_generated is True

            _carry(seed_user, seed_periods[1], filled)

            assert empty.pay_period_id == seed_periods[1].id
            assert empty.rolled_into.occurs_on.day == 15
            _assert_rolled_into(empty.rolled_into, "100.00", empty)


def _two_in_one_paycheck(seed_user, seed_periods):
    """Return two open rows of one definition, both in the second paycheck, in id order.

    The definition fires in no seed paycheck afterwards, so a carry out of the
    second creates the row it needs or moves one.  The caller commits.
    """
    template = _create_envelope_template(seed_user)
    rows = [generate_row_of(template, period) for period in seed_periods[:2]]
    _fires_in_no_seed_paycheck(template)
    moved_by_the_owner(rows[0], into=seed_periods[1])
    return rows


class TestAnotherEnvelopeOfTheSameDefinition:
    """One definition's envelopes land in one row, and the moved row is that row."""

    @pytest.mark.parametrize("empty_first", [True, False])
    def test_the_other_rolls_into_the_moved_row(
        self, app, db, seed_user, seed_periods, empty_first,
    ):
        """`$30.00` of `$100.00` spent beside an empty row: the moved row is worth `$70.00`.

        Whichever is listed first, no row is created, and the confirmation
        says so for both.
        """
        with app.app_context():
            rows = _two_in_one_paycheck(seed_user, seed_periods)
            empty, spending = rows if empty_first else reversed(rows)
            repriced_by_the_owner(empty, "0.00")
            _add_entry(spending, seed_user, "30.00")
            db.session.commit()

            plans = {
                plan.item.id: plan
                for plan in _preview(
                    seed_user, seed_periods[1], seed_periods[2],
                ).plans
            }
            assert plans[empty.id].kind == (
                carry_forward_service.PLAN_KIND_EMPTY_ENVELOPE
            )
            assert plans[spending.id].target_will_be_generated is False
            assert plans[spending.id].target_estimated_before == Decimal("0.00")
            assert plans[spending.id].target_estimated_after == Decimal("70.00")

            assert _carry(seed_user, seed_periods[1], seed_periods[2]) == 2

            assert len(_rows_of(empty.template)) == 2
            assert empty.pay_period_id == seed_periods[2].id
            assert settled_figure(spending) == Decimal("30.00")
            _assert_rolled_into(empty, "70.00", spending, own="0.00")

    def test_of_two_empty_rows_one_moves(
        self, app, db, seed_user, seed_periods,
    ):
        """The first moves and the second closes into it, so one is left open."""
        with app.app_context():
            first, second = _two_in_one_paycheck(seed_user, seed_periods)
            repriced_by_the_owner(first, "0.00")
            repriced_by_the_owner(second, "0.00")
            db.session.commit()

            assert [
                plan.kind for plan in _preview(
                    seed_user, seed_periods[1], seed_periods[2],
                ).plans
            ] == [
                carry_forward_service.PLAN_KIND_EMPTY_ENVELOPE,
                carry_forward_service.PLAN_KIND_ENVELOPE,
            ]
            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert len(_rows_of(first.template)) == 2
            assert first.pay_period_id == seed_periods[2].id
            assert second.pay_period_id == seed_periods[1].id
            assert second.status.is_settled is True
            _assert_rolled_into(first, "0.00", second, own="0.00")


class TestAMoveRacedByAnotherTab:
    """A row another tab wrote since this request read it is not moved over."""

    def test_the_batch_is_refused(self, app, db, seed_user, seed_periods):
        """The row's version has moved on: the flush refuses, and it stays where it was.

        The version is bumped in SQL behind the loaded row, as another tab's
        committed Mark Paid leaves it.
        """
        with app.app_context():
            _, empty = _spent_then_carried(seed_user, seed_periods)
            empty_id, read_at = empty.id, empty.version_id
            db.session.execute(
                update(Transaction).where(Transaction.id == empty_id)
                .values(version_id=read_at + 1)
                .execution_options(synchronize_session=False),
            )
            assert empty.version_id == read_at, "fixture: the row read is stale"

            with pytest.raises(StaleDataError):
                _carry(seed_user, seed_periods[1], seed_periods[2])
            db.session.rollback()
            assert empty.pay_period_id == seed_periods[1].id


class TestTheMovedRowsDates:
    """What the move writes: the date the created row would have had, and no occurrence lost."""

    def test_the_day_its_definition_names_there(
        self, app, db, seed_user, seed_periods,
    ):
        """A monthly envelope whose own row there is paid: the empty row is due that same day.

        The 15th, not the payday, as ruling R-R97 dates a row created beside it.
        """
        with app.app_context():
            spent, empty = _spent_then_carried(seed_user, seed_periods)
            template = spent.template
            template.recurrence_rule = None
            db.session.flush()
            make_cadence_rule(template, MONTHLY, fires_on_day=15)
            db.session.refresh(template)
            target = next(
                period for period in seed_periods[2:]
                if any(
                    (period.start_date + timedelta(days=offset)).day == 15
                    for offset in range(14)
                )
            )
            paid = generate_row_of(template, target)
            transaction_service.settle_transaction(paid)
            db.session.commit()
            assert paid.due_date != derived_span(target).start_date

            _carry(seed_user, seed_periods[1], target)

            assert empty.pay_period_id == target.id
            assert empty.due_date == paid.due_date
            assert empty.occurs_on is None

    def test_a_row_the_definition_generated_still_answers_its_occurrence(
        self, app, db, seed_user, seed_periods,
    ):
        """The owner's `$0.00` on the definition's own row: moved, and not written again.

        It keeps its date and its occurrence, as any generated row moved to
        another paycheck does, so populating the paycheck it left adds nothing.
        """
        with app.app_context():
            template = _create_envelope_template(seed_user)
            row = generate_row_of(template, seed_periods[0])
            repriced_by_the_owner(row, "0.00")
            following = generate_row_of(template, seed_periods[1])
            transaction_service.settle_transaction(following)
            db.session.commit()
            due, occurs_on = row.due_date, row.occurs_on

            _carry(seed_user, seed_periods[0], seed_periods[1])

            assert row.pay_period_id == seed_periods[1].id
            assert (row.due_date, row.occurs_on) == (due, occurs_on)
            assert row.is_override is True
            assert len(_rows_of(template)) == 2

            assert populate_in_a_fresh_pass(
                seed_user["user"].id, [seed_periods[0].id],
            ) == 0


class TestAnEnvelopeWithNoCadence:
    """A one-off's rows answer their own due dates, one row per paycheck."""

    @staticmethod
    def _one_off(seed_user, seed_periods):
        """Return ``(spent, empty)`` for a definition whose cadence was cleared."""
        template = _create_envelope_template(seed_user, name="Kindle")
        spent = generate_row_of(template, seed_periods[0])
        template.recurrence_rule = None
        _add_entry(spent, seed_user, "100.00")
        db.session.commit()
        _carry(seed_user, seed_periods[0], seed_periods[1])
        return spent, spent.rolled_into

    def test_it_is_re_placed_on_each_payday(
        self, app, db, seed_user, seed_periods,
    ):
        """Due on, and answering, the payday of the paycheck it reached."""
        with app.app_context():
            spent, empty = self._one_off(seed_user, seed_periods)
            first_payday = derived_span(seed_periods[1]).start_date
            assert (empty.due_date, empty.occurs_on) == (
                first_payday, first_payday,
            )

            _carry(seed_user, seed_periods[1], seed_periods[2])

            payday = derived_span(seed_periods[2]).start_date
            assert empty.pay_period_id == seed_periods[2].id
            assert (empty.due_date, empty.occurs_on) == (payday, payday)
            assert len(_rows_of(spent.template)) == 2
            _assert_rolled_into(empty, "0.00", spent, own="0.00")

    def test_a_day_the_owner_stated_stays(
        self, app, db, seed_user, seed_periods,
    ):
        """Dated by its owner on the next payday itself: it moves, where a new row could not.

        A row created there would answer the day this one already does, which
        is why an envelope holding money is refused in the same state.
        """
        with app.app_context():
            _, empty = self._one_off(seed_user, seed_periods)
            payday = derived_span(seed_periods[2]).start_date
            state_due_date(empty, payday)
            db.session.commit()

            [plan] = _preview(seed_user, seed_periods[1], seed_periods[2]).plans
            assert plan.kind == carry_forward_service.PLAN_KIND_EMPTY_ENVELOPE

            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert empty.pay_period_id == seed_periods[2].id
            assert (empty.due_date, empty.occurs_on) == (payday, payday)

    def test_a_payday_another_row_answers_refuses_it(
        self, app, db, seed_user, seed_periods,
    ):
        """The spent envelope is dated on the payday the empty one would take: refused.

        Both halves name the day, and nothing is written.
        """
        with app.app_context():
            spent, empty = self._one_off(seed_user, seed_periods)
            payday = derived_span(seed_periods[2]).start_date
            state_due_date(spent, payday)
            db.session.commit()

            [plan] = _preview(seed_user, seed_periods[1], seed_periods[2]).plans
            assert plan.block_reason_code == (
                carry_forward_service.BLOCK_CLOSED_TARGET
            )
            assert payday.isoformat() in plan.block_reason
            with pytest.raises(
                ValidationError, match=f"already due on {payday.isoformat()}",
            ):
                _carry(seed_user, seed_periods[1], seed_periods[2])
            db.session.rollback()
            assert empty.pay_period_id == seed_periods[1].id

    def test_its_own_day_elsewhere_is_no_collision(
        self, app, db, seed_user, seed_periods,
    ):
        """The same payday answered by the spent envelope, but this row keeps its own day.

        Dated by its owner a day after the paycheck it is leaving opened, it
        is not re-dated, so nothing meets and it moves.
        """
        with app.app_context():
            spent, empty = self._one_off(seed_user, seed_periods)
            stated = derived_span(seed_periods[1]).start_date + timedelta(days=1)
            state_due_date(spent, derived_span(seed_periods[2]).start_date)
            state_due_date(empty, stated)
            db.session.commit()

            _carry(seed_user, seed_periods[1], seed_periods[2])

            assert empty.pay_period_id == seed_periods[2].id
            assert (empty.due_date, empty.occurs_on) == (stated, stated)

    def test_a_paycheck_whose_row_has_closed_refuses_it(
        self, app, db, seed_user, seed_periods,
    ):
        """One row per paycheck: the next one's is paid, so the empty one has no place there."""
        with app.app_context():
            template = _create_envelope_template(seed_user, name="Kindle")
            spent = generate_row_of(template, seed_periods[0])
            closed = generate_row_of(template, seed_periods[2])
            template.recurrence_rule = None
            _add_entry(spent, seed_user, "100.00")
            transaction_service.settle_transaction(closed)
            db.session.commit()
            _carry(seed_user, seed_periods[0], seed_periods[1])
            empty = spent.rolled_into

            [plan] = _preview(seed_user, seed_periods[1], seed_periods[2]).plans
            assert plan.block_reason_code == (
                carry_forward_service.BLOCK_CLOSED_TARGET
            )
            with pytest.raises(ValidationError, match="has already closed"):
                _carry(seed_user, seed_periods[1], seed_periods[2])
            db.session.rollback()
            assert empty.pay_period_id == seed_periods[1].id
