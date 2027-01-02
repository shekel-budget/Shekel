"""A carried-forward leftover row takes the date its definition resolves in the target paycheck
(R-BAL44's arms, R-R97's tie-break), whatever the paycheck already holds of its item.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import carry_forward_service, recurrence_engine, transaction_service
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext
from app.services.carry_forward_service import _execute
from app.services.generation_schedule import GenerationSchedule
from app.services.one_off import PlacedDates, place_row_of, state_dates
from app.services.row_valuation import settled_figure
from tests._carried_envelopes import assert_rolled_into, envelope_item, purchase_on_jan_5
from tests._empty import EMPTY_LIST
from tests._events import events_of
from tests._test_helpers import (
    derived_span,
    generate_row_of,
    make_expense_template,
    resolved_amount,
    leftover_answer_for,
    row_to_place,
)
from tests._test_helpers import clear_the_schedule, given_another_schedule
from tests.oracles.recurrence_baseline import ANNUAL, MONTHLY


class TestACarriedForwardLeftoverRowIsDated:
    """A leftover row carries the date its definition resolves it on.

    **Developer ruling 2026-09-06** (the balance arc id is reserved and not
    yet minted, so this names the ruling by date rather than by an id that
    does not resolve).
    ``_create_target_override_row`` copied its source's ``template_id`` and
    wrote ``due_date = None``, so no screen could say when its money is owed.
    """

    def _dated_monthly_envelope(self, seed_user, seed_periods):
        """Return (template, canonical rows) for a monthly-on-the-15th envelope.

        The cadence matters: an every-paycheck rule names no day of the month,
        and ``compute_due_date`` dates such a row from its period's START --
        which would make "the definition's date" and "the paycheck's start"
        the same answer, and a case that cannot tell its two candidates apart
        grades neither.
        """
        template = envelope_item(
            seed_user, name="Monthly Envelope",
        )
        # ``envelope_item`` gives an every-paycheck rule; this
        # cadence has to name a day, so the rule is re-authored.
        given_another_schedule(template, MONTHLY, fires_on_day=15)
        created = recurrence_engine.generate_for_template(
            template,
            GenerationSchedule.for_period_ids(
                BalanceContext.build(seed_user["user"].id),
                {p.id for p in seed_periods},
            ),
            seed_user["scenario"].id,
        )
        db.session.flush()
        return template, created

    def _roll_into_a_period_whose_only_row_is_gone(
        self, seed_user, seed_periods, template, created,
    ):
        """Force the CREATE branch and return the fresh override row.

        Soft-deleting the target's canonical is one of the two states
        ``_classify_leftover_target`` answers CREATE for (the other is a
        finalised row), and it is the one that needs no settlement record.
        """
        # A monthly cadence fires in only some of ten biweekly paychecks, so
        # the two ends are taken from the rows the engine actually placed
        # rather than from fixed period indices.
        by_period = {p.id: p for p in seed_periods}
        placed = sorted(created, key=lambda t: t.due_date)
        source, target_canonical = placed[0], placed[1]
        target_period = by_period[target_canonical.pay_period_id]
        oracle_due = target_canonical.due_date
        # Soft-deleting the target's only row is one of the two states
        # ``_classify_leftover_target`` answers CREATE for; the other is a
        # finalised row, and this one needs no settlement record.
        target_canonical.is_deleted = True
        db.session.commit()

        carry_forward_service.carry_forward_unpaid(
            source.pay_period_id, target_period.id,
            seed_user["scenario"].id,
            balance_ctx=BalanceContext.build(seed_user["user"].id),
        )
        db.session.commit()

        fresh = (
            db.session.query(Transaction)
            .filter_by(
                template_id=template.id,
                pay_period_id=target_period.id,
                scenario_id=seed_user["scenario"].id,
                is_deleted=False,
            ).one()
        )
        assert fresh.id != source.id
        assert fresh.is_override is True
        return fresh, oracle_due, target_period

    def test_the_row_takes_the_date_its_definition_places_in_that_paycheck(
        self, app, seed_user, seed_periods,
    ):
        """The leftover is dated like the definition's OWN row in that paycheck.

        Graded against the row the ENGINE generated there.  **That is a
        different call PATH, not a different producer** -- the engine's date
        comes from ``_amounts._derive_row_fields``, which calls the same
        ``compute_due_date`` -- so this equality grades rule 14's "one walk"
        claim (the two sites cannot drift) and NOT the date's correctness.
        The correctness half is the two assertions below it: the rule was
        authored to fire on the 15th, and no paycheck in this schedule opens
        on a 15th, so both are facts about the fixture that hold whatever
        ``compute_due_date`` answers.
        """
        with app.app_context():
            template, created = self._dated_monthly_envelope(
                seed_user, seed_periods,
            )
            fresh, oracle_due, target_period = (
                self._roll_into_a_period_whose_only_row_is_gone(
                    seed_user, seed_periods, template, created,
                )
            )

            assert fresh.due_date is not None
            assert fresh.due_date == oracle_due
            # The rule fires on the 15th and no paycheck in this schedule
            # opens on one -- so "the definition's day" and "the paycheck's
            # start" are genuinely different answers here, which is what makes
            # the equality above a measurement rather than a coincidence.
            assert fresh.due_date.day == 15
            assert fresh.due_date != derived_span(target_period).start_date

    def test_a_rule_less_definitions_envelope_takes_the_rollover(
        self, app, seed_user, seed_periods,
    ):
        """A CLEARED cadence's envelope row settles at its purchases; the leftover is PLACED.

        **This case has pinned THREE behaviours in turn.**  Until plan step
        balance:X-bi-7a a rule-less definition's envelope row took the
        rollover through a ``rule is None`` arm of ``_leftover_due_date``,
        giving a definition that places ONE row two -- and R-BAL20's *one
        placed occurrence* made that a defect, so X-bi-7a moved such a row
        WHOLE (option (i) of ``from_scratch_architecture.md`` 10.4 trace 4)
        and this case asserted *one row of the definition, the same one, now
        in the target*.  R-BAL24 then amended the premise -- a rule-less
        definition holds *its placed rows* -- and a row
        moved whole into a paycheck already holding its sibling collided on
        the occurrence index (finding **BAL-496**).  **Ruling R-BAL44**
        (developer 2026-09-16, leaf 7b-3): a rule-less ENVELOPE takes the
        rollover like a recurring one.  The source settles at its purchases
        (`$30.00`, which is what happened) and the unspent `$70.00` rolls into
        a row of the definition PLACED in the target through
        ``one_off.place_row_of`` -- due on the target's start, budgeting `$0.00`
        of its own (R-BAL43: one occurrence among many).
        """
        with app.app_context():
            template = envelope_item(
                seed_user, name="Father's Day",
            )
            source = generate_row_of(template, seed_periods[0])
            clear_the_schedule(template)
            purchase_on_jan_5(source, "30.00")
            db.session.commit()
            source_id = source.id
            assert source.is_placed is True

            count = carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            assert count == 1
            rows = (
                db.session.query(Transaction)
                .filter_by(
                    template_id=template.id,
                    scenario_id=seed_user["scenario"].id,
                    is_deleted=False,
                )
                .order_by(Transaction.id)
                .all()
            )
            assert [row.id for row in rows][0] == source_id and len(rows) == 2
            source, placed = rows
            # The source stayed put, settled at what was spent, purchase kept.
            assert source.pay_period_id == seed_periods[0].id
            assert source.status.is_settled is True
            assert settled_figure(source) == Decimal("30.00")
            assert [one.amount for one in events_of(source)] == [Decimal("30.00")]
            # The leftover's row: the definition's, given no day and so due on
            # the target's start, $0.00 of its own and worth the leftover.
            target_start = derived_span(seed_periods[1]).start_date
            assert placed.pay_period_id == seed_periods[1].id
            assert placed.template_id == template.id
            assert placed.due_date == target_start
            assert placed.stated_due_date is None
            assert placed.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert_rolled_into(placed, "70.00", source, own="0.00")
            assert placed.amount_source_id is None
            assert not events_of(placed)

    def test_a_rule_less_envelopes_leftover_tops_up_a_projected_sibling(
        self, app, seed_user, seed_periods,
    ):
        """R-BAL44's TOP_UP arm: the target already holds the definition's row, open."""
        with app.app_context():
            template = envelope_item(
                seed_user, name="Father's Day",
            )
            source = generate_row_of(template, seed_periods[0])
            sibling = generate_row_of(template, seed_periods[1])
            clear_the_schedule(template)
            purchase_on_jan_5(source, "30.00")
            db.session.commit()
            sibling_id = sibling.id

            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            db.session.expire_all()
            rows = (
                db.session.query(Transaction)
                .filter_by(template_id=template.id, is_deleted=False)
                .order_by(Transaction.id).all()
            )
            assert [row.id for row in rows] == [source.id, sibling_id]
            sibling = rows[1]
            # `$100.00` of its own budget plus the `$70.00` leftover.
            assert_rolled_into(sibling, "170.00", rows[0], own="100.00")
            assert rows[0].status.is_settled is True

    @pytest.mark.parametrize(
        ("given", "taken_by"), [(-1, "dated"), (0, "undated"), (2, "undated")],
        ids=["the day before", "its payday", "two days on"],
    )
    def test_of_two_rows_there_the_earlier_day_shown_takes_the_money(
        self, app, seed_user, seed_periods, given, taken_by,
    ):
        """One of the two was given no day, so the day it shows is compared (step#6536).

        The target holds two rows of the item: one given no day, due on its payday, and
        one given a day *given* days from it.  The earlier takes the $70.00, and on the
        payday itself, where both are due together, the one added first does
        (step#6532): the two come to one total whichever holds the money.
        """
        with app.app_context():
            template = envelope_item(seed_user, name="Father's Day")
            source, undated, dated = (
                generate_row_of(template, period) for period in seed_periods[:3]
            )
            clear_the_schedule(template)
            undated.stated_due_date = None
            dated.pay_period_id = undated.pay_period_id
            dated.stated_due_date = undated.payday + timedelta(days=given)
            purchase_on_jan_5(source, "30.00")
            db.session.commit()
            assert undated.id < dated.id

            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            taker, other = (
                (dated, undated) if taken_by == "dated" else (undated, dated)
            )
            assert source.rolled_into is taker
            # $100.00 of its own and the $70.00; the other keeps its $100.00.
            assert_rolled_into(taker, "170.00", source, own="100.00")
            assert resolved_amount(other) == Decimal("100.00")

    def test_the_schedules_amount_takes_it_before_one_added_beside_it(
        self, app, seed_user, seed_periods,
    ):
        """$100.00 of the schedule's and $25.00 added, due first: the $100.00 takes the $70.00."""
        with app.app_context():
            template = envelope_item(seed_user, name="Groceries")
            source, planned = (
                generate_row_of(template, period) for period in seed_periods[:2]
            )
            target = derived_span(seed_periods[1])
            added = place_row_of(
                template, target,
                row_to_place("25.00", due_date=target.start_date - timedelta(days=1)),
                scenario_id=seed_user["scenario"].id,
            )
            purchase_on_jan_5(source, "30.00")
            db.session.commit()
            assert added.due_date < planned.due_date

            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            assert_rolled_into(planned, "170.00", source)
            assert resolved_amount(added) == Decimal("25.00")

    def test_beside_a_row_that_has_closed_the_money_takes_a_row_of_its_own(
        self, app, seed_user, seed_periods,
    ):
        """The next paycheck's row is paid, so the $70.00 waits in a new one beside it.

        As a repeating item's does.  It was refused while a one-time item held one row a
        paycheck (step#6532).
        """
        with app.app_context():
            template = envelope_item(
                seed_user, name="Father's Day",
            )
            source = generate_row_of(template, seed_periods[0])
            sibling = generate_row_of(template, seed_periods[1])
            clear_the_schedule(template)
            purchase_on_jan_5(source, "30.00")
            purchase_on_jan_5(sibling, "5.00")
            db.session.commit()
            transaction_service.settle_transaction(sibling, submitted=None)
            db.session.commit()
            assert sibling.status.is_settled is True

            plan = carry_forward_service.preview_carry_forward(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            assert plan.any_blocked is False
            assert plan.plans[0].target_estimated_after == Decimal("70.00")

            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            placed = source.rolled_into
            assert settled_figure(source) == Decimal("30.00")
            assert placed.pay_period_id == seed_periods[1].id
            assert placed.id not in (source.id, sibling.id)
            assert_rolled_into(placed, "70.00", source, own="0.00")
            # The paid one still cost $5.00, and nothing was carried into it.
            assert settled_figure(sibling) == Decimal("5.00")
            assert sibling.carried_from == EMPTY_LIST

    def test_a_source_the_owner_dated_on_the_targets_start_carries_too(
        self, app, seed_user, seed_periods,
    ):
        """The $70.00 waits in a row due the day its own envelope was due.

        The two are due on one day, which was refused until step#6532.
        """
        with app.app_context():
            template = envelope_item(
                seed_user, name="Father's Day",
            )
            source = generate_row_of(template, seed_periods[0])
            clear_the_schedule(template)
            purchase_on_jan_5(source, "30.00")
            target_start = derived_span(seed_periods[1]).start_date
            state_dates(source, PlacedDates(target_start, None))
            db.session.commit()
            assert source.stated_due_date == target_start

            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            placed = source.rolled_into
            assert placed.pay_period_id == seed_periods[1].id
            assert (placed.due_date, source.due_date) == (target_start, target_start)
            assert_rolled_into(placed, "70.00", source, own="0.00")

    def test_a_plain_placed_row_moves_in_beside_its_sibling(
        self, app, seed_user, seed_periods,
    ):
        """An unpaid bill moves whole into a paycheck that holds one of its item (step#6532).

        Each is a purchase of its own: $40.00 carried and $25.00 there, $65.00 planned in
        the paycheck, and neither amount is changed.
        """
        with app.app_context():
            template = make_expense_template(
                db.session, seed_user, amount="40.00", name="Amazon",
                category_key="Groceries", is_envelope=True,
            )
            source = generate_row_of(template, seed_periods[0])
            sibling = generate_row_of(template, seed_periods[1])
            clear_the_schedule(template)
            state_own_amount(sibling, Decimal("25.00"))
            template.leftover_answer_id = leftover_answer_for()
            db.session.commit()
            assert source.is_placed and not source.tracks_purchases

            plan = carry_forward_service.preview_carry_forward(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            assert plan.any_blocked is False
            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            db.session.expire_all()
            assert [
                (row.pay_period_id, resolved_amount(row), row.status.is_settled)
                for row in (source, sibling)
            ] == [
                (seed_periods[1].id, Decimal("40.00"), False),
                (seed_periods[1].id, Decimal("25.00"), False),
            ]

    def test_the_leftover_never_takes_its_items_price(
        self, app, seed_user, seed_periods,
    ):
        """Answered "use the template's amount", it is worth the `$100.00` carried, as before.

        No schedule wrote it, so its item's `$100.00` is not its amount (a Decision on
        step#6532): given it, the paycheck would plan `$200.00` of an envelope its owner
        deleted there.
        """
        with app.app_context():
            template, created = self._dated_monthly_envelope(
                seed_user, seed_periods,
            )
            fresh, _, _ = self._roll_into_a_period_whose_only_row_is_gone(
                seed_user, seed_periods, template, created,
            )
            fresh_id = fresh.id

            recurrence_engine.resolve_conflicts(
                [fresh_id], action="update",
                ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            kept = db.session.get(Transaction, fresh_id)
            assert kept.estimated_amount == Decimal("0.00")
            assert kept.is_override is True
            assert resolved_amount(kept) == Decimal("100.00")

    def test_the_earliest_occurrence_dates_the_row_where_the_rule_fires_twice(
        self, app, seed_user, seed_periods,
    ):
        """R-R97's tie-break: two occurrences in one paycheck, the first one dates it.

        A paycheck of 28 days or more can seat two occurrences of one monthly
        rule (a monthly-paid owner, plan step R13), and the leftover row answers
        neither.  Ruling **R-R97** dates it on the EARLIEST -- the occurrence
        ``_context._leftover_recipient`` would bump -- which is what makes the
        choice a rule and not an accident of iteration order.  Asked of the
        dating function directly, because the occurrences reach it ascending
        from ``recurrence_engine.occurrences_in_period`` and it is this
        function's ``[0]`` that states the rule.
        """
        # pylint: disable=protected-access
        with app.app_context():
            template = envelope_item(seed_user, name="Twice")
            given_another_schedule(template, MONTHLY, fires_on_day=15)
            period = derived_span(seed_periods[1])
            first = period.start_date + timedelta(days=2)
            second = period.start_date + timedelta(days=9)

            assert _execute._leftover_due_date(
                template, period, (
                    recurrence_engine.PlannedOccurrence(first, 1, period),
                    recurrence_engine.PlannedOccurrence(second, 2, period),
                ),
            ) == first
            # And where the rule fires nowhere in it, the payday.
            assert _execute._leftover_due_date(
                template, period, (),
            ) == period.start_date


    def test_a_definition_that_does_not_fire_in_that_paycheck_still_dates_it(
        self, app, seed_user, seed_periods,
    ):
        """THE BRANCH THIS CONSTRUCTOR EXISTS FOR: dated on the target's payday.

        ``_create_target_override_row``'s own docstring names it: "a yearly
        Father's Day envelope rolling into an off-anniversary period".  The
        rule names NO occurrence in the target paycheck, so there is no
        definition-placed row for the leftover to be dated like, and ruling
        **R-R97** (plan step recurrence:R5-a) dates it on that paycheck's
        payday -- the date R-BAL22 gives any row answering no occurrence.
        Until R5-a it was a COUNTERFACTUAL: ``compute_due_date`` answered from
        ``(rule, period)`` alone with the rule's day of month in the month the
        paycheck opened in, which could fall OUTSIDE the target paycheck --
        before it opened, reading overdue at birth.

        """
        with app.app_context():
            template = envelope_item(
                seed_user, name="Father's Day",
            )
            # The source is the engine's row under the every-paycheck cadence
            # the definition was created with; the owner then RE-AUTHORS the
            # cadence to one that fires in JUNE, against a schedule running
            # 2026-01-02 to 2026-05-21 -- so the engine places no row in any
            # seed period and the CREATE branch is the only one reachable.
            generate_row_of(template, seed_periods[0])
            given_another_schedule(
                template, ANNUAL, fires_on_day=15, fires_in_month=6,
            )
            db.session.commit()

            carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id,
                seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            fresh = (
                db.session.query(Transaction)
                .filter_by(
                    template_id=template.id,
                    pay_period_id=seed_periods[1].id,
                    scenario_id=seed_user["scenario"].id,
                    is_deleted=False,
                ).one()
            )
            assert fresh.is_override is True
            # The target's payday (R-R97): the rule fires nowhere in it.
            assert fresh.due_date == derived_span(seed_periods[1]).start_date
            # It budgets nothing of its own, so it is worth the `$100.00` carried.
            assert resolved_amount(fresh) == Decimal("100.00")
