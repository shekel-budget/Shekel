"""
Shekel Budget App -- The app's books beside the BANK's own record

"Does my bank agree with my book, and where does it stop agreeing?"  Plan step
**bank_import:X-f6e-2**, ruling **R-GF**.

**It reports and it never refuses.**  R-GF settled that the comparison is an
instrument rather than a gate, on a measurement: after 230 accepted matches on
the developer's own data, 54 of 229 days agreed and 175 did not, worst
``$3,888.69`` -- because his app's opening assertion is 2026-03-27 where his
statement starts 2026-01-02 (finding **N-314**, owned by ``balance:X-f3c``).  A
refusal there would deadlock, since importing is what fixes the disagreement
and a first import has matched nothing.  So nothing on this page blocks
anything, and no figure it shows moves a balance.

**Why it lives beside the statements page rather than on it.**  The subject is
the same one -- what the bank said -- but the page is a per-day comparison over
a span, where ``statements`` is an upload form and a receipt.  It is the cut
:mod:`app.routes.accounts.difference` already made out of ``anchor`` along the
same seam: the write door and the read-only comparison of what it wrote are two
subjects, and the 1000-line module ceiling arrives for whichever of them grows.

**It gates on the account KIND as well as on ownership**
(:func:`~app.routes.accounts._cash_page.load_cash_account_or_404`), for exactly
the reason its sibling does: a loan or a property has no bank statement, its own
detail page 404s, and a fragment written without that gate is what plan step
X-f2-b's adversarial review caught rendering cash copy for an amortizing
account.

Services boundary: this module owns the HTTP-shaped concerns and delegates
every read to :mod:`app.services.bank_agreement`.
"""

from flask import render_template
from flask_login import current_user

from app.routes.accounts._asked_day import requested_day
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.routes.accounts._statement_receipt import EVIDENCE_COPY
from app.services import balance_at, bank_agreement, liability_sign
from app.services.account_projection import typed_balance_sets_it
from app.utils.auth_helpers import require_owner


@accounts_bp.route("/accounts/<int:account_id>/statements/agreement")
@require_owner
def statement_agreement(account_id):
    """Render this account's books beside the bank's, day by day.

    Args:
        account_id: The account to compare.

    Returns:
        The rendered page, or a 404 when the account is not the caller's or is
        a kind that has no bank statement -- the security response rule's
        answer for both "not found" and "not yours".
    """
    account = load_cash_account_or_404(account_id)
    agreement = bank_agreement.bank_agreement(
        account, balance_at.BalanceContext.build(current_user.id),
    )
    # Whether a run's anchor rests on a figure nothing confirmed is read off
    # the anchor value itself (``BankAnchor.unconfirmed``, decided in Python
    # on the enum member); with one anchor per run there is no single flag
    # for this route to compute.
    return render_template(
        "accounts/statement_agreement.html",
        account=account,
        agreement=agreement,
        evidence_copy=EVIDENCE_COPY,
        only_checks=not typed_balance_sets_it(account),
        owes=liability_sign.asks_owed(account.account_type),
    )


@accounts_bp.route("/accounts/<int:account_id>/statements/agreement/day")
@require_owner
def statement_agreement_day(account_id):
    """Render what makes up one day's difference, on both sides.

    The row's drill-down, fetched by htmx when the owner opens a day.

    Args:
        account_id: The account to explain.

    Returns:
        The rendered fragment, or a 404 for an account that is not the
        caller's, is a kind with no statement, or a ``day`` that is not a day.
        **A malformed day is a 404 rather than a rendered apology**
        (:func:`~._asked_day.requested_day`) -- the opposite of the
        difference preview's box, which a human is typing into.
    """
    account = load_cash_account_or_404(account_id)
    day = requested_day()
    return render_template(
        "accounts/_statement_agreement_day.html",
        account=account,
        only_checks=not typed_balance_sets_it(account),
        detail=bank_agreement.day_detail(
            account, balance_at.BalanceContext.build(current_user.id), day,
        ),
    )
