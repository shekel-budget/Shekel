"""When a loan has no confirmed rows to read, and where the walk answers instead."""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.scenario import Scenario
from app.services import balance_at, loan_loaders
from app.services.balance_at import BalanceContext
from tests._empty import EMPTY_LIST
from tests._test_helpers import create_settled_transfer, seam_confirmed_rows

from ._helpers import (
    _ANCHOR_BALANCE,
    _P1,
    _AS_OF,
    _balance,
    _make_loan,
    _settle,
    _rows,
)


class TestConfirmedRowsGuards:
    """When a loan has no record to read rows off -- and where the walk answers.

    Each guard gives the loan page's schedule no confirmed rows.  *They answered
    ``None``, a view withheld, until task#4006 deleted the view: every
    reader of one read it as no rows.*
    """

    def test_no_baseline_scenario_has_no_rows(self, app, seed_user, seed_periods):
        """No scenario -> no rows, though the loan's baseline holds a payment."""
        with app.app_context():
            loan = _make_loan(seed_user)
            _settle(seed_user, loan, seed_periods[_P1])
            db.session.commit()
            assert len(_rows(loan, seed_user)) == 1
            ctx = BalanceContext(
                user_id=seed_user["user"].id, scenario=None, as_of=_AS_OF,
            )
            assert balance_at.loan_confirmed_rows(loan, ctx) == EMPTY_LIST

    def test_an_account_that_is_not_a_configured_loan_has_no_rows(self, app, seed_user):
        """A non-loan account -> no rows (its walk carries no calendar).

        The WALK is asked whether the account is a configured loan, not
        ``LoanParams`` again: an account with none walks to an empty
        :class:`LoanLedgerWalk`, whose stream has no calendar.  One load, one
        source -- the origination date the rows are numbered from cannot be
        mismatched to the walk they are folded from.
        """
        with app.app_context():
            checking = seed_user["account"]
            assert loan_loaders.load_loan_params(checking.id) is None
            assert _rows(checking, seed_user) == EMPTY_LIST

    def test_an_as_of_before_origination_has_no_rows(self, app, seed_user, seed_periods):
        """Before the loan exists -> no rows, though its walk answers for the date.

        A loan configured before it closes HAS an opening fact, so its walk
        folds on a read before it.  The loan originates 2026-03-01 and its Apr 1
        installment is paid that day, so a read on 2026-02-20 has seen no
        payment and one on 2026-04-01 has.  *The seam withheld its confirmed
        view before origination by a guard of its own until task#4006:
        the view carried a balance that seeded the forward projection (a zero
        there collapsed a 360-row schedule to none, outage B-1) until
        task#4165.  The rows need no guard: the settle door and the database
        refuse money dated on or before a loan's first day (card step#2436), so
        no payment is visible before it.*
        """
        with app.app_context():
            loan = _make_loan(
                seed_user, origination_date=date(2026, 3, 1),
                anchor_date=date(2026, 3, 2),
            )
            create_settled_transfer(
                seed_user, seed_user["account"], loan,
                seed_periods[6], settled_on=date(2026, 4, 1),
                due_date=date(2026, 4, 1),
            )
            db.session.commit()
            assert _rows(loan, seed_user, date(2026, 2, 20)) == EMPTY_LIST
            assert [
                row.payment_date
                for row in _rows(loan, seed_user, date(2026, 4, 1))
            ] == [date(2026, 4, 1)]

    def test_a_what_if_scenario_folds_its_own_anchors_not_the_baseline_payments(
        self, app, seed_user, seed_periods,
    ):
        """Scenario scoping holds: a what-if sees the anchors, never the payments.

        The baseline carries a settled $1,000 payment; a second scenario carries
        none.  The walk is scenario-scoped through its settled-payment load, so
        the what-if folds the loan's ANCHORS alone -- $100,000, the trueup value,
        with no rows -- while the baseline's row is untouched.  (The posting
        reader returned ``None`` here, because the what-if had no postings at
        all; answering from the anchors is the same fact its fallback replay
        would have reconstructed, arrived at directly.)
        """
        with app.app_context():
            loan = _make_loan(seed_user)
            _settle(seed_user, loan, seed_periods[_P1])
            what_if = Scenario(
                user_id=seed_user["user"].id, name="What-if", is_baseline=False,
            )
            db.session.add(what_if)
            db.session.commit()

            baseline_rows = _rows(loan, seed_user)
            assert _balance(loan, seed_user) == Decimal("99500.00")
            assert len(baseline_rows) == 1

            what_if_rows = seam_confirmed_rows(loan.id, what_if.id, _AS_OF)
            assert _balance(
                loan, seed_user, scenario_id=what_if.id,
            ) == _ANCHOR_BALANCE
            assert what_if_rows == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_a_configured_loan_with_no_payments_has_no_rows(self, app, seed_user):
        """No confirmed payment yet reads no rows, over a walk that still answers.

        The loan exists and its anchors fold to the trueup balance; a row is a
        payment, and there is none.
        """
        with app.app_context():
            loan = _make_loan(seed_user)
            db.session.commit()

            assert _rows(loan, seed_user) == EMPTY_LIST
            assert _balance(loan, seed_user) == _ANCHOR_BALANCE


# ``TestAWithheldViewResolvesExactlyAsTheUnseededResolver`` retired at plan step
# recurrence:R16-f (ruling R-R53).  It pinned a withheld confirmed view, here a
# read before origination, seeding the resolver exactly as no seed did, and
# with it the resolver's contractual schedule.  The resolver takes no view since
# (``loan_resolver.resolve_loan`` reads the loan's terms and rates alone), and
# there is no view since task#4006.  The contract a loan not yet
# originated still bills is ``test_balance_at/test_loan_origination``'s.
