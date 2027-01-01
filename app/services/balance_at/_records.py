"""Balance-at-T seam -- what a balance typed for a day is checked against.

The figure behind the balance form's preview, asked BEFORE the save: what the
account's records come to on the day the form names, and what the balance typed
there would leave out.

**It replays the books as if the balance were already typed** (task#5064).
What a typed balance holds is decided by its being typed: a card's balance leaves
out a purchase nobody has seen post (ruling#5060).  So the account's
balance the moment before the save is not what the save is measured against.
*It answered that balance until then*, and on a card the form said one figure and
the history card, once saved, another: $250.00 of posted records and a $55.00
purchase not ticked read $305.00 before the save and $250.00 after it.  A payment
into the card not marked paid is in neither figure (ruling#6503).

**A module of its own**, where the reader stood in :mod:`._cash_flow` until that
task: the replay needs a walk holding an assertion nobody has saved, which
no other reading there does, and that module stood at 955 lines of the 1,000-line
ceiling.  The dependency runs one way.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)
from app.services.cash_ledger import CashAnchorFact, CashLedgerWalk
from app.utils.money import ZERO, round_money

from . import _cash_fold
from ._assertions import assertion_corrections, on_top_by
from ._cash_fold_what_if import fold_as_the_records_say
from ._cash_flow import _require_civil_date
from ._inputs import _require_scenario
from ._outstanding import could_hold

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class RecordsBalance:
    """What a balance typed for a day is checked against, and what it leaves out.

    Attributes:
        balance: What the account's records come to at the end of the day, the
            day's own balance not applied: what the save measures its correction
            against, cent-quantized and LEDGER-NATIVE.
        on_top: The purchases on a card nobody had seen post by the day, a row
            Credit put there among them, which
            :attr:`balance` does not hold and the card owes on top of whatever is
            typed (ruling#5060 and ruling#5061; :func:`~._assertions.on_top_by`).  Negative
            for purchases, positive where refunds outweigh them, ``0.00`` off a
            card.
        not_posted: On checking, what had been spent by the day that the bank had not
            posted, taken off :attr:`balance` because the available balance typed leaves
            it out (:attr:`~._outstanding.CouldHold.not_posted`): negative, and ``0.00``
            on a card.
    """

    balance: Decimal
    on_top: Decimal
    not_posted: Decimal


def _typed_for(account: Account, walk: CashLedgerWalk, day: date) -> CashLedgerWalk:
    """Return *walk* as it stands once a balance is typed for *day*.

    The walk with an unsaved assertion in its place among the others, after any
    already typed for the day, whose figure nothing reads (the replay measures what
    precedes it).  What a card counts beside its walk stays the fold's own
    (:attr:`~._cash_fold.AssembledCashFold.card_lines`): no plan item counts from
    another day because a balance is typed, and typing one earns and redeems no cash
    back, so the figure measured against holds each redemption made by *day*
    (task#6167).  So is the interest worked out for its closes, as the records say it
    until the figure is typed: that figure can itself say whether a statement was paid
    (:mod:`._card_rows_known`), and nobody knows it here.

    Args:
        account: The account.
        walk: Its walk.
        day: The day the balance is for.

    Returns:
        The walk holding it.
    """
    unsaved = CashAnchorFact.unsaved(account.id, day)
    return replace(
        walk,
        anchor_facts=sorted(
            [*walk.anchor_facts, unsaved], key=lambda anchor: anchor.observed_on,
        ),
        unread=walk.unread | {unsaved.anchor_id},
    )


def records_balance_at(
    account: Account, ctx: "BalanceContext", as_of: date,
) -> "RecordsBalance | None":
    """Return what an account's RECORDS produce at *as_of*, before a balance typed for it.

    The figure ruling **R-EU** asks the true-up form for (plan step X-f2-a):
    *"Shekel has $X"*, where X is what the recorded transactions add up to --
    NOT what the app currently reports, which after a balance is recorded for a
    day IS that recorded balance.

    **On checking, where a typed balance is a check, it is what the balance could hold**
    (:func:`~._outstanding.could_hold`, step#1226), the figure the account page
    compares it with once it is saved.  What follows is of a credit card, whose typed
    balance sets what it owes.

    **The distinction exists there because the fold applies an assertion as a RESET**
    (``balance_at._assertions``: ``running = anchor.anchor_balance``, merged
    into the step list by ``_cash_steps.running_steps``).
    So :func:`~._cash_flow.cash_balance_at` on a day that already carries an
    assertion answers with that assertion, and a difference measured against it
    is zero by construction -- or worse, on a CORRECTION it is the gap between
    the user's two successive guesses, which can carry the opposite sign to the
    real one.  Measured on production Checking, 2026-04-15, where three balances
    were recorded in one day with no transaction between them: against the
    previous entry the third reads ``-$45.86``; against the records it reads
    ``-$92.29``.

    **It is the replay's OWN field, not arithmetic over the fold.**
    :attr:`~._assertions.CashAnchorCorrection.balance_before` is
    documented as the running balance *just before this assertion resets it*,
    which is exactly this question, already public and already the figure the
    LOAN side's drift card renders (``loan_walk_reads``: ``computed``) and the
    history card prints once the balance is saved
    (:func:`~._cash_flow.cash_anchor_history`).

    **One rule for every day** (task#5064): the ``balance_before`` of the
    FIRST assertion dated *as_of*, whether it is stored or is the one the form is
    about to save (:func:`_typed_for`).  First, not last: a later assertion on the
    same day carries the earlier one's reset inside it, so only the first sees the
    records alone, and on a card the day's own balances are left out of what the
    records are read with (:func:`~._cash_fold_what_if.fold_as_the_records_say`), so
    interest a balance brings about is not in what it is compared with (step#7183).
    **And what each later one of the day takes in besides**
    (task#5093), which the first cannot hold: a payment into a card that came after
    it, or a line ticked on the later one.  $800.00 typed Jan 17, the $800.00
    payment marked paid that day, and $0.00 typed: the records come to $0.00.  A
    day with none answered the account's balance until then, which off a card is the
    same figure and on a card is not (the module docstring).

    **``None`` is a SCOPE statement, not a failure.**  An account whose balance
    carries a MODELLED tier -- an HYSA accruing interest, a brokerage
    compounding, a Property appreciating -- is not answering "does my bank agree
    with my book".  Its recorded cash is a fraction of what its screens show, so
    a reconciliation against it would caption a model-vs-market difference as
    untracked spend.  Production bears the split out: 57 of the 78 non-loan
    assertions are on Checking, the one account carrying no modelled tier.
    Widening this to the modelled kinds is a different question with different
    copy and wants its own ruling (finding **N-213**).

    Args:
        account: The account to value.  Caller owns the ownership check.
        ctx: The read pass's :class:`~app.services.balance_at.BalanceContext`.
        as_of: The civil day to answer for: one a balance can be typed for, so
            never past the pass's own day
            (:func:`app.services.anchor_service.resolve_observation_day`).  What
            is still planned is no record and is not in it.

    Returns:
        The :class:`RecordsBalance` (on a card its unmarked rows counted from
        their dates too, ruling#2926), or ``None`` when the account models a
        return and the question does not apply.

    Raises:
        BaselineMissingError: When ``ctx`` carries no scenario.
        TypeError: When *as_of* is not a civil :class:`datetime.date`.
    """
    _require_scenario(ctx)
    _require_civil_date("records_balance_at", as_of=as_of)
    if classify_account(account) is not AccountProjectionKind.PLAIN:
        # The app's OWN name for "no modelled tier rides on this balance"
        # (``account_projection``, whose ladder every seam producer already
        # dispatches on).  Asked through the classifier rather than by
        # re-testing ``has_interest`` / ``has_appreciation`` / an
        # ``InvestmentParams`` row, which would be a fourth statement of a
        # precedence this codebase has already been bitten by stating twice
        # (S6-03).
        return None
    folded = _cash_fold.assembled_fold(account, ctx)
    if folded.card_lines is not None:
        folded = fold_as_the_records_say(account, ctx, {
            anchor.anchor_id for anchor in folded.walk.anchor_facts
            if anchor.observed_on.civil == as_of
        })
    walk = _typed_for(account, folded.walk, as_of)
    if not walk.typed_balance_sets_it:
        compared_with = could_hold(account, folded, walk, as_of)
        return RecordsBalance(
            balance=round_money(compared_with.balance), on_top=ZERO,
            not_posted=round_money(compared_with.not_posted),
        )
    of_the_day = [
        correction for correction in assertion_corrections(walk, folded.card_lines)
        if correction.observed_on.civil == as_of
    ]
    taken_in_since = sum(
        (
            later.balance_before - earlier.anchor.anchor_balance
            for earlier, later in pairwise(of_the_day)
        ),
        ZERO,
    )
    return RecordsBalance(
        balance=round_money(of_the_day[0].balance_before + taken_in_since),
        # The unsaved balance is the day's last, so it holds every payment into the
        # card made by then: nothing but purchases is left on top.
        on_top=round_money(on_top_by(walk, folded.card_lines, as_of).purchases),
        not_posted=ZERO,
    )
