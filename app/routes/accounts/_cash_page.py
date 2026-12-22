"""
Shekel Budget App -- Which accounts the cash detail PAGE serves

The kind gates for :func:`app.routes.accounts.detail.cash_detail`, its
fragments, and the anchored-cash surfaces it shares with a credit card's own
page, in one leaf module the page and every fragment can import.

**It moved here because a fragment shipped without it** (plan step X-f2-b's
adversarial review).  The page and two of its three fragments went through
``_load_cash_account_or_404``; the Balance history fragment, added in a module
the page itself imports, could not reach it without an import cycle and so
guarded on ownership alone.  ``GET /accounts/<loan id>/balance-history`` then
rendered a Balance history card for an amortizing account -- against ruling D4
/ step A1 (a loan's balance is not a cash anchor, finding B-15) -- captioned
with copy about modelled growth that is false for a loan.

A gate that one member of a family can be written without is a gate the next
member will be written without too, so it stops being a private helper of the
module that happened to need it first.  This module imports no blueprint and
no sibling route module, so every fragment can depend on it and none of them
can create a cycle.
"""

from flask import abort

from app.models.account import Account
from app.services.account_resolver import holds_anchored_cash, serves_cash_detail
from app.utils.auth_helpers import get_or_404


def cash_detail_wrong_type(account: Account) -> bool:
    """Return True when *account* is a kind the cash detail page does NOT render.

    The cash detail page renders Checking, the ``has_interest`` types (HYSA /
    Money Market / CD / HSA), and plain cash types (Savings, plain custom).  It
    does NOT render loans (``has_amortization``), physical assets
    (``has_appreciation``), retirement / investment accounts (category
    RETIREMENT or INVESTMENT), or a credit card, which has a page of its own
    (``card.dashboard``, step#1035) -- each keeps its own screen.  Resolves by
    boolean type flag and integer category id only, never a ref-table ``name``
    string (the IDs-for-logic invariant).  An account with no ``account_type``
    (degenerate / partially loaded) is rendered as a plain cash account,
    matching ``classify_account``'s None-is-PLAIN convention.

    **The rule itself lives in
    :func:`~app.services.account_resolver.serves_cash_detail`**, which this
    inverts, because a rule stated in two places is a rule that drifts once.
    This name stays because the page and its fragments read as refusals
    (``if cash_detail_wrong_type(account): abort(404)``).
    """
    return not serves_cash_detail(account)


# ── Cash Detail (checking + interest + plain cash) ────────────────


def load_cash_account_or_404(account_id: int) -> Account:
    """Load an anchored-cash account for the current user, or 404.

    The shared gate for every surface that reads or writes an account's
    balance as an anchored cash fold
    (:func:`~app.services.account_resolver.holds_anchored_cash`): the reconcile
    panel, the Outstanding difference and Balance history cards, the
    statements pages and the bank comparison.  ``get_or_404`` resolves
    cross-owner / non-existent accounts to ``None`` (the project's "404 for
    not-found and not-yours" rule), and the kinds with no such balance (loans,
    physical assets, retirement / investment) 404 too.  A credit card passes:
    its page (``card.dashboard``) hosts these surfaces, though the cash detail
    page itself does not render one (:func:`load_cash_detail_account_or_404`).
    """
    account = get_or_404(Account, account_id)
    if account is None or not holds_anchored_cash(account):
        abort(404)
    return account


def load_cash_detail_account_or_404(account_id: int) -> Account:
    """Load an account the cash detail page renders, for the current user, or 404.

    :func:`load_cash_account_or_404`'s gate plus the page's own: the cash
    detail band and balance hero fragments refuse a credit card, whose page
    draws its own (``card.band`` and ``card.balance_hero``), as they refuse
    every kind :func:`cash_detail_wrong_type` names.
    """
    account = load_cash_account_or_404(account_id)
    if cash_detail_wrong_type(account):
        abort(404)
    return account
