"""
Shekel Budget App -- the read pass's LOAN memos, inherited by the context.

:class:`LoanMemosMixin` holds the methods that load a loan's contract and its
record and replay its walk once per read pass, and
:class:`~app.services.balance_at._context.BalanceContext` inherits them, so every
caller still asks ``ctx.loan_walk(...)``.  They moved here verbatim when the
merge of ``dev`` at task plan#5011 took ``_context.py`` past the 1,000-line
ceiling, which coding-standards ruling **balance:R-IR** answers with a split,
never an exemption, in the shape ruling **R-BAL146** chose for
:mod:`._recurrence_memos`.

**A mixin, not a second object**, because the methods memoize into the PASS's
own fields and bind the account to its owner: a separate holder would need the
pass handed to it on every call.  **This module is W9909-scoped on its own
entry** (``tools/pylint/shekel_checkers/_fence_rulings.py``), for the reason
:mod:`._recurrence_memos` is: a sibling of ``_context`` matches neither its
name nor its prefix, so a public method born here would otherwise reach every
route holder of the context unclassified.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
"""

from app.models.account import Account
from app.services.loan_ledger import (
    LoanContract,
    LoanLedgerWalk,
    LoanRecordAsOf,
    load_loan_record_as_of,
    replay_loan_stream,
)

from ._memoize import _memoize_once, require_own_account


class LoanMemosMixin:
    """A loan's contract, its record and its walk, each memoized per pass.

    Methods only: the state they fill is the host dataclass's --
    ``_loan_calendars``, ``_records`` and ``_walks`` -- and they read its
    ``as_of`` and :attr:`~app.services.balance_at._context.BalanceContext
    .scenario_id`.  Each field's contract is in ``BalanceContext``'s
    Attributes.
    """

    def loan_contract(self, account: Account) -> LoanContract:
        """Return *account*'s contract, each of its rows loaded at most once per pass.

        The one way in to a loan's stored terms for a reader holding a pass
        (plan step recurrence:R16-f, finding **REC-559**): the loan's
        resolution (:func:`~app.services.balance_at._resolution
        .resolve_loan_bundle`), the loan page's rate history and escrow card,
        and the savings page's loan tiles.  It is the very instance the pass's
        walk charges from and its pricer prices from, so a figure read off it
        cannot disagree with theirs.  It needs no baseline scenario: a
        contract is not scoped to one (plan step C8e's rule).

        Args:
            account: The loan account.  One that is not a configured loan has
                a contract too, whose ``params`` and ``calendar`` are ``None``.

        Returns:
            The pass's :class:`~app.services.loan_ledger.LoanContract`.

        Raises:
            ForeignAccountError: When *account* belongs to another owner.
        """
        require_own_account(self, account)
        return self._loan_calendars.contract_of(account.id)

    def loan_record(self, account: Account) -> LoanRecordAsOf:
        """Return *account*'s record parted by this pass's ``as_of``, loading it once.

        The one place a pass decides which of a loan's settled payments have
        HAPPENED for it (finding **REC-529**): the facts visible by
        :attr:`as_of`, which :meth:`loan_walk` replays, and the payments
        settled after it, which the loan's forward plan folds as PLANNED
        (:func:`~app.services.balance_at._plan.loan_plan`).  Both readers take
        their half from this memo, so neither states the test and a payment
        cannot be in both halves or in neither
        (:func:`~app.services.loan_ledger.load_loan_record_as_of`).

        Args:
            account: The loan account, bound as :meth:`loan_walk` states.

        Returns:
            The memoized :class:`~app.services.loan_ledger.LoanRecordAsOf`;
            both halves empty for an account that is not a configured loan.

        Raises:
            ForeignAccountError: When *account* belongs to another owner.
            BaselineMissingError: When this pass has no baseline scenario.
        """
        return _memoize_once(
            self, self._records, account,
            lambda: load_loan_record_as_of(
                account.id, self.scenario_id, self._loan_calendars,
                visible_by=self.as_of,
            ),
        )

    def loan_walk(self, account: Account) -> LoanLedgerWalk:
        """Return *account*'s walk of the facts VISIBLE to this pass, walking once.

        The memo that collapses a read pass's N folds of one loan to one WALK.
        The seam's confirmed view, its retired predicate, its paid-in-year
        figures and -- through the timeline that appends the forward plan to
        this walk's stream (:func:`~app.services.balance_at._loan_stream
        .loan_timeline`) -- its balance, payoff and projected interest all read
        it in a single ``/savings`` render, and the loan page's payment table
        and drift scorecard read it beside them (:mod:`app.services
        .loan_walk_reads`, since plan task plan#3081).  The LOAD
        (:meth:`loan_record`) is the expensive
        part -- the loan's params, anchors, rate periods, escrow lines and
        settled shadows -- so re-loading per producer is exactly the redundant
        derivation the seam's resolution memo already removes.  The first call
        loads and replays; every later call in the same pass reads that same
        :class:`~app.services.loan_ledger.LoanLedgerWalk`.

        **It replays the facts VISIBLE by this pass's ``as_of``** (plan step
        recurrence:R16-c-1, ruling **R-R91**; the half :meth:`loan_record`
        has seen):
        a payment from its settled day, an assertion from its own date, the
        opening always.  That is the spec's ``as_of`` -- the mark where
        recorded fact becomes projection -- stated ONCE, at the load, so a
        pass pinned to an earlier day answers what the loan looked like on
        that day (plan step ``recurrence:R7d-h``: the pass decides which
        crossing answers), and every reader that needs the bounded set reads
        THIS walk's stream (the plan's latest assertion and settled payments
        included, ``_plan.loan_plan``) rather than deriving the bound again.  The
        ledger's own walk
        (:func:`~app.services.loan_ledger.walk_loan_ledger`) takes no bound and
        is not this memo.  For a pass whose ``as_of`` is on or after every
        recorded fact -- every production pass -- the two are the same walk.
        So this memo is a pure function of the loan and the pass's pinned
        ``scenario`` and ``as_of``, exactly like the resolver memo above.

        **Un-FENCED at plan step D3, the same ground as the resolution memo.**
        The walk is FACTS, not a balance-at-T (plan step D-fold), and the leaf's
        own :func:`~app.services.loan_ledger.walk_loan_ledger` is public and
        deliberately unfenced -- so this memo hands a consumer nothing it could
        not already obtain, and the fold that turns a walk into a balance is a
        seam-private module W9910 protects.  A consumer that wants a loan's
        balance takes :func:`app.services.balance_at.balance_at`.

        **It goes through :func:`~._memoize._memoize_once` since plan step X-i4**, where it
        open-coded the same three store-once lines before.  That was a fourth
        copy of the primitive whose own docstring says a copy is where two memos
        drift on the property they exist to guarantee -- and it was the one
        account-keyed cache on this object that the binding could not reach.

        Args:
            account: The loan account to walk.  Must belong to ``user_id``, and
                since plan step X-i4 that is REFUSED rather than trusted (see
                :func:`~._memoize._memoize_once`).  A non-loan / unconfigured
                account walks to an empty
                :class:`~app.services.loan_ledger.LoanLedgerWalk` (the leaf's own
                no-params contract), which the seam never reaches for -- it
                resolves the schedule first.

        Returns:
            The memoized :class:`~app.services.loan_ledger.LoanLedgerWalk` for
            this loan under the pass's scenario.

        Raises:
            ForeignAccountError: When *account* belongs to another owner.
            BaselineMissingError: When this pass has no baseline scenario --
                ``scenario_id`` scopes the walk.
        """
        return _memoize_once(
            self, self._walks, account,
            lambda: replay_loan_stream(self.loan_record(account).seen),
        )
