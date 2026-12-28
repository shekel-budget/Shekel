"""Loan recurrence sync tests: the closing bound's column is never written, and which recurring
payment is the loan's standing one.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services import balance_at, loan_recurrence_sync
from app.services.balance_at import BalanceContext
from app.services.recurrence import ClosesOn
from app.services.loan_loaders import load_loan_params
from app.models.transfer_template import TransferTemplate
from tests._test_helpers import (
    bind_rule_to_loan,
    create_account_of_type,
    create_loan_account,
    freeze_today,
    LoanSpec,
    make_every_period_rule,
    make_expense_template,
    make_loan_payment_template,
    make_transfer_template,
    state_end,
    state_template_price,
)
from tests._test_helpers import clear_the_schedule
from tests.oracles.recurrence_baseline import EVERY_PERIOD

from ._helpers import _window


class TestTheClosingBoundIsNeverWritten:
    """The opening-only sync, driven directly against a resolvable loan (plan step R7d-g).

    ``sync_loan_payment_start`` is what ``sync_recurring_payment_bounds``
    became when its closing half was deleted: it re-derives the standing
    payment's ``starts_on`` from the loan's contract and touches NOTHING else.
    Every case here that used to assert a written ``end_date`` now asserts
    the column is left exactly as the owner stored it -- NULL, a date, or a
    count -- while the resolver still answers the payoff the column used to
    cache.  A mutation that restores the deleted write (any assignment to
    ``end_date`` or ``max_occurrences`` in the sync) turns the three
    survival cases red.
    """

    @pytest.fixture(autouse=True)
    def _frozen(self, monkeypatch):
        """Freeze today mid-loan so the projected schedule is deterministic."""
        freeze_today(monkeypatch, date(2026, 7, 1))

    def _loan(self, seed_user, db_session):
        """A 24-month $12,000 loan originated 2025-01-01, with NO payments made."""
        return create_loan_account(
            seed_user, db_session,
            LoanSpec(
                name="Recurring Loan", principal=Decimal("12000.00"), rate=Decimal("0.05000"),
                term=24, origination_date=date(2025, 1, 1),
            ),
        )

    def _current_loan(self, seed_user, db_session):
        """A 24-month $12,000 loan originating TODAY -- nothing overdue yet."""
        return create_loan_account(
            seed_user, db_session,
            LoanSpec(
                name="Current Loan", principal=Decimal("12000.00"), rate=Decimal("0.05000"),
                term=24, origination_date=date(2026, 7, 1),
            ),
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_current_loan_leaves_the_column_NULL_and_the_resolver_answers_the_payoff(
        self, app, seed_user,
    ):
        """The control that used to read ``end_date == 2028-07-01`` off the column.

        Originated on the as-of, so its whole 24-month term is ahead of it and
        every installment is synthesized at the contractual P&I: the fold
        reaches zero on the contractual last installment, 2028-07-01.  That
        date is the RESOLVER's answer and nothing else's: the column stays
        NULL through the sync, and the composed door's derived stop is what
        generation and every display read (plan steps R7d-c-2, R7d-d).
        """
        with app.app_context():
            loan = self._current_loan(seed_user, db.session)
            tpl = make_loan_payment_template(db.session, seed_user, loan)
            db.session.commit()
            rule = tpl.recurrence_rule
            assert rule.end_date is None

            loan_recurrence_sync.sync_loan_payment_start(loan.id)
            db.session.commit()
            db.session.refresh(rule)

            assert rule.end_date is None
            assert rule.max_occurrences is None
            ctx = BalanceContext.build(seed_user["user"].id, date(2026, 7, 1))
            assert _window(tpl, ctx) == ClosesOn(on=date(2028, 7, 1))

    @pytest.mark.parametrize(
        ("end_date", "max_occurrences"),
        [
            pytest.param(None, None, id="unbounded"),
            pytest.param(date(2027, 3, 1), None, id="an owner's date"),
            pytest.param(None, 12, id="an owner's count"),
        ],
    )
    @pytest.mark.usefixtures("seed_periods")
    def test_a_stored_closing_bound_survives_the_sync_in_every_shape(
        self, app, seed_user, end_date, max_occurrences,
    ):
        """The column is the owner's word and the sync does not read it, let alone write it.

        Until plan step R7d-g the sync REPLACED whatever stood here with the
        derived payoff -- a date, and a count too (the crash plan step R7b-3's
        bound type made impossible).  Ruling **R-R82** keeps a stop authored
        before a definition became the standing payment, so all three shapes
        must come back untouched, on a loan whose derived payoff (2028-07-01)
        differs from every one of them.  Written around the form door, which
        refuses a stated bound on a standing payment; the sync must not be a
        second door.
        """
        with app.app_context():
            loan = self._current_loan(seed_user, db.session)
            tpl = make_loan_payment_template(db.session, seed_user, loan)
            rule = tpl.recurrence_rule
            state_end(rule, end_date=end_date, max_occurrences=max_occurrences)
            db.session.commit()

            loan_recurrence_sync.sync_loan_payment_start(loan.id)
            db.session.commit()
            db.session.refresh(rule)

            assert rule.end_date == end_date
            assert rule.max_occurrences == max_occurrences

    @pytest.mark.usefixtures("seed_periods")
    def test_a_start_that_would_pass_an_authored_stop_is_REFUSED_not_written(self, app, seed_user):
        """The one pair ``ck_recurrence_rules_valid_window`` refuses that a loan edit can reach.

        The standing payment carries an owner's stop (ruling **R-R82**) two
        days after its derived first installment; the loan's ``payment_day``
        then moves the installment past it.  Written, that pair is the
        constraint's ``IntegrityError`` out of an ordinary loan edit; so the
        sync refuses BEFORE writing, naming the transfer, and leaves both the
        start and the stop as they were.  The refusal is fired here rather
        than assumed: the same edit with the stop one day LATER goes through
        and moves the start.
        """
        with app.app_context():
            loan = self._current_loan(seed_user, db.session)
            tpl = make_loan_payment_template(db.session, seed_user, loan)
            bind_rule_to_loan(tpl.recurrence_rule, loan.id)
            db.session.commit()
            rule = tpl.recurrence_rule
            first_installment = rule.newest.starts_on
            assert first_installment == date(2026, 8, 1)
            state_end(rule, end_date=date(2026, 8, 3))
            db.session.commit()

            params = load_loan_params(loan.id)
            params.payment_day = 15
            db.session.flush()

            with pytest.raises(ValidationError) as refused:
                loan_recurrence_sync.sync_loan_payment_start(loan.id)
            assert tpl.name in str(refused.value)
            assert "Aug 15, 2026" in str(refused.value)
            assert "Aug 3, 2026" in str(refused.value)
            db.session.rollback()
            db.session.refresh(rule)
            assert rule.newest.starts_on == first_installment
            assert rule.end_date == date(2026, 8, 3)

            # The control: a stop the moved start does NOT pass is left alone
            # and the start moves.
            state_end(rule, end_date=date(2026, 8, 15))
            db.session.commit()
            params = load_loan_params(loan.id)
            params.payment_day = 15
            db.session.flush()
            loan_recurrence_sync.sync_loan_payment_start(loan.id)
            db.session.commit()
            db.session.refresh(rule)
            assert rule.newest.starts_on == date(2026, 8, 15)
            assert rule.end_date == date(2026, 8, 15)

    @pytest.mark.usefixtures("seed_periods")
    def test_the_refusal_is_graded_on_the_STORED_start_of_a_paycheck_rule(self, app, seed_user):
        """An every-paycheck payment stores its installment's PAYDAY, and that is what is graded.

        The contract's first installment 2026-08-15 (``payment_day`` 15) is
        hosted by the paycheck opening 2026-08-14 on this biweekly schedule,
        so the write door stores 08-14.  An owner's stop ON 08-14 is a valid
        stored pair and the edit goes through -- a comparison against the RAW
        installment would have refused it (an adversarial review of R7d-g-1
        found the first cut doing exactly that); a stop on 08-13 is refused,
        and the sentence names Aug 14, the date the row would have held, not
        Aug 15.
        """
        with app.app_context():
            loan = self._current_loan(seed_user, db.session)
            tpl = make_loan_payment_template(
                db.session, seed_user, loan, cadence=EVERY_PERIOD,
            )
            bind_rule_to_loan(tpl.recurrence_rule, loan.id)
            db.session.commit()
            rule = tpl.recurrence_rule
            assert rule.newest.starts_on == date(2026, 7, 31), (
                "precondition: the 08-01 installment is hosted by the paycheck "
                f"opening 07-31, got {rule.newest.starts_on}"
            )

            state_end(rule, end_date=date(2026, 8, 14))
            db.session.commit()
            params = load_loan_params(loan.id)
            params.payment_day = 15
            db.session.flush()
            loan_recurrence_sync.sync_loan_payment_start(loan.id)
            db.session.commit()
            db.session.refresh(rule)
            assert rule.newest.starts_on == date(2026, 8, 14)
            assert rule.end_date == date(2026, 8, 14)

            # Back to the 1st (start 07-31), then a stop the 15th's payday
            # would pass.  The stop is set only once the start is back below
            # it: the table refuses the other order, which is the CHECK doing
            # its job on this test's own bare write.
            params = load_loan_params(loan.id)
            params.payment_day = 1
            db.session.flush()
            loan_recurrence_sync.sync_loan_payment_start(loan.id)
            db.session.commit()
            db.session.refresh(rule)
            assert rule.newest.starts_on == date(2026, 7, 31)
            state_end(rule, end_date=date(2026, 8, 13))
            db.session.commit()
            params = load_loan_params(loan.id)
            params.payment_day = 15
            db.session.flush()
            with pytest.raises(ValidationError) as refused:
                loan_recurrence_sync.sync_loan_payment_start(loan.id)
            assert "Aug 14, 2026" in str(refused.value)
            assert "Aug 15, 2026" not in str(refused.value)
            db.session.rollback()

    @pytest.mark.usefixtures("seed_periods")
    def test_no_template_is_a_noop(self, app, seed_user):
        """A loan with no recurring transfer is a safe no-op (no crash)."""
        with app.app_context():
            loan = self._loan(seed_user, db.session)
            # No template created; the sync must return cleanly.
            loan_recurrence_sync.sync_loan_payment_start(loan.id)
            db.session.commit()

    def test_unconfigured_account_is_a_noop(self, app, seed_user):
        """A non-loan account with no recurring transfer is a safe no-op.

        Returns at the template check, before the loan is consulted at all.
        """
        with app.app_context():
            loan_recurrence_sync.sync_loan_payment_start(
                seed_user["account"].id,
            )
            db.session.commit()

    @pytest.mark.usefixtures("seed_periods")
    def test_an_amortizing_account_without_params_is_a_noop(self, app, seed_user):
        """A MORTGAGE-typed account with a recurring transfer but NO LoanParams.

        The not-a-loan guard's own shape, and it is reachable: an account whose
        TYPE is amortizing but whose loan details were never filled in still
        classifies as amortizing, so a transfer settling into it reaches the
        loan-side reconcile.  With no params there is no contract to derive a
        start from, and the sync must return before reading one.
        """
        with app.app_context():
            acct = create_account_of_type(
                seed_user, db.session, "Mortgage", "Unconfigured Mortgage",
            )
            db.session.flush()
            assert load_loan_params(acct.id) is None, (
                "precondition: this account must have NO LoanParams"
            )
            make_loan_payment_template(db.session, seed_user, acct)
            db.session.commit()

            loan_recurrence_sync.sync_loan_payment_start(acct.id)
            db.session.commit()


class TestIsStandingLoanPayment:
    """WHICH definition is the loan's standing payment -- asked once, off the pass.

    Plan step R7b-4 made this the ONE predicate the recurrence form's two bound
    controls lock on and the two crafted-POST refusals fire on, because the
    form was asking a DIFFERENT question and the two disagreed on live data:
    ``_recurrence_form_refusals.is_loan_payment`` reads
    ``settings is not None``, and neither of the developer's real loan payments
    carries a ``loan_payment_settings`` row -- so the R7b-3 "Ends" lock never
    fired on either loan and a typed end date would have been silently
    overwritten by the next payoff-affecting edit.

    **Since plan step R7d-f it is ``is_standing_loan_payment(template, ctx)``**
    and answers from the read pass's memoised loan resolution
    (``resolved_loan(...).standing``, the oldest definition) rather than
    re-running the two lookups the pass already held (plan ledger row
    **N-511**).  It no longer claims to name
    "the definition this module writes BOTH bounds for" -- ruling **R-R29**
    keeps only the opening bound written -- but the SET it names is unchanged,
    so every arm below is the arm it was.

    Every arm is exercised, and the THREE False ones are the point: a predicate
    that only ever returns True where it is asked is indistinguishable from no
    predicate.  Each False arm is a state in which
    :func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`
    writes nothing for the template (no rule, not a configured loan, not the
    account's active payment).
    """

    @staticmethod
    def _ctx(seed_user):
        """Return the read pass the identity is read off."""
        return BalanceContext.build(seed_user["user"].id)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_loans_active_recurring_payment_owns_its_window(self, app, seed_user):
        """The True arm: exactly the template the opening-bound sync writes for."""
        with app.app_context():
            loan = create_loan_account(seed_user, db.session)
            template = make_loan_payment_template(db.session, seed_user, loan)
            db.session.flush()

            assert balance_at.is_standing_loan_payment(template, self._ctx(seed_user)) is True

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transfer_into_a_NON_loan_owns_nothing(self, app, seed_user):
        """The destination must be a CONFIGURED loan (``LoanParams``).

        Mirrors the sync's ``load_loan_params(...) is None`` return: a savings
        contribution has no contractual installment and no payoff, so nothing
        derives its bounds and its form must let the user set them.
        """
        with app.app_context():
            savings = create_account_of_type(
                seed_user, db.session, "Savings", name="Rainy Day",
            )
            template = make_transfer_template(db.session, seed_user, savings)
            db.session.flush()

            assert balance_at.is_standing_loan_payment(template, self._ctx(seed_user)) is False

    @pytest.mark.usefixtures("seed_periods")
    def test_a_SECOND_recurring_payment_into_one_loan_owns_nothing(self, app, seed_user):
        """Only the template the lookup RETURNS is the one written for.

        ``active_recurring_transfer_template`` answers ONE active recurring
        transfer into the account, so a second is never synced -- and its form
        must therefore not claim its bounds come from the loan. This is the arm
        the older predicate got wrong in the other direction: both templates
        carry settings if both were created through the loan flow, so
        ``settings is not None`` would lock BOTH, and the user would be told
        two different rules were derived from one payoff.

        **Asserted as "exactly one", not "the first one", and the difference is
        a real property of the lookup**: it is ``.first()`` with no
        ``ORDER BY``, so which row PostgreSQL returns is unspecified. That is
        pre-existing and deliberate -- its own docstring calls two recurring
        transfers into one account "a user misconfiguration, not a modeled
        case" -- and pinning a particular winner here would assert something
        the query does not promise. What matters for the lock is that the two
        templates never both claim it.
        """
        with app.app_context():
            loan = create_loan_account(seed_user, db.session)
            first = make_loan_payment_template(db.session, seed_user, loan)
            # Built directly: the shared helper hardcodes one name and
            # ``uq_transfer_templates_user_name`` refuses a second.
            second = TransferTemplate(
                user_id=seed_user["user"].id,
                newest_from_account_id=seed_user["account"].id,
                newest_to_account_id=loan.id,
                name="Second Payment Into One Loan",
            )
            db.session.add(second)
            db.session.flush()
            state_template_price(second, Decimal("50.00"))
            # The definition first, then the cadence onto it (plan step R-F6).
            make_every_period_rule(db.session, second)
            db.session.flush()

            ctx = self._ctx(seed_user)
            owned = [
                balance_at.is_standing_loan_payment(first, ctx),
                balance_at.is_standing_loan_payment(second, ctx),
            ]
            assert owned.count(True) == 1, (
                f"exactly one of two recurring payments into one loan may own "
                f"its validity window, got {owned}"
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_definition_that_does_not_repeat_owns_nothing(self, app, seed_user):
        """No rule means no bounds to derive.

        Mirrors the sync's ``template.recurrence_rule is None`` return, and it
        is what stops a one-time transfer into a loan rendering locked
        controls for a rule that does not exist.
        """
        with app.app_context():
            loan = create_loan_account(seed_user, db.session)
            template = make_loan_payment_template(db.session, seed_user, loan)
            clear_the_schedule(template)

            assert balance_at.is_standing_loan_payment(template, self._ctx(seed_user)) is False

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transaction_template_owns_nothing(self, app, seed_user):
        """A kind with no destination account at all answers False, not raises.

        The two form helpers are deliberately kind-agnostic -- they render
        transaction templates through the same call -- so the predicate has to
        answer for a row that carries no ``to_account_id``.
        """
        with app.app_context():
            template = make_expense_template(db.session, seed_user)
            db.session.flush()

            assert balance_at.is_standing_loan_payment(template, self._ctx(seed_user)) is False
