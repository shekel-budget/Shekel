"""Whether an account is a CONFIGURED loan: the one Python statement of it.

Card plan#2436, task plan#3964, ruling **plan#3954**.  A configured loan is an
account whose KIND amortizes and that CARRIES loan terms; its balance comes
from an amortization schedule and its books start on its origination.  Two
readers ask that question in two tiers that cannot import each other's
answer:

* the balance seam (:func:`app.services.balance_at._resolution.configured_loan`),
  which every balance surface dispatches on;
* the books boundary (:func:`app.services.cash_ledger.books_start`), where the
  day money may first move into an account is decided.

The seam's answer is private to :mod:`app.services.balance_at`, and the
boundary sits below it, so until this module the boundary could not ask it
and read the opening record instead: the second home ruling plan#3954
deleted.  The question lives HERE, in the loan leaf both tiers already
import, and the seam's function is built on it (``CLAUDE.md`` rule 14, the
placement clause).  The database tier states it once more, in SQL
(``app.opening_infrastructure._base._CONFIGURED_LOAN_ORIGINATION_SQL``), which is
that tier's one statement and reads the same two halves.

**The boundary also needs to know WHICH half answered no** (task
plan#4207): an account whose kind amortizes but whose terms were never
entered starts its books on an opening record that no restatement may move,
so its refusal names the loan's setup instead.  :func:`loan_dispatch` answers both halves from one
read of the kind, and :func:`when_configured_loan` is its terms.

Reads only, no commits, no Flask symbol.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from app.models.account import Account
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)

#: What the caller's terms lookup answers for a configured loan: its
#: :class:`~app.models.loan_params.LoanParams`, or a value built from them.
_Terms = TypeVar("_Terms")


@dataclass(frozen=True)
class LoanDispatch(Generic[_Terms]):
    """Both halves of "is this account a configured loan?", as one answer.

    Built only by :func:`loan_dispatch`, which asks for the terms only when
    the kind amortizes, so :attr:`terms` is ``None`` whenever
    :attr:`amortizes` is false.

    Attributes:
        amortizes: Whether the account's KIND amortizes
            (:func:`~app.services.account_projection.classify_account`).
        terms: The caller's terms lookup's answer for an amortizing account,
            ``None`` when it carries no terms or its kind does not amortize.
            Not ``None`` exactly when the account is a configured loan.
    """

    amortizes: bool
    terms: _Terms | None


def loan_dispatch(
    account: Account, terms_lookup: Callable[[], _Terms | None],
) -> LoanDispatch[_Terms]:
    """Return whether *account*'s kind amortizes, and its terms if it does.

    The one read of the kind and the one ask of the terms, for a caller that
    needs to tell an amortizing account whose terms were never entered from
    an account that is no loan at all (the books boundary,
    :func:`app.services.cash_ledger.books_start`).  A caller that needs
    only the configured loan asks :func:`when_configured_loan`.

    Args:
        account: The account, with its ``account_type`` loaded or loadable.
        terms_lookup: As :func:`when_configured_loan` takes it: called at
            most once, and only when the account's kind amortizes.

    Returns:
        The :class:`LoanDispatch`.
    """
    if classify_account(account) is not AccountProjectionKind.AMORTIZING:
        return LoanDispatch(amortizes=False, terms=None)
    return LoanDispatch(amortizes=True, terms=terms_lookup())


def when_configured_loan(
    account: Account, terms_lookup: Callable[[], _Terms | None],
) -> _Terms | None:
    """Return *terms_lookup*'s answer iff *account* is a configured loan.

    The terms half of :func:`loan_dispatch`, for the balance seam, which
    needs nothing else.

    **Both halves are load-bearing, and neither implies the other.**  The
    KIND half is :func:`~app.services.account_projection.classify_account`:
    loan terms on an account whose type does not amortize are a data defect
    (an account type's ``has_amortization`` turned off under accounts that
    carry terms), and the balance does not amortize such an account.  The
    TERMS half is the lookup: an amortizing account whose terms were never
    entered is cash to the balance, which is an ordinary state (create a
    Mortgage, do not finish the loan setup form).

    **The terms are the CALLER's lookup, asked only for an amortizing
    account**, because the two callers hold them in different places.  The
    balance seam reads them off its read pass's memoized resolution, so a
    pass issues no query here that it did not issue before.  The books
    boundary loads them directly
    (:func:`app.services.loan_loaders.load_loan_params`).  A cash account
    is answered by its kind alone, with no lookup.

    Args:
        account: The account, with its ``account_type`` loaded or loadable.
        terms_lookup: A zero-argument callable answering the account's loan
            terms, or a value built from them, and ``None`` exactly when the
            account carries no :class:`~app.models.loan_params.LoanParams`
            row.  Called at most once, and only when the account's kind
            amortizes.

    Returns:
        The lookup's answer when *account* is a configured loan; ``None``
        when its kind does not amortize or it carries no terms.
    """
    return loan_dispatch(account, terms_lookup).terms
