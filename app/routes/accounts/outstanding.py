"""
Shekel Budget App -- The Outstanding difference card's routes

What an account's records cannot explain of the last balance typed for it, beside
whether an imported bank statement has checked the days it accumulated over.  Its
context builder, its DOM-id helper, and the HTMX fragment the card re-fetches itself
through.

**It moves no money and offers no act.**  On checking the records are the balance and
this is all a typed balance does (ruling#5020): it stands until a file imported since
covers its day.

**ONE service call, and no composition here.**
:func:`app.services.outstanding_difference.outstanding_difference` resolves the figure,
whether an imported statement accounts for the days it accumulated over, and whether the
bank has answered it since, because the span the verdict must be about is the
DIFFERENCE's own.  A route that called the producers separately would hold a figure and a
span as independent arguments and could pair them wrongly (finding **N-354**).

**Apart from** :mod:`app.routes.accounts.history`, which owns the record of every balance
typed, as :mod:`app.routes.accounts.difference` and
:mod:`app.routes.accounts.reconcile` stand apart from ``anchor``: the record, the task
and the write door are different subjects.

Services boundary: this module owns the HTTP-shaped concerns (the ownership
check, the verdict NAME, the fragment render) and reads every figure from that
one service, stating each in the page's words through
:mod:`app.services.liability_sign` (ruling#5542).  No money arithmetic happens
here or in the template.
"""

from dataclasses import dataclass
from decimal import Decimal

from flask import render_template
from flask_login import current_user

from app.models.account import Account
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.routes.accounts.difference import (
    DIFF_VERDICT_NAMES,
    difference_verdict,
)
from app.services import (
    balance_at,
    liability_sign,
    outstanding_difference as service,
)
from app.services.account_projection import typed_balance_sets_it
from app.utils.auth_helpers import require_owner
from app.utils.money import ZERO


@dataclass(frozen=True)
class _StatedLeftOut:
    """What the books leave out, each amount as its own line of the card prints it.

    Attributes:
        on_top: The purchases the books leave out, as an amount the card owes:
            positive for purchases (``0.00`` off a card, where none is shown).
        paid_in: The payments into a card the books leave out, made after the balance;
            an amount paid, positive in both signs.
        paid_out: The payments out of the account the books leave out, which its bank
            had not taken by the balance; an amount paid, the same way.
        not_posted: What was spent that the bank had not posted by that day, taken off
            the books; an amount spent, positive.
        already_in: What arrived and was already in the balance the account was opened
            with (step#7251); an amount moved, positive in both signs.
        already_out: What left and was already out of it, the same way.
    """

    on_top: Decimal
    paid_in: Decimal
    paid_out: Decimal
    not_posted: Decimal
    already_in: Decimal
    already_out: Decimal


@dataclass(frozen=True)
class _StatedFigures:
    """The Outstanding difference card's figures in the page's words (ruling#5542).

    Crossed once, from the held figures the verdict is decided on.  On a card's
    page every balance is what it owes and the difference keeps its sign in
    owed terms, so "you say you owe more" sits over a positive figure; on every
    other page each figure is what it always was, a custom debt's held as its
    band states it (:func:`~app.services.liability_sign.page_speaks_owed`).

    Attributes:
        asserted: The balance the owner last recorded.
        books: What the books produce for that day.
        opening: What the books opened with.
        left_out: What the books leave out.
        amount: The outstanding difference, recorded minus books in the page's
            sign: on a card, positive when the owner says more is owed than
            the records account for.
    """

    asserted: liability_sign.WordedBalance
    books: liability_sign.WordedBalance
    opening: liability_sign.WordedBalance
    left_out: _StatedLeftOut
    amount: Decimal


def _stated(
    account: Account, difference: balance_at.CashOutstandingDifference,
) -> _StatedFigures:
    """Return *difference*'s figures as *account*'s own page states them.

    Each balance through :func:`app.services.liability_sign.worded_balance` and
    each difference through :func:`~app.services.liability_sign.page_figure`,
    the one flip.  ``paid_since`` crosses nothing: it is an amount paid, and which way
    it went says which sentence the card prints.  Nor does ``not_posted``, which only an
    account that holds money has, nor what was already in the opening or out of it, which
    is money moved.

    Args:
        account: The account the difference is about.
        difference: The held figures from the balance seam.

    Returns:
        The :class:`_StatedFigures`.
    """
    account_type, left_out = account.account_type, difference.left_out
    return _StatedFigures(
        asserted=liability_sign.worded_balance(account_type, difference.asserted),
        books=liability_sign.worded_balance(account_type, difference.books),
        opening=liability_sign.worded_balance(
            account_type, difference.opening_equity,
        ),
        left_out=_StatedLeftOut(
            on_top=liability_sign.page_figure(account_type, left_out.on_top),
            paid_in=max(left_out.paid_since, ZERO),
            paid_out=max(-left_out.paid_since, ZERO),
            not_posted=-left_out.not_posted,
            already_in=left_out.already_in,
            already_out=left_out.already_out,
        ),
        amount=liability_sign.page_figure(account_type, difference.amount),
    )


def _panel_id(account_id: int) -> str:
    """Return the Outstanding difference card's DOM id for one account.

    PRIVATE, unlike :func:`app.routes.accounts.reconcile.panel_id`, and for the
    reason ``history._panel_id`` is: this module builds its OWN context and
    publishes the id inside it, so nothing outside these four lines needs the
    name.  Making it public would put a SECOND ``panel_id`` on the import path
    of ``detail``, which already imports ``reconcile``'s -- the exact shadowing
    hazard that module went out of its way to avoid, and one that would silently
    root this card's refresh at the reconcile panel's id.

    Args:
        account_id: The account whose card id to compose.

    Returns:
        The DOM id string.
    """
    return f"outstanding-difference-{account_id}"


def outstanding_context(
    account: Account, ctx: balance_at.BalanceContext,
) -> dict:
    """Assemble the Outstanding difference card's context for one account.

    The ONE builder both mounts read -- the cash detail page's initial render
    and the fragment below -- so a card refreshed after a true-up cannot come
    to say something different from the one the page drew.

    **The only thing decided here is the VERDICT NAME**, and it is the true-up
    form's own (``accounts.difference.difference_verdict``) rather than a
    second mapping: both surfaces ask what ``declared - records`` MEANS, in the
    same direction, so stating the sign convention twice is how the two would
    come to read one sign two ways.

    Args:
        account: The owned, attached :class:`Account`.  Caller owns the
            ownership check.
        ctx: The read pass's
            :class:`~app.services.balance_at.BalanceContext`.  Taken rather
            than built, so the page that renders this card beside its band and
            its history resolves ONE read pass for all three.

    Returns:
        The card's context: ``difference`` (the
        :class:`~app.services.balance_at.CashOutstandingDifference`, or
        ``None`` -- see below), ``verdict`` (which of the three
        ``DIFF_*`` names the difference's sign means), ``reconciliation``
        (the
        :class:`~app.services.outstanding_difference.SpanAgreement`, or
        ``None`` when no statement has been imported for the account at all),
        ``verdicts`` (the three names, so the template compares against THEM
        rather than against re-typed literals), ``owes`` (whether the account
        is a debt, whose sentences say what is OWED;
        :func:`app.services.liability_sign.asks_owed`), ``only_checks`` (whether the
        balance typed is only checked against the records, whose card asks "Does your
        bank agree?", ruling#7032), ``panel_id`` and ``account_id``.

        **The FIGURES are ``figures``, in the page's words** (ruling#5542,
        amending R-CC57 for a card's page): a card's balances are what it owes,
        positive, and its difference keeps its sign in owed terms.  Every other
        page keeps the held figures (R-CC57), a custom debt's too, whose
        sentences still say what is owed (``owes``).  The verdict is decided on
        the held ``difference``, which the card still reads for its days and its
        flags.

        **``difference`` is ``None`` for an account this question does not
        apply to**, and the template renders nothing at all then: an account
        whose balance carries a modelled tier -- an HYSA accruing interest, a
        brokerage compounding -- is not being reconciled against a bank
        statement, and the same subtraction there is its GAIN (ruling
        **R-FO**, finding **N-213**).  The cash detail page serves those kinds
        too, so the card has to be able to not exist.  **And for a balance the bank has
        answered** (:attr:`~app.services.outstanding_difference
        .OutstandingDifference.bank_has_answered`, ruling#5020; a card's, ruling#7986): the
        file imported since says what that day held, and the day-by-day comparison reads it.
    """
    resolved = service.outstanding_difference(account, ctx)
    if resolved is None or resolved.bank_has_answered:
        return {
            "difference": None,
            "panel_id": _panel_id(account.id),
            "account_id": account.id,
        }
    return {
        "difference": resolved.difference,
        "figures": _stated(account, resolved.difference),
        "verdict": difference_verdict(resolved.difference.amount),
        # ``None`` when no statement has been imported for the account -- an
        # absence rather than an empty comparison, and the card says so in its
        # own words rather than rendering a zero-of-zero tally.
        "reconciliation": resolved.reconciliation,
        "verdicts": DIFF_VERDICT_NAMES,
        "only_checks": not typed_balance_sets_it(account),
        "owes": liability_sign.asks_owed(account.account_type),
        "panel_id": _panel_id(account.id),
        "account_id": account.id,
    }


@accounts_bp.route(
    "/accounts/<int:account_id>/outstanding-difference", methods=["GET"],
)
@require_owner
def outstanding_difference(account_id):
    """HTMX partial: re-render what the account's books cannot explain.

    The ``balanceChanged`` refresh target on the cash detail page's card, and a
    GET because it writes nothing.

    **Both sides of the figure move on that event, which is why it listens.**
    A true-up APPENDS an assertion, so the declaration the difference is
    measured against becomes a different one on a different day; and the
    reconcile panel's own POST records settle days, which changes what the
    books produce.  A card left un-refreshed would state a difference against a
    balance the page above it has already replaced.
    """
    account = load_cash_account_or_404(account_id)
    return render_template(
        "accounts/_outstanding_difference.html",
        books_difference=outstanding_context(
            account, balance_at.BalanceContext.build(current_user.id),
        ),
    )
