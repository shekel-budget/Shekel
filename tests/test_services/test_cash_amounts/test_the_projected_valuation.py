"""What of a still-projected row is to come, by the rule that prices it."""

from decimal import Decimal

import pytest

from app.exceptions import AmountUnresolvable
from app.services.cash_ledger import remaining_by_key
from tests._test_helpers import priced_alone

from ._helpers import _basis, _unsaved_row


class TestTheProjectedValuation:
    """What of a still-PROJECTED row is to come, by the rule that prices it.

    **This class was ``TestTheLiveOverride`` until plan step X-au-d**, and the
    rename is the change: there is no override.  A projected salary paycheck
    still reflects the CURRENT salary profile rather than a figure a later
    profile, calibration or code change invalidated -- but it does so because
    the profile is the ONLY producer of that figure, not because a read-time
    repair lays one over a stored copy.  ``income_amount``, which consumed that
    repair, collapsed onto the one valuation and was deleted rather than
    kept as a second spelling (``CLAUDE.md`` rule 14).

    The cases below are the same three claims restated against the model that
    replaced the seam, and the THIRD is a behaviour change rather than a
    rewording: an unanswered salary row used to fall back to its stored figure
    and now REFUSES, because there is no figure to fall back to.

    Moved from ``TestIncomeOverridesSeam`` (X-c2c2a) and from
    ``test_balance_resolver.py`` (the expense leg's precedence and the guard
    ordering, which arrived there at plan step X-c2c1).  The fourth
    ``TestIncomeOverridesSeam`` test did NOT move: it pins that the override is
    honoured in the POST-ANCHOR period specifically, which is a ``_calculator``
    branch rather than a valuation rule.

    It is asked of ``remaining_by_key`` (step#6239), with the
    row a set of one (:func:`~tests._test_helpers.priced_alone`,
    ruling#4123: callers price a set): nothing is recorded for these rows, so all of
    each is to come.  An unsaved row has no identity, so the
    door's loader leaves it alone and the valuation reads what the case set.
    """

    def test_a_declared_paycheck_contributes_its_profiles_net(self, app):
        """A salary row is worth what its profile pays for that period.

        The valuation reaches amount rule 2, which asks the pass's salary
        derivation.  The discriminator is the row's own column: a declared row
        holds none, so a valuation reading it would answer ``None`` rather than
        a figure.
        """
        with app.app_context():
            row = _unsaved_row(
                txn_id=101, effective_amount="2000.00",
                salary_shaped=True, pay_period_id=7,
            )
            basis = _basis(row, overrides={(101, 7): Decimal("2473.38")})

            assert row.estimated_amount is None
            assert priced_alone(remaining_by_key, row, basis) == Decimal("2473.38")

    def test_a_row_that_owns_its_figure_contributes_that_figure(self, app):
        """Rule 1, and the non-vacuity partner for the case above.

        Without it, a valuation that answered the salary derivation for EVERY
        row would pass -- and that valuation prices a haircut at a paycheck.
        """
        with app.app_context():
            row = _unsaved_row(txn_id=101, effective_amount="2000.00")
            basis = _basis(row)

            assert priced_alone(remaining_by_key, row, basis) == Decimal("2000.00")

    def test_a_paycheck_the_projection_does_not_cover_is_refused(self, app):
        """There is no fallback left, and that is plan step X-au-d's point.

        The derivation answers for ``(999, 7)`` and this row is ``(101, 7)``.
        Before the cutover such a row kept its stored figure -- which is
        precisely the stale cache ruling **R-FI** deletes -- and a valuation
        that still substituted one would be publishing it.  A refusal is never
        a fallback, so the rule raises and names the row.
        """
        with app.app_context():
            row = _unsaved_row(
                txn_id=101, effective_amount="2000.00",
                salary_shaped=True, pay_period_id=7,
            )
            basis = _basis(row, overrides={(999, 7): Decimal("5.00")})

            with pytest.raises(
                AmountUnresolvable, match="live recompute answered nothing",
            ):
                priced_alone(remaining_by_key, row, basis)
