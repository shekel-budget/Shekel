"""How the Reconcile page is drawn: whole, or the lines one press answered.

step#7759.  A page, a press and a refused press are one thing with different words on it, so
they are drawn here and by one set of templates.  **With script a press is answered with
exactly the lines it pressed** (a recorded Decision): each takes its own place in the page, and
nothing he is holding on another line is drawn over.  **Without it the answer is the page**,
which is what a browser shows after a form is sent.

Route-layer module (leading underscore = route-internal), beside :mod:`._reconcile_press`,
whose :class:`~._reconcile_press.Answer` says what each line is told.
"""

from flask import render_template, request

from app.models.account import Account
from app.routes.accounts._reconcile_press import Answer, as_asked
from app.routes.accounts._reconcile_query import ReconcileView
from app.services import bank_agreement
from app.services.balance_at import BalanceContext
from app.services.category_service import list_active_categories
from app.services.statement_match import ReviewScope, lines_now, reconcile_page
from app.utils.error_fragments import designed_error

#: The page, and the lines alone.
_PAGE = "accounts/statement_reconcile.html"
_LINES = "accounts/_statement_reconcile_lines.html"


def page(
    account: Account, view: ReconcileView, ctx: BalanceContext,
    answer: "Answer | None" = None,
) -> str:
    """Return the whole page.

    Args:
        account: The owned, attached account.
        view: What to show.
        ctx: The read pass.
        answer: What a press's lines are told, or ``None`` for a page that answers none.

    Returns:
        The document.
    """
    scope = ReviewScope.build(ctx, account.id)
    return render_template(
        _PAGE,
        page=reconcile_page(
            scope, bank_agreement.bank_agreement(account, ctx),
            listed=view.listed, echo=as_asked(view) if answer is None else answer.echo,
        ),
        **_line_words(account, view, ctx, answer),
    )


def answered(
    account: Account, view: ReconcileView, ctx: BalanceContext, answer: Answer,
):
    """Return the response to one press.

    Args:
        account: The owned, attached account.
        view: What the page was showing.
        ctx: A read pass made after the press was saved or refused.
        answer: What its lines are told.

    Returns:
        The lines it pressed, or the page where the browser runs no script; as an error htmx
        will draw where nothing was done (:mod:`app.utils.error_fragments`).
    """
    if request.headers.get("HX-Request"):
        body = render_template(
            _LINES, now=lines_now(ctx, account.id, answer.line_ids, answer.echo),
            **_line_words(account, view, ctx, answer),
        )
    else:
        body = page(account, view, ctx, answer)
    return designed_error(body, 400) if answer.was_refused else body


def _line_words(
    account: Account, view: ReconcileView, ctx: BalanceContext, answer: "Answer | None",
) -> dict:
    """Return what every line's own markup reads, however it is drawn.

    Args:
        account: The account.
        view: What the page shows, which each form carries on in its address.
        ctx: The read pass, which names the owner.
        answer: What a press's lines are told, or ``None``.

    Returns:
        The template context the line macros read.
    """
    return {
        "account": account,
        "view": view,
        "categories": list_active_categories(ctx.user_id),
        "offers": {} if answer is None else answer.offers,
        "said": {} if answer is None else answer.said,
    }
