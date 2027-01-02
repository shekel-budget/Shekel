"""
Shekel Budget App -- the screens the anchor editor opens from

The anchor editor (``grid/_anchor_edit.html``, its doors in
:mod:`app.routes.accounts.anchor`) opens from six screens -- the grid cell,
the dashboard balance card, the cockpit per-card cell, the investment /
retirement detail page's balance hero, the cash detail page's balance hero
and a credit card page's balance hero -- each threaded through as a
normalized ``revert`` token so Cancel / Escape AND a save re-render the
correct opener, through the one table :data:`SURFACES` (rulings R-CC74 /
R-CC77).

It moved out of :mod:`app.routes.accounts.anchor` when step#1035 gave a card
a page of its own and the table a sixth screen, which would have taken that
module past the 1,000-line ceiling: the table is one question (which screen
opened the editor, and what does it draw), so it is one module.
"""

from collections.abc import Callable
from dataclasses import dataclass

from flask import render_template, url_for
from flask_login import current_user

from app.models.account import Account
from app.routes.accounts.detail import render_cash_balance_hero
# The card page's MODULE, not its draw: the card package imports this package's
# reconcile, history and outstanding builders, so whichever package loads first
# reaches this line with the card page's module still loading.  A module
# import resolves from ``sys.modules`` then, and the draw is read when a save
# or a Cancel calls it, long after both have loaded.
from app.routes.card import dashboard as card_page
from app.routes.dashboard import render_balance_section
from app.routes.investment import render_balance_hero
from app.routes.savings import render_cockpit_balance
from app.services import cash_ledger
from app.services.balance_at import BalanceContext, as_its_day_stands
from app.services.bank_check import bank_check


def cash_cell(account: Account, governing: cash_ledger.AnchorPoint) -> str:
    """Draw the GRID's anchor balance cell for a cash account -- the grid's draw.

    The ONE function behind :func:`~app.routes.accounts.anchor.anchor_display`
    (the grid's Cancel / Escape, for every kind but a loan) and a save opened
    from the grid, reached through :data:`SURFACES` (ruling R-CC77).  The cell keeps the sign
    of the surface it sits on -- a card's grid shows the held balance its rows
    are summed in (ruling R-CC57) -- so it is NOT crossed; only the editor it
    opens speaks owed.

    **Where a typed balance only checks the account, the cell says what its bank should
    show now and how the last check came out** (ruling#7035), off a read pass of its own
    as the other screens' draws are, which a save runs after its write.  It redraws
    itself through :func:`~app.routes.accounts.anchor.anchor_display` whenever a balance
    changes.

    **Everywhere else the governing assertion is its input** (ruling **R-CC79**) -- a
    save's from its write door's report, Cancel's read by
    :func:`~app.routes.accounts.anchor.anchor_display`, which also holds the
    only loan check on the grid's Cancel path.  It reads nothing beside it but, for a
    card, what its day is set to where that is the bank's own balance (step#7917).

    Args:
        account: The owned, attached, non-amortizing :class:`Account`.
        governing: The assertion that governs the account today.

    Returns:
        The rendered display cell.
    """
    ctx = BalanceContext.build(current_user.id)
    check = bank_check(account, ctx, current_user.settings)
    if check is not None:
        return render_template(
            "grid/_checked_balance.html", account=account, check=check,
        )
    return render_template(
        "grid/_anchor_edit.html",
        account=account,
        anchor_balance=as_its_day_stands(account, ctx, governing).balance,
        editing=False,
    )


def _dashboard_hero(
    _account: Account, _governing: cash_ledger.AnchorPoint,
) -> str:
    """Give the dashboard's draw the table's shape; neither input is read.

    :func:`app.routes.dashboard.render_balance_section` takes no account
    because the hero shows the account the DASHBOARD resolves -- the one whose
    editor it opened, and the one its Cancel redraws, so a save and a Cancel
    still answer alike if that resolution moved while the editor was open.
    The saved account it is handed goes unread for that reason.

    Returns:
        The rendered ``#balance-display`` fragment.
    """
    return render_balance_section()


# The other three screens' draws take the account (the cockpit's and the
# investment page's by its id, as their Cancel GETs do) and fold what they
# show from a read pass of their own, so the governing assertion goes unread.
def _cockpit_card(account: Account, _governing: cash_ledger.AnchorPoint) -> str | None:
    """Give :func:`app.routes.savings.render_cockpit_balance` the table's shape."""
    return render_cockpit_balance(account.id)


def _investment_hero(account: Account, _governing: cash_ledger.AnchorPoint) -> str | None:
    """Give :func:`app.routes.investment.render_balance_hero` the table's shape."""
    return render_balance_hero(account.id)


def _cash_hero(account: Account, _governing: cash_ledger.AnchorPoint) -> str | None:
    """Give :func:`app.routes.accounts.detail.render_cash_balance_hero` the table's shape."""
    return render_cash_balance_hero(account)


def _card_hero(account: Account, _governing: cash_ledger.AnchorPoint) -> str | None:
    """Give :func:`app.routes.card.dashboard.render_card_balance_hero` the table's shape."""
    return card_page.render_card_balance_hero(account)


@dataclass(frozen=True)
class Surface:
    """One screen the anchor editor opens from: where Cancel goes, and its draw.

    **ONE table, so "what this screen shows" has one home** (rulings R-CC74 /
    R-CC77, finding CC-365).  Cancel / Escape GETs :attr:`endpoint`, whose
    view calls the screen's draw; a save opened from the same screen calls
    that same draw through :attr:`draw`.  Until then every save answered with
    the grid's cell -- a card owing $1,200.00 saved from /savings showed
    ``-$1,200.00`` for a round trip, because the cockpit tile shows what a
    debt OWES (plan step credit_card:CC-5-5c) and the grid cell the held
    balance -- and the screen list lived twice, as an allowlist and an
    if-chain.

    Attributes:
        endpoint: The GET that re-renders this screen's cell on Cancel.
        takes_account_id: Whether *endpoint* names the account; the dashboard
            hero names none, because it shows the account the dashboard
            resolves.
        draw: The screen's draw: the saved account and the assertion that
            governs it after the write (the write door's report, ruling
            **R-CC79**) in, the rendered cell out -- or ``None`` when the
            screen no longer shows that account (archived, or no longer its
            kind), which a save, whose write has committed, answers with an
            empty cell.  The other five adapt a route module's draw; each
            builds its own read pass as its GET does, as the grid's does for an
            account a typed balance only checks, so the save runs it after the
            write and builds none for it.
    """

    endpoint: str
    takes_account_id: bool
    draw: Callable[[Account, cash_ledger.AnchorPoint], str | None]


#: The six screens, keyed by the normalized ``revert`` token; ``None`` is the
#: grid, which sends none.  ``dashboard`` is the dashboard hero (restoring the
#: account name, caption and runway the grid cell lacks -- the audit's
#: cancel-path stranding fix); ``accounts`` the Net Worth Cockpit's per-card
#: cell, account-scoped because the cockpit is multi-card; ``investment`` the
#: investment / retirement detail hero, the model-from-anchor balance its
#: headline shows (Loop B P1 C4); ``cash`` the cash detail hero, the
#: current-period balance its headline shows (the S8 / D14 port); ``card`` a
#: card page's hero, what the card owes (step#1035).
SURFACES: dict[str | None, Surface] = {
    None: Surface("accounts.anchor_display", True, cash_cell),
    "dashboard": Surface("dashboard.balance_section", False, _dashboard_hero),
    "accounts": Surface("savings.cockpit_balance", True, _cockpit_card),
    "investment": Surface("investment.balance_hero", True, _investment_hero),
    "cash": Surface("accounts.cash_balance_hero", True, _cash_hero),
    "card": Surface("card.balance_hero", True, _card_hero),
}


def normalize_revert_context(raw_revert: str | None) -> str | None:
    """Allowlist-validate the raw ``revert`` token to a canonical value.

    The anchor editor is opened from more than one surface, and the opener
    names its surface via the ``revert`` query token.  The recognized values
    are :data:`SURFACES`' keys; every other value (unset, unknown, an
    attacker's probe) collapses to ``None``, the grid.  Validating here means
    the token is checked against the table in exactly one place -- the Cancel
    / Escape target (:func:`revert_url`), the save's answer
    (:func:`~app.routes.accounts.anchor._true_up_success_response`) and the
    edit form's ``hx-patch`` round-trip token all consume this normalized value -- so the token is
    never interpolated unvalidated into a URL or template.  A fourth consumer,
    the 409 conflict cell's retry opener, left with ruling R-EN (plan step
    X-f1c3c).

    Args:
        raw_revert: The ``revert`` query token as received, or ``None``.

    Returns:
        The canonical surface name when the token names a recognized
        surface; otherwise ``None`` (the grid default).
    """
    return raw_revert if raw_revert in SURFACES else None


def revert_url(account_id: int, revert_context: str | None) -> str:
    """Resolve the URL the anchor editor reverts to on Cancel / Escape.

    The anchor editor (``grid/_anchor_edit.html``) is opened from more
    than one surface, and Cancel / Escape must restore whichever surface
    opened it -- not always the grid display cell.  The normalized surface
    token (from :func:`normalize_revert_context`) picks the screen's row of
    :data:`SURFACES`, whose endpoint re-renders the opener through the same
    draw a save answers with.  ``None`` is the grid's ``anchor_display``, so
    the grid path is byte-for-byte unchanged (it passes no ``revert``).

    Args:
        account_id: The account whose editor is being reverted.
        revert_context: The normalized surface token, or ``None``.

    Returns:
        The revert URL string.
    """
    surface = SURFACES[revert_context]
    if surface.takes_account_id:
        return url_for(surface.endpoint, account_id=account_id)
    return url_for(surface.endpoint)
