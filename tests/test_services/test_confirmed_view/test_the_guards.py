"""When the confirmed view withholds an answer, and where it no longer does."""

from datetime import date
from decimal import Decimal

from app.models.scenario import Scenario
from app.services import balance_at, loan_loaders
from app.services.balance_at import BalanceContext
from tests._test_helpers import seam_confirmed_view

from ._helpers import (
    _ORIGINATION_PRINCIPAL,
    _ORIGINATION_DATE,
    _ANCHOR_BALANCE,
    _P1,
    _AS_OF,
    _balance,
    _make_loan,
    _settle,
    _view,
)


class TestConfirmedViewGuards:
    """When the view withholds an answer -- and where it no longer does.

    Every ``None`` gives the loan page's schedule no confirmed rows, so a
    withheld view is never a wrong one.  It seeded the resolver from the loan's
    latest assertion instead until plan step recurrence:R16-f (the anchor
    replay it routed to until plan step recurrence:R16-e).
    """

    def test_no_baseline_scenario_returns_none(self, app, db, seed_user):
        """No scenario -> ``None`` (there is no scenario to scope the walk to)."""
        with app.app_context():
            loan = _make_loan(seed_user)
            db.session.commit()
            ctx = BalanceContext(
                user_id=seed_user["user"].id, scenario=None, as_of=_AS_OF,
            )
            assert balance_at.confirmed_view(loan, ctx) is None

    def test_an_account_that_is_not_a_configured_loan_returns_none(
        self, app, db, seed_user,
    ):
        """A non-loan account -> ``None`` (its walk carries no opening fact).

        The view asks the WALK whether the account is a configured loan rather
        than re-loading ``LoanParams``: an account with none walks to an empty
        :class:`LoanLedgerWalk`, which carries no ``is_opening`` anchor.  One
        load, one source -- the origination date the rows are numbered from
        cannot be mismatched to the walk they are folded from.
        """
        with app.app_context():
            checking = seed_user["account"]
            assert loan_loaders.load_loan_params(checking.id) is None
            assert _view(checking, seed_user) is None

    def test_an_as_of_before_origination_returns_none(
        self, app, db, seed_user, seed_periods,
    ):
        """Before the loan exists -> ``None``: a loan not yet taken out has no record.

        A loan configured before it closes HAS an opening fact, so its walk
        answers for a date before it; the view withholds instead, as the loan
        owes nothing then (``balance_at.positions``' not-yet-originated rule).
        *The guard kept the fold's honest ``0.00`` out of the view's balance
        too, which seeded the forward projection until plan step
        recurrence:R16-f -- seeding zero collapsed a 360-row schedule to none
        and held $200,000 flat forever (outage B-1) -- until plan task plan#4165
        deleted the balance.*

        NEGATIVE CONTROL: delete the origination guard in ``confirmed_view`` and
        this returns ``ConfirmedLedgerView(history_rows=[])``.
        """
        with app.app_context():
            loan = _make_loan(seed_user)
            db.session.commit()
            assert _ORIGINATION_DATE == date(2025, 1, 1)
            assert _view(loan, seed_user, date(2024, 12, 31)) is None
            # ...and on the origination date itself it answers, holding the
            # opening principal flat (nothing has been paid yet).
            opening = _view(loan, seed_user, _ORIGINATION_DATE)
            assert _balance(
                loan, seed_user, _ORIGINATION_DATE,
            ) == _ORIGINATION_PRINCIPAL
            assert opening.history_rows == []

    def test_a_what_if_scenario_folds_its_own_anchors_not_the_baseline_payments(
        self, app, db, seed_user, seed_periods,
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

            baseline_view = _view(loan, seed_user)
            assert _balance(loan, seed_user) == Decimal("99500.00")
            assert len(baseline_view.history_rows) == 1

            what_if_view = seam_confirmed_view(loan.id, what_if.id, _AS_OF)
            assert _balance(
                loan, seed_user, scenario_id=what_if.id,
            ) == _ANCHOR_BALANCE
            assert what_if_view.history_rows == []

    def test_a_configured_loan_with_no_payments_has_no_rows_but_a_view(
        self, app, db, seed_user, seed_periods,
    ):
        """No confirmed payment yet reads ``[]`` rows -- never ``None``.

        The loan exists and its anchors fold, so the view ANSWERS: an empty
        confirmed slice, over a walk folding to the trueup balance.  ``None``
        is the three guards' answer alone, for a loan with no record to read.
        *It sent the resolver back to the latest assertion until plan step
        recurrence:R16-f, and the view carried the balance until plan task
        plan#4165.*
        """
        with app.app_context():
            loan = _make_loan(seed_user)
            db.session.commit()

            view = _view(loan, seed_user)
            assert view.history_rows == []
            assert _balance(loan, seed_user) == _ANCHOR_BALANCE


# ``TestAWithheldViewResolvesExactlyAsTheUnseededResolver`` retired at plan step
# recurrence:R16-f (ruling R-R53).  It pinned a withheld view (``None``, here a
# read before origination) seeding the resolver exactly as no seed did, and
# with it the resolver's contractual schedule.  The resolver takes no view since
# (``loan_resolver.resolve_loan`` reads the loan's terms and rates alone), so a
# withheld view has nothing to seed; what the loan page's composer does with one
# is ``test_loan_resolver``'s ``TestComputePayoffScenarios.test_the_rows_are_the_views``,
# and the contract a loan not yet originated still bills is
# ``test_balance_at/test_loan_origination``'s.
