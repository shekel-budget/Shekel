"""The review pass a statement's page and its doors act in, and what it reads: the owner's
answers about merchants, the lines that have an answer, how far apart the bank and Shekel are,
and a line as the page showed it.
"""

from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    Listed,
    MerchantAnswers,
    ReviewedLine,
    ReviewScope,
    reconcile_page,
)


def as_shown(line):
    """Return *line* as a page drawn now would send it back: its id and its day.

    Args:
        line: The bank line row.

    Returns:
        The :class:`~app.services.statement_match.ReviewedLine`.
    """
    return ReviewedLine(line_id=line.id, happened_on=line.days.made_on)


def a_scope(seed_user, account=None):
    """Return the derived pass these doors act inside.

    **Built at the point of USE, never once per test**, and that is the
    property under test as much as a convenience:
    :class:`~app.services.statement_match.ReviewScope` holds the account's rows
    and their prices as they stood when it was derived, so a case that stages a
    row and then re-uses an older scope is asserting against a state the app
    would never have.  Every call here therefore re-derives.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.ReviewScope`.
    """
    return ReviewScope.build(
        BalanceContext.build(seed_user["user"].id),
        (account or seed_user["account"]).id,
    )


def answered(seed_user, account=None):
    """Return the bank lines with an answer, as the Reconcile page lists every one under Done.

    Args:
        seed_user: The seeded user bundle.
        account: The account; the seeded checking one by default.

    Returns:
        Each line with what it is in his records, the newest answer first.
    """
    return reconcile_page(
        a_scope(seed_user, account), None, listed=Listed.EVERYTHING,
    ).done.lines


def the_page_over(seed_user, agreement, account=None):
    """Return the Reconcile page with *agreement* as how the bank and his records compare.

    Args:
        seed_user: The seeded user bundle.
        agreement: The account's :class:`~app.services.bank_agreement.BankAgreement`.
        account: The account it is of; the seeded checking one by default.
    """
    return reconcile_page(a_scope(seed_user, account), agreement)


def an_answers(seed_user, account=None):
    """Return what the owner has said about this account's merchants.

    The :class:`~app.services.statement_match.MerchantAnswers` the pass derives
    once and every act reads -- the stated rules AND ruling **R-GJ**'s bars,
    from one read.  This is what the write doors take (plan step
    ``bank_import:X-gj-2b-2``); a case that asserts on the bars alone asks
    ``a_bars``, which only the statement-match tests' ``_builders.py`` offers.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.MerchantAnswers`.
    """
    return MerchantAnswers.build(a_scope(seed_user, account).accounts)
