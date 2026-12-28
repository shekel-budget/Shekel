"""An account's edit page, drawn for a visit and for an opening's save that asks something.

A module of its own because :mod:`.crud`, whose page it is, imports the opening's card from
:mod:`.opening`, which draws the page again where a save needs an answer (step#7251).
"""

from flask import render_template
from flask_login import current_user

from app.models.account import Account
from app.utils.account_validation import _visible_account_types


def edit_page(account: Account, books_opening: dict | None) -> str:
    """Return *account*'s edit page.

    Args:
        account: The owned account.
        books_opening: What its "When the books opened" card is drawn from
            (:func:`app.routes.accounts.opening.books_opening_context`), or ``None`` for none.
    """
    return render_template(
        "accounts/form.html",
        account=account,
        account_types=_visible_account_types(current_user.id),
        books_opening=books_opening,
    )
