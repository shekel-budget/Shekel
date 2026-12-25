"""A carry is a link: whatever the source records afterwards, the target follows.

Plan step balance:X-ax (ruling#3973, ruling#3976 and ruling#3978; finding#1426,
once N-249, and finding#4553).  Carry-forward settles an envelope and names the row its
unspent budget rolls into; the amount model works the money out each time that row is
priced.  ``test_the_carried_amount.py`` grades the model over links written by hand; every
case here makes the carry through ``carry_forward_unpaid`` and changes the source through
the door the owner, or the bank's statement, uses.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.services import (
    carry_forward_service,
    entry_service,
    recurrence_engine,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.row_valuation import settled_figure
from tests._test_helpers import (
    definition_firing_twice_in_a_paycheck,
    generate_row_of,
    observed,
    populate_in_a_fresh_pass,
    repriced_by_the_owner,
    typed,
    leftover_answer_for,
)
from tests._test_helpers import clear_the_schedule

from ._helpers import (
    _add_entry,
    _assert_rolled_into,
    _create_envelope_template,
    _fires_in_no_seed_paycheck,
    _plan_of,
)


def _carry(seed_user, source_period, target_period):
    """Carry *source_period*'s unpaid rows into *target_period* and commit."""
    carry_forward_service.carry_forward_unpaid(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()


def _preview(seed_user, source_period, target_period):
    """Return what the confirmation says carrying *source_period* would do."""
    return carry_forward_service.preview_carry_forward(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )


def _late_purchase(seed_user, row, figure):
    """Record a purchase on *row* through the add door, dated in the paycheck."""
    entry = entry_service.create_entry(
        transaction_id=row.id,
        user_id=seed_user["user"].id,
        details=entry_service.EntryDetails(
            figure=figure, description="Late purchase",
            purchased_on=date(2026, 1, 9),
        ),
    )
    db.session.commit()
    return entry


def _carried(seed_user, seed_periods, *purchases):
    """Return ``(source, target, entries)``: a `$100.00` envelope carried one paycheck on.

    The target paycheck already holds the definition's row, so its own amount
    is `$100.00` in every case.
    """
    template = _create_envelope_template(seed_user)
    source = generate_row_of(template, seed_periods[0])
    target = generate_row_of(template, seed_periods[1])
    entries = [_add_entry(source, seed_user, amount) for amount in purchases]
    db.session.commit()
    _carry(seed_user, seed_periods[0], seed_periods[1])
    return source, target, entries


class TestALateChangeOnTheSourceMovesTheTarget:
    """The two rows always divide the budgets they hold between them.

    Two `$100.00` budgets stand across the two paychecks, so what the source
    recorded plus what the target is worth is `$200.00` before and after every
    change that does not overspend the source.  finding#1426: the target
    kept the leftover worked out on the day of the carry.
    """

    def test_a_purchase_added(self, app, db, seed_user, seed_periods):
        """`$65.00` spent, then `$10.00` more: `100 + (100 - 75) = $125.00`."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")
            _assert_rolled_into(target, "135.00", source)

            _late_purchase(seed_user, source, typed(Decimal("10.00")))

            assert settled_figure(source) == Decimal("75.00")
            _assert_rolled_into(target, "125.00", source)
            assert settled_figure(source) + _plan_of(target) == Decimal("200.00")

    def test_a_purchase_removed(self, app, db, seed_user, seed_periods):
        """`$40.00` and `$25.00` spent, the `$25.00` removed: `100 + (100 - 40) = $160.00`."""
        with app.app_context():
            source, target, (_, errant) = _carried(
                seed_user, seed_periods, "40.00", "25.00",
            )
            _assert_rolled_into(target, "135.00", source)

            entry_service.delete_entry(errant.id, seed_user["user"].id)
            db.session.commit()

            assert settled_figure(source) == Decimal("40.00")
            _assert_rolled_into(target, "160.00", source)
            assert settled_figure(source) + _plan_of(target) == Decimal("200.00")

    def test_a_purchase_corrected_by_hand(
        self, app, db, seed_user, seed_periods,
    ):
        """The question's own figures: a `$57.96` purchase that was `$67.96`.

        Two `$500.00` envelopes.  The next is worth ``500 + (500 - 57.96) =
        $942.04``, and after the correction ``500 + (500 - 67.96) = $932.04``,
        in one step (**ruling#4901**).
        """
        with app.app_context():
            template = _create_envelope_template(
                seed_user, amount="500.00",
            )
            source = generate_row_of(template, seed_periods[0])
            target = generate_row_of(template, seed_periods[1])
            purchase = _add_entry(source, seed_user, "57.96")
            db.session.commit()
            _carry(seed_user, seed_periods[0], seed_periods[1])
            _assert_rolled_into(target, "942.04", source)

            entry_service.update_entry(
                purchase.id, seed_user["user"].id,
                figure=typed(Decimal("67.96")),
            )
            db.session.commit()

            assert settled_figure(source) == Decimal("67.96")
            _assert_rolled_into(target, "932.04", source)

    def test_a_purchase_re_costed_from_a_statement(
        self, app, db, seed_user, seed_periods,
    ):
        """The bank took `$62.40`, not `$65.00`: `100 + (100 - 62.40) = $137.60`.

        The statement matcher's own write: ``update_entry`` with a figure the
        bank's line stated.
        """
        with app.app_context():
            source, target, (purchase,) = _carried(
                seed_user, seed_periods, "65.00",
            )

            entry_service.update_entry(
                purchase.id, seed_user["user"].id,
                figure=observed(Decimal("62.40")),
            )
            db.session.commit()

            assert settled_figure(source) == Decimal("62.40")
            _assert_rolled_into(target, "137.60", source)

    def test_a_refund(self, app, db, seed_user, seed_periods):
        """A `-$20.00` refund on `$65.00` spent: `100 + (100 - 45) = $155.00`."""
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")

            _late_purchase(seed_user, source, observed(Decimal("-20.00")))

            assert settled_figure(source) == Decimal("45.00")
            _assert_rolled_into(target, "155.00", source)

    def test_an_overspend_after_the_carry_stops_at_the_targets_own_amount(
        self, app, db, seed_user, seed_periods,
    ):
        """`$115.00` spent of `$100.00`: ``max(100 - 115, 0) = 0``, so `$100.00`.

        The overspent `$15.00` is in the source's record and is never taken out
        of the next paycheck's own budget, which is what an envelope already
        overspent on the day of its carry does.
        """
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")

            _late_purchase(seed_user, source, typed(Decimal("50.00")))

            assert settled_figure(source) == Decimal("115.00")
            _assert_rolled_into(target, "100.00", source)

    def test_a_change_reaches_the_end_of_a_chain(
        self, app, db, seed_user, seed_periods,
    ):
        """Two carries on, a `$10.00` purchase in the first paycheck still arrives.

        * first: `$65.00` of `$100.00` spent, `$35.00` rolls;
        * second: worth `$135.00`, `$50.00` spent, `$85.00` rolls;
        * third: worth `$185.00`.

        `$10.00` more on the first: `$25.00` rolls, the second was worth
        `$125.00` and rolls `$75.00`, and the third is worth `$175.00`.
        """
        with app.app_context():
            first, second, _ = _carried(seed_user, seed_periods, "65.00")
            third = generate_row_of(first.template, seed_periods[2])
            _add_entry(second, seed_user, "50.00")
            db.session.commit()
            _carry(seed_user, seed_periods[1], seed_periods[2])
            _assert_rolled_into(third, "185.00", second)

            _late_purchase(seed_user, first, typed(Decimal("10.00")))

            _assert_rolled_into(second, "125.00", first)
            _assert_rolled_into(third, "175.00", second)

    def test_an_actual_typed_on_an_envelope_that_recorded_nothing(
        self, app, db, seed_user, seed_periods,
    ):
        """Nothing spent, carried whole, then `$20.00` typed as its Actual: `$180.00`.

        The source closed at `$0.00` with its whole `$100.00` rolled on
        (`$200.00`).  Typing what it cost writes ONE payment movement, which is
        not a purchase, so a carry that read the purchases alone would leave
        `$200.00` beside the `$20.00` just recorded: `$220.00` out of two
        `$100.00` budgets.
        """
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods)
            _assert_rolled_into(target, "200.00", source)

            transaction_service.apply_requested_status(
                source, source.status_id,
                stated=transaction_service.StatedRecord(
                    figure=typed(Decimal("20.00")),
                ),
            )
            db.session.commit()

            assert settled_figure(source) == Decimal("20.00")
            assert source.purchases == []
            _assert_rolled_into(target, "180.00", source)


class TestAFullySpentEnvelopeIsLinkedToo:
    """ruling#3976: nothing rolls on the day, and a later removal still does."""

    def test_a_purchase_removed_later_rolls_forward(
        self, app, db, seed_user, seed_periods,
    ):
        """`$60.00` and `$40.00` spent, the `$40.00` removed: `$100.00` becomes `$140.00`."""
        with app.app_context():
            source, target, (_, errant) = _carried(
                seed_user, seed_periods, "60.00", "40.00",
            )
            _assert_rolled_into(target, "100.00", source)

            entry_service.delete_entry(errant.id, seed_user["user"].id)
            db.session.commit()

            _assert_rolled_into(target, "140.00", source)

    def test_a_row_is_created_to_point_at_where_the_paycheck_holds_none(
        self, app, db, seed_user, seed_periods,
    ):
        """No row in the target: one appears worth `$0.00`, then `$40.00` on a removal.

        The definition fires in no seed paycheck, so the engine generates
        nothing there.  The confirmation says the row will be created, at
        `$0.00`.
        """
        with app.app_context():
            template = _create_envelope_template(seed_user)
            source = generate_row_of(template, seed_periods[0])
            _fires_in_no_seed_paycheck(template)
            _add_entry(source, seed_user, "60.00")
            errant = _add_entry(source, seed_user, "40.00")
            db.session.commit()

            [plan] = _preview(seed_user, seed_periods[0], seed_periods[1]).plans
            assert plan.target_will_be_generated is True
            assert plan.target_estimated_before == Decimal("0.00")
            assert plan.target_estimated_after == Decimal("0.00")

            _carry(seed_user, seed_periods[0], seed_periods[1])
            target = source.rolled_into
            assert target.pay_period_id == seed_periods[1].id
            _assert_rolled_into(target, "0.00", source, own="0.00")

            entry_service.delete_entry(errant.id, seed_user["user"].id)
            db.session.commit()

            _assert_rolled_into(target, "40.00", source, own="0.00")

    def test_a_closed_target_refuses_it_and_names_a_remedy_that_works(
        self, app, db, seed_user, seed_periods,
    ):
        """A rule-less envelope whose next row has closed: refused, mark it paid.

        It has no unspent amount to move by hand, so neither the confirmation
        nor the refusal may offer only that.  The remedy each names is then
        carried out: the envelope settles at the `$100.00` it spent, linked to
        nothing.
        """
        with app.app_context():
            template = _create_envelope_template(seed_user, name="Father's Day")
            source = generate_row_of(template, seed_periods[0])
            sibling = generate_row_of(template, seed_periods[1])
            clear_the_schedule(template)
            _add_entry(source, seed_user, "100.00")
            _add_entry(sibling, seed_user, "5.00")
            transaction_service.settle_transaction(sibling)
            db.session.commit()

            [plan] = _preview(seed_user, seed_periods[0], seed_periods[1]).plans
            assert plan.block_reason_code == (
                carry_forward_service.BLOCK_CLOSED_TARGET
            )
            assert plan.block_reason.endswith(
                "so there is no row for it to carry into.  "
                "It is fully spent, so mark it paid yourself instead."
            )
            with pytest.raises(
                ValidationError, match="mark this envelope paid if it is fully spent",
            ):
                _carry(seed_user, seed_periods[0], seed_periods[1])
            db.session.rollback()
            assert source.settled_on is None

            transaction_service.settle_transaction(source)
            db.session.commit()
            assert settled_figure(source) == Decimal("100.00")
            assert source.rolled_into is None


class TestTheTargetKeepsItsOwnPrice:
    """The carried money sits on top of whatever the target's own amount is."""

    def test_use_the_templates_amount_keeps_the_carried_money(
        self, app, db, seed_user, seed_periods,
    ):
        """A target re-priced to `$250.00`, handed back: `$285.00`, then `$135.00`.

        `$35.00` rolled in.  The recurrence chooser's "use the template's
        amount" replaces the owner's `$250.00` with the definition's `$100.00`
        and leaves the `$35.00` on top (ruling#3978).
        """
        with app.app_context():
            source, target, _ = _carried(seed_user, seed_periods, "65.00")
            repriced_by_the_owner(target, "250.00")
            db.session.commit()
            assert _plan_of(target) == Decimal("285.00")

            recurrence_engine.resolve_conflicts(
                [target.id], action="update",
                ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()

            _assert_rolled_into(target, "135.00", source)


class TestTwoEnvelopesOfOneDefinitionInOneCarry:
    """One definition's envelopes land in one row, decided once (finding#4553)."""

    @staticmethod
    def _pair(seed_user):
        """Return ``(template, sources, paychecks)``: one paycheck holding the definition twice.

        The pinned 60-day calendar: the definition names the 1st of May and of
        June in the second paycheck, the sources' (`$30.00` and `$50.00` spent
        of `$100.00` each, so `$70.00` and `$50.00` roll), and the 1st of July
        and of August in the third, the target's.
        """
        template, _, source_period = definition_firing_twice_in_a_paycheck(
            db.session, seed_user, name="Spending Money",
        )
        template.leftover_answer_id = leftover_answer_for(is_envelope=True)
        populate_in_a_fresh_pass(seed_user["user"].id, [source_period.id])
        sources = _rows_in(template, source_period)
        assert len(sources) == 2, "fixture: two envelopes in one paycheck"
        for source, spent in zip(sources, ("30.00", "50.00")):
            _add_entry(source, seed_user, spent)
        db.session.commit()
        target_period = (
            db.session.query(PayPeriod)
            .filter(
                PayPeriod.user_id == seed_user["user"].id,
                PayPeriod.start_date > source_period.start_date,
            )
            .order_by(PayPeriod.start_date)
            .first()
        )
        return template, sources, (source_period, target_period)

    def test_into_a_paycheck_holding_two_rows_of_it(self, app, db, seed_user):
        """Both roll into the earlier row: `100 + 70 + 50 = $220.00`, as confirmed.

        The confirmation allowed this batch and Confirm refused it: the first
        carry flagged the earlier row as the owner's, and the second then read
        the two rows as ambiguous.  The plans add up in order, `$170.00` and
        then `$220.00`, where each named the row's `$100.00` by itself.
        """
        with app.app_context():
            template, sources, periods = self._pair(seed_user)
            populate_in_a_fresh_pass(seed_user["user"].id, [periods[1].id])
            db.session.commit()
            earlier, later = _rows_in(template, periods[1])

            plans = _preview(seed_user, *periods).plans
            assert [plan.blocked for plan in plans] == [False, False]
            assert plans[0].target_estimated_before == Decimal("100.00")
            assert plans[0].target_estimated_after == (
                plans[1].target_estimated_before
            )
            assert plans[1].target_estimated_after == Decimal("220.00")

            _carry(seed_user, *periods)

            _assert_rolled_into(earlier, "220.00", *sources)
            _assert_rolled_into(later, "100.00")

    def test_into_a_paycheck_holding_none_creates_one_row(
        self, app, db, seed_user,
    ):
        """One row is created and holds both: `0 + 70 + 50 = $120.00`.

        The definition stops firing there, so the row is a fresh one, and only
        the first plan says it will be created.
        """
        with app.app_context():
            template, sources, periods = self._pair(seed_user)
            # Yearly on 15 June: inside the sources' paycheck (1 May to 29
            # June) and not the target's (30 June to 28 August).
            _fires_in_no_seed_paycheck(template)
            db.session.commit()

            plans = _preview(seed_user, *periods).plans
            assert [plan.target_will_be_generated for plan in plans] == [
                True, False,
            ]
            assert plans[0].target_estimated_before == Decimal("0.00")
            assert plans[1].target_estimated_after == Decimal("120.00")

            _carry(seed_user, *periods)

            [created] = _rows_in(template, periods[1])
            _assert_rolled_into(created, "120.00", *sources, own="0.00")


def _rows_in(template, period):
    """Return *template*'s live rows in *period*, by the occurrence each answers."""
    return (
        db.session.query(Transaction)
        .filter_by(
            template_id=template.id, pay_period_id=period.id, is_deleted=False,
        )
        .order_by(Transaction.occurs_on, Transaction.id)
        .all()
    )
