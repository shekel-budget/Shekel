"""What asking the loan costs and keeps: a definition that pays no loan reads no loan, one pass
folds a loan once, and the maintain pass retires what the loan no longer justifies.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import recurrence_engine
from app.services.generation_schedule import GenerationSchedule
from app.services.recurrence import ClosesOn, rule_occurrences
from app.services.recurring_definition import resolved_definition
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    capture_sql_statements,
    create_account_of_type,
    insert_trueup_event,
    loan_params_for,
    make_expense_template,
    make_transfer_template,
)

from ._helpers import (
    INSTALLMENTS,
    _ctx,
    _short_loan,
    _payment,
    _plan,
    _generate,
    _maintain,
    _seam_reads,
    _occurrences_stored,
)


class TestDefinitionsNoLoanBounds:
    """A destination that is not a loan, and a definition with no destination."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transfer_into_a_savings_account_is_untouched(self, app, seed_user):
        """No derived stop, so the plan is the rule's own answer."""
        with app.app_context():
            savings = create_account_of_type(
                seed_user, db.session, "Savings", name="Rainy Day",
            )
            template = make_transfer_template(db.session, seed_user, savings)
            db.session.commit()
            ctx = _ctx(seed_user)

            resolved = resolved_definition(template, ctx)
            assert resolved.closing.derived is None

            walked = [
                placement.occurrence for placement in rule_occurrences(
                    template.recurrence_rule, ctx.calendar(),
                )
            ]
            assert _plan(template, ctx) == walked
            assert walked, "precondition: the every-paycheck rule fires at all"

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transaction_template_costs_the_door_no_query(self, app, seed_user):
        """An expense pays into no account, so the door asks nothing of the seam.

        Measured, not argued: on a pass whose calendar is already memoised, the
        plan reads none of the five tables a loan fold reads
        (:data:`_SEAM_TABLES`, graded on ``FROM <table>``).  A loan lookup or
        a params load here would be a per-template cost on every generate of
        the schedule.
        """
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            db.session.commit()
            ctx = _ctx(seed_user)
            schedule = GenerationSchedule.for_pass(ctx)
            # Warm what is not under test: the pass's calendar memo, and the
            # committed template's expired attributes, which the ORM reloads
            # on first touch with its joined relationships.
            ctx.calendar()
            assert template.recurrence_rule is not None

            _, statements = capture_sql_statements(
                lambda: recurrence_engine.resolve_generation_plan(
                    template, schedule, ctx.scenario_id, None,
                    block_message="test",
                ),
            )

            assert _seam_reads(statements) == EMPTY_LIST, (
                "a transaction template's plan folded something for a "
                "definition that pays into nothing"
            )


class TestTheLoanIsFoldedOncePerPass:
    """Two definitions into one loan, one pass: the loan resolves once."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_second_definition_reads_the_first_ones_fold(self, app, seed_user):
        """The pass memoises the loan; the plan does not re-fold it per template.

        The first definition's plan folds the loan -- its params, its shadows,
        its standing payment; the second definition's plan, on the same pass,
        reads none of those tables again.  Counted on the statements rather
        than on a spy, because a spy on the memo's filler could be satisfied
        by a second memo nobody shares.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            first = _payment(db.session, seed_user, loan)
            first.name = "The app-bounded payment"
            db.session.flush()
            second = _payment(db.session, seed_user, loan)
            db.session.commit()
            ctx = _ctx(seed_user)
            schedule = GenerationSchedule.for_pass(ctx)
            ctx.calendar()
            assert second.recurrence_rule is not None

            def _plan_for(template):
                return lambda: recurrence_engine.resolve_generation_plan(
                    template, schedule, ctx.scenario_id, None,
                    block_message="test",
                )

            _, on_first = capture_sql_statements(_plan_for(first))
            _, on_second = capture_sql_statements(_plan_for(second))

            assert "budget.loan_params" in _seam_reads(on_first), (
                "precondition: the first definition's plan folded the loan"
            )
            assert _seam_reads(on_second) == EMPTY_LIST, (
                "the second definition into the same loan folded it again "
                "on the same pass"
            )


class TestTheMaintainPassRetiresWhatTheLoanNoLongerJustifies:
    """The retire direction, through the pass that can retire."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_true_up_that_moves_the_payoff_earlier_retires_the_rows_past_it(
        self, app, seed_user,
    ):
        """Rows generated to April; the loan cleared in February; March and April go.

        The true-up is recorded the way the balance true-up door records one
        -- an anchor event reconciled into the ledger -- WITHOUT the
        chokepoint's column sync, so the column still says the OLD payoff.
        On the tree before this step the maintain pass honoured that column
        and retired nothing.  ``regenerate_for_template`` removes an empty
        projected row the rule no longer names (ruling R-R19), which is what
        makes the retire branch reachable here.

        The maintain pass runs on a LATER day than the generate: a loan
        cleared on 2026-02-20 is retired only on a pass whose ``as_of`` has
        reached that day, and its closing date is then the day it last became
        closed (plan step ``recurrence:R7d-h``).
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            _generate(template, _ctx(seed_user))
            db.session.commit()
            assert _occurrences_stored(template) == list(INSTALLMENTS), (
                "precondition: three installments stand"
            )

            cleared_on = date(2026, 2, 20)
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("0.00"),
                anchor_date=cleared_on,
            )
            db.session.commit()
            later = date(2026, 3, 1)
            resolved = resolved_definition(template, _ctx(seed_user, later))
            assert resolved.closing.derived == ClosesOn(on=cleared_on), (
                "precondition: the loan now closes in February"
            )

            created = _maintain(template, _ctx(seed_user, later))
            db.session.commit()

            assert created == EMPTY_LIST
            assert _occurrences_stored(template) == [INSTALLMENTS[0]], (
                "the March and April installments were left projected "
                "against a loan cleared in February"
            )
