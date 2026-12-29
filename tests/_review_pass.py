"""The review pass a statement's page and its doors act in, and what it reads: the owner's
answers about merchants, the amount basis, the register's accepted acts, and a line as the
page showed it.
"""

from app.services import statement_match
from app.services.balance_at import BalanceContext
from app.services.bank_line_days import day_made
from app.services.cash_ledger import derived_amount_basis
from app.services.statement_match import MerchantAnswers, ReviewedLine, ReviewScope


def as_shown(line):
    """Return *line* as a page drawn now would send it back: its id and its day.

    Args:
        line: The bank line row.

    Returns:
        The :class:`~app.services.statement_match.ReviewedLine`.
    """
    return ReviewedLine(line_id=line.id, happened_on=day_made(line))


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


def accepted_acts(seed_user, account=None):
    """Return the accepted acts the REGISTER lists, whole and unbounded.

    Plan step ``bank_import:X-gf-2``.  These were ``review_set(scope).accepted``
    until the register took them off the review screen (ruling
    **bank_import:R-GX**), and going through the settled tabs' own reader
    rather than around it is the point: it is what the surface renders, bound
    and ordered as the surface orders it.  *It went through
    ``register_set(...).accepted`` until plan step ``bank_import:X-gi-3``
    deleted that assembly with the register's model; ``accepted_register`` is
    the half it was assembled from, and the value returned is unchanged.*

    **Unbounded on purpose.**  A case here stages two or three acts, so the
    bound could never fire -- and passing ``None`` says the assertion is about
    the acts and not about the cut, which is
    ``TestTheRegisterBoundsWhatItRenders``'s own subject.

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.AcceptedGroup` values, every
        act that no longer holds first and then newest first.  **That ORDER is
        not what ``review_set(scope).accepted`` gave**, which was plain
        newest-first: a case staging several acts and indexing ``[0]`` is
        asking for a different one than it used to.  No case does today, and
        the register's order is the one the screen renders.
    """
    return statement_match.accepted_register(
        seed_user["user"].id, (account or seed_user["account"]).id, None,
    ).shown


def an_answers(seed_user, account=None):
    """Return what the owner has said about this account's merchants.

    The :class:`~app.services.statement_match.MerchantAnswers` the pass derives
    once and every act reads -- the stated rules AND ruling **R-GJ**'s bars,
    from one read.  :func:`a_bars` is still here for the cases that assert on
    the bars alone; this is what the write doors take (plan step
    ``bank_import:X-gj-2b-2``).

    Args:
        seed_user: The seeded user bundle.
        account: The account being reviewed; the seeded checking one by
            default.

    Returns:
        The :class:`~app.services.statement_match.MerchantAnswers`.
    """
    return MerchantAnswers.build(a_scope(seed_user, account).accounts)


def a_basis(seed_user):
    """Return the pass's amount basis, for a test calling a producer directly.

    :meth:`~app.services.statement_match.ReviewScope.build` derives one per
    pass and threads it (plan step X-au-j); a case that calls
    :func:`~app.services.statement_match.candidates_for` on its own is standing
    in for that caller and must supply the same thing.  Built from the seeded
    scenario rather than resolved, because these fixtures own it.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The :class:`~app.services.cash_ledger.AmountBasis` for that owner.
    """
    return derived_amount_basis(seed_user["user"].id, seed_user["scenario"].id)
