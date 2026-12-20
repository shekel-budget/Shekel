"""
Shekel Budget App -- Loan route package: standalone amortization schedule.

The full month-by-month amortization schedule, demoted off the loan detail page
(the Loop B rebuild: the schedule is a statement table the developer reaches
occasionally, not the page's centre of gravity) into its own route linked from
the detail page's footer.  Its rows are the balance seam's
(:func:`~app.services.balance_at.loan_schedule_rows`): what the loan's record
holds and then what its plan pays, off the one walk the loan card's balance and
payoff fold, so the table cannot diverge from the card.
"""

from flask import render_template

from app.routes.loan._bp import loan_bp
from app.routes.loan._helpers import (
    _load_route_context,
    _require_configured_loan,
    build_schedule_context,
    nothing_projected_context,
)
from app.services import balance_at
from app.utils.auth_helpers import require_owner


@loan_bp.route("/accounts/<int:account_id>/loan/schedule")
@require_owner
def schedule(account_id):
    """Standalone month-by-month amortization schedule for a loan.

    A schedule TABLE: the loan's recorded payments followed by the balance
    seam's forward plan (ruling **R-R88**), every row and every figure on it
    the seam's (:func:`~app.services.balance_at.loan_schedule_rows`).  Guards via
    :func:`._require_configured_loan`: a cross-owner / non-loan account 404s,
    an un-configured loan redirects to its detail page (the setup surface).  A
    loan with no row at all says why instead
    (:func:`._helpers.nothing_projected_context`).

    **It reads no clock of its own, and plan step X-au-g-2b is what removed the
    two reads it had** (ruling **R-IJ**): a rate for an ARM row without one, a
    state no row is in, and one escrow resolved at ``date.today()`` for every
    row of a 360-month table (finding **N-410**).  It handed the builder the
    loan's escrow lines from then until plan step recurrence:R16-f, to price
    each recorded row on its date; a row carries what its payment impounded
    now.
    """
    account, params, account_type = _require_configured_loan(account_id)
    ctx = _load_route_context(account)
    rows = balance_at.loan_schedule_rows(account, ctx.balance_ctx)
    return render_template(
        "loan/schedule.html",
        account=account,
        account_type=account_type,
        **build_schedule_context(rows, params),
        **({} if rows else nothing_projected_context(ctx)),
    )
