"""The cash walk: ONE ordered traversal of an account's cash FACTS.

The single chronological event stream a cash account's balance derives from, and
the exact counterpart of :mod:`app.services.loan_ledger._walk`.  It yields two
lists -- one :class:`~app.services.money_moved.Share` per movement the bank took
and one :class:`~app.services.typed_balances.CashAnchorFact` per balance assertion, each in its own
walk order -- and NOTHING else.

**The walk yields FACTS, and since plan step X-f3c-1 that is literally rather
than nearly true.**  Its output is a :class:`CashLedgerWalk`: the account's
data, re-keyed onto the civil day each event counts from and valued in
ledger-native sign.  Turning those facts into "what is the balance on date D" is
the FOLD -- collect each event's dated delta (:func:`dated_deltas`), prefix-sum,
sample -- and the prefix-sum lives in the balance seam, not here.  A consumer
holding a walk therefore cannot reach a balance from a public leaf name, which
is why the walk needs no call fence (plan step D-fold's ruling, restated for
cash).

**Whether a typed balance SETS the account's balance is a fact of the walk**
(:attr:`CashLedgerWalk.typed_balance_sets_it`, step#1226), read off the account
once, where the walk is assembled.  On most kinds it does: an IRA has no record of a
price moving, so what is typed is the only fact there is (ruling#100).  On
checking it does not: the records are the balance and what is typed is a check
against them (ruling#5020).  The two things a typed balance can move both ask the
walk, so no reader decides it again: the corrections it books, replayed in
:mod:`app.services.balance_at._assertions` beside the running total they step, and
the day money it held counts from (:meth:`CashLedgerWalk.counted_from`).

**Takes no as-of, and reads no clock.**  Its output is a function of the
account's data ALONE, which is what makes it re-derivable; deciding which facts
have HAPPENED as of a date belongs to a reader.  PLANNED (still-Projected) rows
are not in it at all: their effective date depends on the reader's as-of (ruling
R-G), so they are the seam fold's tier, exactly as the loan plan's PLANNED tier
lives in ``balance_at._plan`` and not in ``loan_ledger``.

**Two consumers, one walk** (ruling R-H).  The seam's read pass folds it into a
balance at a date, and the worked-out ledger books the same facts' assertion
corrections as its lines:
:func:`app.services.ledger_lines._account_walk.account_corrections` frames the
read fold's own replay over this walk
(:func:`app.services.balance_at.assertion_corrections`, published at the seam's
door because W9910 forbids ``ledger_lines`` importing ``balance_at._assertions``
and its ``balance_before`` is a balance-at-T this package may not hold).  Until
task#2525 they were two independent statements of what happened to
an account -- the stored ledger's writer replayed its own STORED postings --
and their disagreement IS the defect Phase X exists to close (findings cash
D1-D4).  One walk closes it by
construction rather than by a test holding two implementations in step.

**Three differences from the account POSTING walk were named here, and
task#2525 closed two.**  (1) That walk read back its own postings where
this one reads SOURCE rows; the ledger reads this walk now, the direction the
whole arc turns on -- the posted ledger is a projection of the facts, not a
second opinion about them (plan Section 1, root cause 2).
(2) It does not refuse an amortizing account.  That refusal is a LEDGER concern
(which correction family a loan's anchors book into), not a property of a fact
stream, and the cash-flow seam view deliberately consults no kind -- its balance
must reconcile with the transaction rows rendered beside it, whatever the
account.  What keeps a LOAN out of that view is a gate at the SOURCE, on every
resolver that feeds it: ``resolve_grid_account`` since ruling D4 / plan step A1,
and the analytics resolver (``resolve_analytics_cash_flow_set``;
``resolve_analytics_account`` until plan step CC-4-3) since plan step X-a1,
which closed the calendar door finding N-38 measured open (the Van Loan
rendered at ``$531.94`` against ``$15,663.59`` owed).  So this walk stays total
and kind-blind, the worked-out read keeps a loan out of the account framing by
its own dispatch (``ledger_lines._worked_out._is_loan``; the writer's account
door refused one until task#3155), and no screen reaches a cash-basis
loan balance through either.  (3) It sees no RESIDUE.  The posting walk read a second source bucket
beside the movement-linked one -- entries whose movement link
(``transaction_entry_id``) was SET-NULLed by a hard
delete -- precisely so its running total "stays equal to the live linked total
even if the reverse-before-delete discipline is ever violated".  A source-row
walk cannot see a posting whose source row is gone, by construction, so moving
the writer onto this walk at task#2525 decided it: a residue that did
not net to zero became a LOUD difference between the stored ledger and the
records, which the parity proof of step#2513 named until
task#3080 deleted it, rather than one the corrections silently absorbed.  The
worked-out ledger reads the records alone, so it holds no residue to carry.
Measured on production 2026-11-01: four
``purchase`` residue entries (two reversal pairs), netting ``$0.00`` per ledger
account and per (paycheck, day).

Reads an account's rows, or an owner's; no writes, no commit.

Plan step **X-a** (shipped at ``929b3a72``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property

from app.models.account import Account
from app.services.account_projection import typed_balance_sets_it
from app.services.money_moved import (
    Share,
    Side,
    by_account,
    moved_for_owner,
    moved_on,
)
from app.services.typed_balances import (
    CashAnchorFact,
    CashOpeningFact,
    StatementCoverage,
    account_opening_fact,
    anchor_facts_by_account,
    cash_anchor_facts,
    required_openings,
    statement_coverage,
)

from ._amounts import ReconciledThrough


@dataclass(frozen=True)
class CashLedgerWalk:
    """An account's full fact stream for one scenario: money moved and assertions.

    The complete output of :func:`walk_cash_ledger`: all the money the bank took
    AND every balance assertion the account carries, loaded in one pass so a
    consumer holding a walk holds one account's movements beside that same
    account's statements.

    Carries no as-of, because the walk takes none: it is the account's FACTS,
    whole, and a reader bounds them to a date.  It carries no running balance
    either: folding one is the seam's (:mod:`app.services.balance_at`).

    Attributes:
        moved: The money the bank took through the account
            (:func:`app.services.money_moved.moved_on`), a payment AND a posted
            purchase alike (ruling **R-FM**), whatever became of its plan
            (step#6230), ascending by the bank's day.  **None holds a stated day at or
            before :attr:`opening`'s** -- an opening equity is that day's
            CLOSING balance (ruling **R-HG**, plan step X-f3c-2b), and a
            deferrable constraint trigger makes one unstorable.  A transfer's side
            with no day of its own may be in that balance, and then
            :attr:`opening_level` leaves it out (step#7251).
        anchor_facts: One :class:`~app.services.typed_balances.CashAnchorFact` per assertion the
            account carries, ascending by ``(observed_on, created_at, id)`` --
            BUSINESS date first, so the FIRST is the account's OPENING and the
            LAST is the balance in force.  Both properties below rest on that
            order and neither re-derives it (finding N-133 / R1).
        opening: The account's governing
            :class:`~app.services.typed_balances.CashOpeningFact` -- what its books opened with
            (plan step **X-f3c-2a**, ruling **R-GX**), which the fold's running total
            starts from (:attr:`opening_level`).  A FACT like the other two, loaded
            in the same pass, which is what stops a consumer resolving it
            separately from the movements it is the level for.  It is not
            optional: :func:`~app.services.typed_balances.account_opening_fact` raises for an
            account carrying no record, because a balance folded from a
            fabricated level is worse than no balance at all.
        typed_balance_sets_it: Whether an assertion RESETS the account's balance to
            the figure typed, or is a check that moves nothing
            (:func:`~app.services.account_projection.typed_balance_sets_it`,
            step#1226).
        unread: The ids of the assertions whose figures are not read, none on an account's
            own walk.  A balance nobody has saved is one
            (:meth:`~app.services.typed_balances.CashAnchorFact.unsaved`), and so is
            each a reader leaves out to say what the records come to without it
            (step#7183).  It holds what it holds, but sets the running total to nothing
            and is no word of what had gone from the account by its day.
    """

    moved: list[Share]
    anchor_facts: list[CashAnchorFact]
    opening: CashOpeningFact
    typed_balance_sets_it: bool
    unread: frozenset[int] = frozenset()

    @property
    def reconciled_through(self) -> ReconciledThrough:
        """Return the coverage boundary the account's LAST assertion establishes.

        **The MODELLED side's boundary, and since plan step X-f3a-1 only
        that.**  The modelled accrual window opens on it (ruling R-L) and the
        modelled contribution feed asks it ``covers`` (ruling R-Z), because a
        payroll contribution and a modelled accrual are not lines anyone can
        tick: there the assertion legitimately outranks the model and the
        question really is "is this payday after the latest assertion".  Ruling
        R-FL says so explicitly and calls it not an exception.

        Every CASH consumer moved onto
        :class:`~app.services.cash_ledger.StatementCoverage` -- the recorded
        clearing fact -- because for a line the bank either did or did not show,
        comparing two of the app's own dates was a guess the bank's own record
        falsified.

        **It reads the LAST element and that is only correct because of where
        the ordering lives.**  ``cash_anchor_facts`` loads its rows
        ``(observed_on, created_at, id)`` ascending -- BUSINESS date first --
        so the last fact is the one ``resolve_anchor`` calls current.
        Re-deriving "the latest" with a ``max()`` here would be a second
        statement of that order, and the two agreed for free only while
        ``observed_on`` was derived from ``created_at``; plan step 2 made the
        column user-supplied and broke that, which is exactly how a
        ``$1,307.66`` true-up once posted to the ledger tagged as the account's
        OPENING.

        Returns:
            The account's :class:`~app.services.cash_ledger.ReconciledThrough`.
            Its ``observed_day`` is ``None`` for an account with no assertion
            history -- production-unreachable (migration ``cfb15e782f86`` plus
            ``account_service.create_account`` guarantee an opening row) -- so
            such an account reconciles nothing rather than raising, because a
            walk of no facts is honestly empty.  A consumer that cannot proceed
            without an assertion refuses on its own ground.
        """
        if not self.anchor_facts:
            return ReconciledThrough(None)
        return ReconciledThrough(self.anchor_facts[-1].observed_on.civil)

    @cached_property
    def coverage(self) -> StatementCoverage:
        """Return the clearing rule for the account this walk loaded.

        Built once a walk, since it is asked of each line.

        The CASH question -- *which statement showed this line* (ruling
        **R-FL**) -- read off the walk a caller is already holding, so the entry
        reservation pays no second query for it.  Its database twin for a caller
        that holds only an account id is
        :func:`app.services.cash_ledger.coverage_for`, and the two are provably
        equal: both build from the same ``(observed_on, created_at, id)``
        ordering, one from the rows in memory and one from the rows re-read.

        Returns:
            The account's
            :class:`~app.services.cash_ledger.StatementCoverage`.  It clears
            NOTHING for an account with no assertion history -- the same honest
            emptiness :attr:`reconciled_through` answers with a ``None`` day.
        """
        return statement_coverage(self.anchor_facts)

    def counted_from(self, side: Side) -> date:
        """Return the day the account's balance counts *side*'s money from.

        The bank's day, and on an account whose typed balance sets it, the day of an
        earlier typed balance that already held the money
        (:meth:`~app.services.typed_balances.StatementCoverage.counted_from`, step#6768).  On one a
        typed balance only checks, the bank's day whatever was typed since (step#1226):
        $200.00 sent to a card, already out of the $2,000.00 typed for checking on Jan
        17 and taken by its bank on Jan 18, leaves checking on Jan 18, as the bank's own
        balance has it.

        **What the account opened with sets every account's balance**, so money in it
        counts from the opening's day on them all (step#7251): $200.00 already in the
        $1,000.00 savings opened with on Oct 20, taken from checking on Oct 21, is in the
        $1,000.00 savings reads on both days.

        Args:
            side: A side of the account the bank was seen to take.

        Returns:
            The civil day.
        """
        if self.typed_balance_sets_it or self._opened_holding(side):
            return self.coverage.counted_from(side)
        return side.bank_day.civil

    @cached_property
    def in_the_opening(self) -> tuple[Share, ...]:
        """Return the recorded money the balance the account was opened with already had.

        A transfer's side alone, on what its owner said (step#7251).
        """
        return tuple(share for share in self.moved if self._opened_holding(share.side))

    @cached_property
    def opening_level(self) -> Decimal:
        """Return what the account held before any money its records hold (step#7251).

        What its owner typed to open it, less the recorded money that was already in that
        balance (:attr:`in_the_opening`), so each amount is counted once: opened with
        $1,000.00 on Oct 20 with a
        $200.00 transfer already in it, the account starts at $800.00 and the transfer
        makes it $1,000.00 that day (:meth:`counted_from`).  Every running total starts
        here.  What the account OPENED with is :attr:`opening`'s own figure, which every
        page names.

        Returns:
            The level, signed into the account and exact.
        """
        return self.opening.opening_equity - sum(
            (share.amount for share in self.in_the_opening), Decimal("0.00"),
        )

    def _opened_holding(self, side: Side) -> bool:
        """Return whether the balance the account was opened with has *side*'s money.

        ``False`` on an account whose opening names no balance: the app worked it out, or
        it is older than step#7251, and no transfer can be said to be in it.
        """
        opened_with = self.opening.balance_id
        return (
            opened_with is not None
            and self.coverage.anchor_holding(side) == opened_with
        )


def walk_cash_ledger(account: Account, scenario_id: int) -> CashLedgerWalk:
    """Return an account's money moved and its balance assertions, in order.

    ONE load of the two fact sets a cash balance is folded from, bound together
    so that a consumer holding a walk holds one account's movements beside that
    same account's statements.

    **It stopped computing a running balance at plan step X-f3c-1.**  It seeded
    at zero and, per assertion, advanced by everything that assertion cleared,
    recorded the correction, then reset the running total to the asserted value,
    on every account alike.  The replay lives in
    :func:`app.services.balance_at._assertions.assertion_corrections` now, next
    to the running total it steps, and this function returns the facts that replay
    reads, whether the account has one among them
    (:attr:`CashLedgerWalk.typed_balance_sets_it`).

    **Every assertion is loaded, not just the latest**, and that half of the
    cutover this walk still carries.  The shipping projection read only the
    newest anchor (:func:`app.services.cash_ledger.resolve_anchor`) and carried
    it BACKWARD over the past, so a pre-anchor date read today's balance
    (finding B-18 / cash D3: measured on production 2026-07-25, the scalar
    answers ``$2,932.41`` for 2026-06-03 while the period map omits those 8
    periods entirely).  A fold over every assertion has no such state to invent.

    Reads only (no writes, no commit).

    Args:
        account: The account whose facts to load, its ``account_type`` loaded or
            loadable.
        scenario_id: The budget scenario whose money moved to load.
            Assertions are per-ACCOUNT (``AccountAnchorHistory`` carries no
            scenario), so the same assertions accompany every scenario's own
            rows -- the same split
            :func:`app.services.ledger_lines._account_walk.account_corrections`
            documents.

    Returns:
        A :class:`CashLedgerWalk` (money moved + assertion facts, both
        chronological).  Either list may be empty: an account nothing has moved
        through, or one nobody has typed a balance for, whose balance is its opening
        and its records all the same.
    """
    # The OPENING is loaded first and unconditionally (plan step X-f3c-2a).
    # It is the level the fold starts from, so an account missing it has no
    # balance to report -- and unlike the assertion list, an empty answer is
    # not honest here: it would silently re-level every figure on the account
    # to zero.  :func:`~app.services.typed_balances.account_opening_fact` raises instead.
    return _walk_of(
        account,
        account_opening_fact(account.id),
        cash_anchor_facts(account.id),
        moved_on(account.id, scenario_id),
    )


def _walk_of(
    account: Account,
    opening: CashOpeningFact,
    anchors: list[CashAnchorFact],
    moved: list[Share],
) -> CashLedgerWalk:
    """Return one account's walk from its three loaded fact kinds.

    The ONE assembly of a :class:`CashLedgerWalk`, for the account door
    (:func:`walk_cash_ledger`) and the owner's (:func:`owner_cash_records`),
    so the two hand a fold the same walk for the same account
    (**ruling#2623**), and the one place that asks what a balance typed for the
    account does to it (step#1226).

    Args:
        account: The account, with ``account_type`` loaded or loadable.
        opening: Its governing opening.
        anchors: Its assertions, in business-date order.
        moved: The money the bank took through it, in the bank's order.

    Returns:
        The account's :class:`CashLedgerWalk`.
    """
    return CashLedgerWalk(
        moved=moved, anchor_facts=anchors, opening=opening,
        typed_balance_sets_it=typed_balance_sets_it(account),
    )


@dataclass(frozen=True)
class OwnerCashRecords:
    """One owner's cash records in one scenario, each kind loaded once.

    What :func:`owner_cash_records` returns: the money that moved over every
    account of the owner, and every walked account's :class:`CashLedgerWalk`
    built from that same money, so a reader that books a movement's lines and
    walks its account reads the movement once (**ruling#2623**).

    Attributes:
        moved: All the money the bank took through the owner's accounts in the
            scenario, ascending by side
            (:func:`app.services.money_moved.moved_for_owner`).
        walks: ``{account id: its CashLedgerWalk}``, one per account asked
            for, each equal to :func:`walk_cash_ledger`'s for that account
            (each account is the owner's, which :func:`owner_cash_records`
            refuses otherwise).
    """

    moved: list[Share]
    walks: dict[int, CashLedgerWalk]


def owner_cash_records(
    owner_id: int, scenario_id: int, accounts: list[Account],
) -> OwnerCashRecords:
    """Return one owner's money moved and the walks of *accounts*.

    The worked-out read's cash load (**ruling#2623**): each fact kind a
    walk folds is loaded ONCE for the owner -- the money moved in two
    statements (:func:`app.services.money_moved.moved_for_owner`),
    the openings in one and the assertions in one -- and each account's
    walk is assembled from its own slice by :func:`_walk_of`, the assembly
    :func:`walk_cash_ledger` uses for one account.  Four statements whatever
    the number of accounts or movements, where one walk per account cost
    four per account and read every movement a second time.

    **Each slice is the account's own read.**  The loaders are one body
    over a set of account ids (:func:`~app.services.typed_balances.governing_openings`,
    :func:`~app.services.typed_balances.anchor_facts_by_account`), and the owner's money is
    exactly the union of each account's
    (:func:`app.services.money_moved.by_account`).

    **Each account must be the owner's, and one that is not is refused**
    before anything loads: its opening and assertions would load by its id
    while its movements, scoped by the owner, would not, and the walk handed
    back would be a different account's records, silently.

    Args:
        owner_id: The owner whose money moved to load.
        scenario_id: The budget scenario its plans are in.
        accounts: The owner's accounts to walk, each a loaded
            :class:`~app.models.account.Account` row the caller already
            holds; every account not walked keeps its money in ``moved``
            alone.

    Returns:
        The :class:`OwnerCashRecords`.

    Raises:
        ValueError: An account in *accounts* is not *owner_id*'s.
        RuntimeError: An account in *accounts* carries no ``AccountOpening``
            row (:func:`~app.services.typed_balances.account_opening_fact`'s refusal).
    """
    for account in accounts:
        if account.user_id != owner_id:
            raise ValueError(
                f"owner_cash_records: account id={account.id} belongs to "
                f"user id={account.user_id}, not owner id={owner_id}; its "
                f"movements are not in the owner's load, so its walk would "
                f"be another account's records"
            )
    account_ids = [account.id for account in accounts]
    moved = moved_for_owner(owner_id, scenario_id)
    openings = required_openings(account_ids)
    anchors = anchor_facts_by_account(account_ids)
    slices = by_account(moved)
    return OwnerCashRecords(
        moved=moved,
        walks={
            account.id: _walk_of(
                account,
                openings[account.id],
                anchors.get(account.id, []),
                slices.get(account.id, []),
            )
            for account in accounts
        },
    )


def dated_deltas(walk: CashLedgerWalk) -> list[tuple[date, Decimal]]:
    """Return the walk's ``(day, delta)`` steps, ascending by date.

    The bridge from the walk (the account's facts) to the civil day each fact
    COUNTS FROM -- the cash twin of
    :func:`app.services.loan_ledger.dated_deltas`.  It RE-KEYS rather than
    re-values: each :class:`~app.services.money_moved.Share` already carries its
    own signed amount, and the walk says the day it counts from
    (:meth:`CashLedgerWalk.counted_from`), its side's bank day but for money an
    earlier typed balance holds where one sets the account's balance (step#6768).

    **It carries the money that moved alone since plan step X-f3c-1.**  It also
    emitted one step per assertion, the jump that assertion's RESET booked over the
    records.  Those are
    :func:`app.services.balance_at._assertions.assertion_corrections`' now, which the
    fold merges onto these; on an account a typed balance only checks there are none,
    and this list is the whole recorded tier.

    **These are the amounts the ledger books on the account's own LINKED
    line, in the same sign -- NOT their negatives.**  The loan twin says
    "negated" and is right to, because a loan walk tracks OWED against a
    credit-normal liability ledger; cash does not.
    :attr:`app.services.money_moved.Share.amount` is debit-positive, so
    these steps ARE the linked ledger's movements in one convention, for assets
    and liabilities alike: ``ledger_lines.purchase_target`` books that same
    amount onto the linked ledger.
    The NEGATIVES are the counter legs (the category ledger, the anchor-equity
    account).  Getting this backwards is not a cosmetic error: a consumer that
    books these (the posting writer did from plan step X-d until
    task#3133) still balances every entry under a sign flip -- so the trial
    balance closes and only the balance sheet is upside down.

    That equality is why the re-key lives on the LEAF: it had two consumers,
    the fold and the posting writer (until task#3133), and one
    derivation.  A third statement of
    "which day does this event count from, and for how much" is precisely how
    the fold and the posted ledger drift apart
    (plan step E1a's finding, on the loan side).

    **This list carries no source dated at or before the account's opening, and
    since plan step X-f3c-2b that is a property of the DATA rather than a claim
    about it** (ruling **R-HG**).  An opening equity is the CLOSING balance for
    ``opened_on``, so such a source is already inside the level this fold seeds
    at and emitting it here would count the money twice -- finding **N-378**,
    twelve production rows over five accounts.  The state is now unstorable:
    :func:`app.services.cash_ledger.reject_movement_before_books_open` refuses
    it at the one settle-day writer, and a deferrable constraint trigger over
    both movement tables AND ``budget.account_openings`` refuses it from any
    client, in both directions.  **So there is no filter here, and its absence
    is the point**: a fold that screened its own inputs would be a second
    statement of a rule the database already holds, and the two would drift.
    The fold seeds at the stored opening (plan step **X-f3c-2a**), so a date
    before it reads that level flat rather than a partial sum from zero;
    finding **N-37** asked what a reader should answer there and was RULED
    (**R-I**, 2026-07-25) and archived.

    **The clearing question and this re-key are on ONE granularity, and that is
    ruling R-DH.**  They were not: the replay partitioned on the INSTANT while
    this list keyed the resulting deltas by civil DAY, so a day's total depended
    on sub-day click ordering even though the fold above reads only day
    boundaries.  This function's own prior text stated the split as a design --
    "which settles an assertion already covers turns on order within a day" --
    and that sentence is what cost production ``$4,001.42`` on 2026-07-31 (see
    :class:`app.services.cash_ledger.ReconciledThrough`).  Both halves key on
    the day now, so the collapse below is not merely safe, it is the same rule
    the clearing question applies.

    **Dated FACTS, not a balance-at-T** (the W9909 ruling): each pair says what
    ONE share contributed and when it counts, both readable off the walk.
    Turning them into a balance is the prefix-sum, which is seam-private.

    Args:
        walk: The account's :class:`CashLedgerWalk` (:func:`walk_cash_ledger`).

    Returns:
        ``[(day, delta), ...]`` ascending by day.  Empty for a walk no money
        moved in.
    """
    steps = [(walk.counted_from(share.side), share.amount) for share in walk.moved]
    steps.sort(key=lambda step: step[0])
    return steps
