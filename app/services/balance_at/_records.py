"""Balance-at-T seam -- what a balance typed for a day is checked against.

The figure behind the balance form's preview, asked BEFORE the save: what the
account's records come to on the day the form names, and what the balance typed
there would leave out.

**It replays the books as if the balance were already typed** (task#5064).
What a typed balance holds is decided by its being typed: a card's balance leaves
out a purchase nobody has seen post (ruling#5060), and takes in a payment to
the card dated by its day, marked or not (ruling#2963).  So the account's
balance the moment before the save is not what the save is measured against.
*It answered that balance until then*, and on a card the form said one figure and
the history card, once saved, another: $250.00 of posted records and a $55.00
purchase not ticked read $305.00 before the save and $250.00 after it; $800.00
owed and $200.00 sent, not marked, read $800.00 before and $600.00 after.

**A module of its own**, where the reader stood in :mod:`._cash_flow` until that
task: the replay needs the card's plan keyed as if the balance were typed, which
no other reading there does, and that module stood at 955 lines of the 1,000-line
ceiling.  The dependency runs one way.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timezone
from decimal import Decimal
from itertools import pairwise
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)
from app.services.cash_ledger import CashAnchorFact, CashLedgerWalk
from app.utils.kinds_of_day import ObservedOn
from app.utils.money import ZERO, round_money

from . import _cash_fold
from ._assertions import CardLine, assertion_corrections, on_top_by
from ._cash_flow import _require_civil_date
from ._cash_plan import _cash_plan
from ._cash_steps import card_lines
from ._inputs import _require_scenario

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

#: The id of an assertion nobody has saved.  Every stored one is a serial from 1.
_NOT_SAVED = 0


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
    """

    balance: Decimal
    on_top: Decimal


def _typed_for(
    account: Account, ctx: "BalanceContext", day: date,
) -> "tuple[CashLedgerWalk, tuple[CardLine, ...] | None]":
    """Return the account's walk and card lines as they stand once a balance is typed for *day*.

    The walk with an unsaved assertion in its place among the others, after any
    already typed for the day, whose figure nothing reads (the replay measures what
    precedes it), and a card's plan keyed by that walk: a payment into the card
    counts from its own date once a balance is typed for that date or later
    (:meth:`~._cash_plan.CardDates.balance_holds`).  The redemptions the card makes by
    itself are the fold's own: typing a balance earns and redeems no cash back, so
    the figure measured against holds each one made by *day* (task#6167).  So is the
    interest worked out for its closes, as the records say it until the figure is typed:
    that figure can itself say whether a statement was paid (:mod:`._card_rows_known`),
    and nobody knows it here.  Off a
    card the plan reads nothing of the walk, so it is not loaded again.

    Args:
        account: The account.
        ctx: The read pass.
        day: The day the balance is for.

    Returns:
        ``(walk, lines)``, what :func:`~._assertions.assertion_corrections` takes.
    """
    folded = _cash_fold.assembled_fold(account, ctx)
    anchors = folded.walk.anchor_facts
    unsaved = CashAnchorFact(
        anchor_id=_NOT_SAVED, account_id=account.id, anchor_balance=ZERO,
        observed_on=ObservedOn(day),
        asserted_at=datetime.combine(day, time.min, tzinfo=timezone.utc),
        recorded_on=day, is_opening=False,
    )
    walk = replace(folded.walk, anchor_facts=sorted(
        [*anchors, unsaved], key=lambda anchor: anchor.observed_on,
    ))
    if folded.plan.card is None:
        return walk, None
    plan = _cash_plan(
        account, folded.plan.basis, ctx.as_of, folded.calendar, walk,
    )
    return walk, card_lines(plan, folded.redemptions, folded.card_payments.charges)


def records_balance_at(
    account: Account, ctx: "BalanceContext", as_of: date,
) -> "RecordsBalance | None":
    """Return what an account's RECORDS produce at *as_of*, before a balance typed for it.

    The figure ruling **R-EU** asks the true-up form for (plan step X-f2-a):
    *"Shekel has $X"*, where X is what the recorded transactions add up to --
    NOT what the app currently reports, which after a balance is recorded for a
    day IS that recorded balance.

    **The distinction exists because the fold applies an assertion as a RESET**
    (``balance_at._assertions``: ``running = anchor.anchor_balance``, merged
    into the step list by ``_cash_steps._actual_steps`` for EVERY account kind
    today -- plan step X-f3c-5 is what stops merging it for the PLAIN ones).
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
    records alone.  **And what each later one of the day takes in besides**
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
    walk, laid_on = _typed_for(account, ctx, as_of)
    of_the_day = [
        correction for correction in assertion_corrections(walk, laid_on)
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
        on_top=round_money(on_top_by(walk, laid_on, as_of).purchases),
    )
