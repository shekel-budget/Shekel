"""Where a generate pass stops a loan payment: the loan's own payoff, a stored stop on the standing
payment, a second rule's authored bound, and the two other derived shapes (never paid off, an
empty window).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.recurrence import (
    EMPTY,
    INDEFINITE,
    NEVER_ENDS,
    ClosesOn,
    EndsOnDate,
    rule_occurrences,
)
from app.services.recurring_definition import resolved_definition
from tests._empty import EMPTY_LIST
from tests._test_helpers import create_loan_account, insert_trueup_event, loan_params_for, LoanSpec

from ._helpers import (
    ORIGINATION,
    PAYMENT_DAY,
    PAYOFF,
    PAST_PAYOFF,
    INSTALLMENTS,
    STALE_EARLY,
    STALE_LATE,
    _ctx,
    _short_loan,
    _payment,
    _second_payment,
    _restate_bound,
    _plan,
    _generate,
    _occurrences_stored,
)


class TestGenerationStopsWhenTheLoanDoes:
    """The loan's own stop reaches the plan, and the engine writes exactly that."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_loan_closes_when_this_module_says_it_does(self, app, seed_user):
        """Precondition for everything below: the door derives ``PAYOFF``.

        Stated as its own case so a fixture drift -- a term, a rate, a
        payment day -- fails HERE with the loan's own answer in the message,
        rather than as a mystery count two classes down.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()

            resolved = resolved_definition(template, _ctx(seed_user))

            assert resolved.closing.derived == ClosesOn(on=PAYOFF)
            assert resolved.closing.authored == NEVER_ENDS

    @pytest.mark.usefixtures("seed_periods")
    def test_the_rule_alone_names_an_installment_past_the_payoff(self, app, seed_user):
        """The control: the pure walk still emits ``PAST_PAYOFF``.

        Without this the assertions below could pass because the schedule
        simply did not reach a fourth occurrence, which would grade nothing.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()

            walked = [
                placement.occurrence for placement in rule_occurrences(
                    template.recurrence_rule, _ctx(seed_user).calendar(),
                )
            ]

            assert walked == [*INSTALLMENTS, PAST_PAYOFF]

    @pytest.mark.usefixtures("seed_periods")
    def test_the_plan_names_nothing_past_the_payoff(self, app, seed_user):
        """An unbounded rule's plan stops where the loan does."""
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()

            assert _plan(template, _ctx(seed_user)) == list(INSTALLMENTS)

    @pytest.mark.usefixtures("seed_periods")
    def test_the_engine_writes_exactly_those_rows(self, app, seed_user):
        """The transfer engine, not just the plan: three rows, none in May."""
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()

            created = _generate(template, _ctx(seed_user))
            db.session.commit()

            assert sorted(row.occurs_on for row in created) == list(INSTALLMENTS)
            assert _occurrences_stored(template) == list(INSTALLMENTS)


class TestAStoredStopOnTheStandingPaymentIsTheOwnersWord:
    """Ruling R-R82 at the one reader that MOVES MONEY, in both directions."""

    @pytest.mark.usefixtures("seed_periods")
    def test_an_earlier_stop_is_honoured_and_the_last_installment_is_not_written(
        self, app, seed_user,
    ):
        """An owner's stop in March on the loan's own payment stops the rows in March.

        Until plan step R7d-g this case was plan ledger row **D35**'s shape
        the other way round: the column held the chokepoints' cache one month
        early, the door read it as none (ruling **R-R56**), and the
        ``PAYOFF`` installment was written.  A date in that column is the
        owner's word now, so generation writes nothing past it -- and the
        summed plan honours the same stop (ruling **R-R37**), so a loan whose
        only payment stops after two installments never folds to zero and
        its derived stop is INDEFINITE: two readings of one fact, where the
        deleted arm had the plan honour a bound generation then ignored.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            _restate_bound(
                template.recurrence_rule, EndsOnDate(on=STALE_EARLY),
                _ctx(seed_user),
            )
            db.session.commit()
            assert template.recurrence_rule.end_date == STALE_EARLY, (
                "precondition: the column holds the owner's stop"
            )
            resolved = resolved_definition(template, _ctx(seed_user))
            assert resolved.closing.authored == EndsOnDate(on=STALE_EARLY)
            assert resolved.closing.derived == INDEFINITE, (
                "the plan did not honour the owner's stop: with the standing "
                "payment ending in March the loan cannot pay off"
            )

            created = _generate(template, _ctx(seed_user))
            db.session.commit()

            assert PAYOFF not in [row.occurs_on for row in created], (
                "the owner's stop did not bind generation: an installment was "
                "written past it"
            )
            assert _occurrences_stored(template) == list(INSTALLMENTS[:2])

    @pytest.mark.usefixtures("seed_periods")
    def test_a_later_stop_is_narrowed_to_the_loans_life(self, app, seed_user):
        """An owner's stop in December on the loan's own payment writes no row past the payoff.

        The same composition, the other way: both halves bind and the
        derived stop is the earlier, so the ``PAST_PAYOFF`` occurrence the
        owner's bound alone would admit is not written -- the row the loan
        fold would route whole to Refund.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            _restate_bound(
                template.recurrence_rule, EndsOnDate(on=STALE_LATE),
                _ctx(seed_user),
            )
            db.session.commit()
            resolved = resolved_definition(template, _ctx(seed_user))
            assert resolved.closing.authored == EndsOnDate(on=STALE_LATE)
            assert resolved.closing.derived == ClosesOn(on=PAYOFF)

            created = _generate(template, _ctx(seed_user))
            db.session.commit()

            assert PAST_PAYOFF not in [row.occurs_on for row in created], (
                "the owner's later stop bound generation alone; a payment was "
                "projected against a debt that is gone"
            )
            assert _occurrences_stored(template) == list(INSTALLMENTS)


class TestTheRulesOwnBoundStillBinds:
    """A SECOND definition into the loan: authored AND derived, never substituted.

    The first transfer into a loan is its standing payment, whose "Ends"
    control the form locks, so a case about a bound a form can AUTHOR needs a
    second definition.  (Until plan step R7d-g the first's column was also
    the chokepoints' cache and the door read it as such; the class above
    grades what a stored stop on it means now.)
    It pays :data:`SECOND_PAYMENT`, and that constant says why the loan still
    closes on 04-15 with it: the plan sums both definitions (plan step
    R16-b-2), so the pair below can tell an authored bound from the derived
    one only while the second payment leaves the payoff where it is.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_an_earlier_authored_bound_is_not_widened_by_the_loan(self, app, seed_user):
        """An owner who says "stop in March" is not overruled by a loan open to April."""
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            standing = _payment(db.session, seed_user, loan)
            standing.name = "The app-bounded payment"
            db.session.flush()
            second = _second_payment(db.session, seed_user, loan)
            db.session.commit()
            _restate_bound(
                second.recurrence_rule, EndsOnDate(on=STALE_EARLY),
                _ctx(seed_user),
            )
            db.session.commit()

            resolved = resolved_definition(second, _ctx(seed_user))
            assert resolved.closing.authored == EndsOnDate(on=STALE_EARLY), (
                "precondition: the second definition's bound is its owner's"
            )
            assert resolved.closing.derived == ClosesOn(on=PAYOFF), (
                "precondition: the second payment leaves the loan's own stop "
                "on 04-15, or this pair could not tell authored from derived"
            )
            assert _plan(second, _ctx(seed_user)) == list(INSTALLMENTS[:2])

    @pytest.mark.usefixtures("seed_periods")
    def test_a_later_authored_bound_is_narrowed_to_the_loans_life(self, app, seed_user):
        """An owner who says "run to December" gets rows only while the loan owes.

        The harness's fourth door: on the base tree a second definition bound
        ``2035-12-22`` wrote 65 rows to ``2031-08-22`` into a loan that closes
        ``2029-02-22`` -- thirty payments the loan would refund.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            standing = _payment(db.session, seed_user, loan)
            standing.name = "The app-bounded payment"
            db.session.flush()
            second = _second_payment(db.session, seed_user, loan)
            db.session.commit()
            _restate_bound(
                second.recurrence_rule, EndsOnDate(on=STALE_LATE),
                _ctx(seed_user),
            )
            db.session.commit()

            created = _generate(second, _ctx(seed_user))
            db.session.commit()

            assert sorted(row.occurs_on for row in created) == list(INSTALLMENTS)


class TestTheOtherTwoDerivedShapes:
    """``Indefinite`` narrows nothing; ``Empty`` names nothing."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_loan_that_never_pays_off_narrows_nothing(self, app, seed_user):
        """Negative amortization: the rule's own bound is the whole answer.

        The shape ``test_loan_recurrence_sync/test_the_payment_window.py``
        pins: a $240,000 / 30-year contract at 6% trued up to $900,000, whose
        $1,438.92 level payment (240,000 x 0.005 / (1 - 1.005^-360)) cannot
        cover 900,000 x 0.005 = $4,500.00 of monthly interest, so the balance
        GROWS.  A small stated
        payment on a healthy loan is NOT a substitute: the ESTIMATED tier's
        post-contractual extension lets a tiny payment clear a loan at its
        contractual last installment, and the window comes back a date.

        **The payment STATES that level figure** (plan step recurrence:R16-f).
        A DERIVE-mode payment priced it until then, and bills a term's last
        installment what closes the loan on its record since
        (ruling#3980): the growing balance's balloon, so it clears this loan at
        maturity (the case below).  A stated payment has no such arm, so it
        is the loan that never pays off.
        """
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Never Clears", principal=Decimal("240000.00"), rate=Decimal("0.06000"),
                    term=360, origination_date=ORIGINATION, payment_day=PAYMENT_DAY,
                ),
            )
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("900000.00"),
            )
            # The only payment into the loan: ``_second_payment`` is the
            # module's one MANUAL payment, the generic form's shape.
            template = _second_payment(
                db.session, seed_user, loan, amount=Decimal("1438.92"),
            )
            db.session.commit()

            resolved = resolved_definition(template, _ctx(seed_user))
            assert resolved.closing.derived == INDEFINITE, (
                "precondition: the loan never pays off"
            )
            assert _plan(template, _ctx(seed_user)) == [
                *INSTALLMENTS, PAST_PAYOFF,
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_derive_mode_payment_closes_a_growing_loan_with_its_balloon(self, app, seed_user):
        """ruling#3980: the term's last installment bills what closes the loan.

        The same growing loan as above, paid by the loan door's DERIVE-mode
        payment: every installment but the last bills the $1,438.92 level
        payment, which leaves the balance growing, and the 360th, due
        2056-01-15 (the 360th 15th from the first installment, 2026-02-15),
        bills the balloon that closes it, as a real note does.  So the loan
        closes on that day and the bound is a date, though one far past the
        saved schedule, which still names its four occurrences.  It read
        :data:`INDEFINITE` until plan step recurrence:R16-f, when the last
        installment billed the level payment too (finding REC-517).
        """
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Clears At Maturity", principal=Decimal("240000.00"),
                    rate=Decimal("0.06000"), term=360, origination_date=ORIGINATION,
                    payment_day=PAYMENT_DAY,
                ),
            )
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("900000.00"),
            )
            template = _payment(db.session, seed_user, loan)
            db.session.commit()

            resolved = resolved_definition(template, _ctx(seed_user))
            assert resolved.closing.derived == ClosesOn(on=date(2056, 1, 15))
            assert _plan(template, _ctx(seed_user)) == [
                *INSTALLMENTS, PAST_PAYOFF,
            ]

    @pytest.mark.usefixtures("seed_periods")
    def test_an_empty_window_names_no_occurrence_at_all(self, app, seed_user):
        """A loan cleared before its first installment generates nothing.

        Trued to zero on 2026-01-16, the day after origination and a month
        before the first installment: the derived window closes before the
        definition ever fires, which is CORRECT at nought occurrences (the
        state that held ``ck_recurrence_rules_valid_window`` back, plan ledger
        row D35).
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            insert_trueup_event(
                loan_params_for(db.session, loan.id), Decimal("0.00"),
                anchor_date=date(2026, 1, 16),
            )
            template = _payment(db.session, seed_user, loan)
            db.session.commit()

            resolved = resolved_definition(template, _ctx(seed_user))
            assert resolved.closing.derived == EMPTY, (
                "precondition: the loan closed before its first firing"
            )
            assert _plan(template, _ctx(seed_user)) == EMPTY_LIST
            assert _generate(template, _ctx(seed_user)) == EMPTY_LIST
