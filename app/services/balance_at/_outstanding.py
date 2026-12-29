"""Balance-at-T seam -- what a balance the owner typed is compared with.

**One figure per account, and never one per balance typed.**  The latest balance the
owner typed, less what the account's records say it could hold: its stored opening
equity, plus every record a balance typed for that day holds (:func:`could_hold`).  A
card's true-ups each book the jump to the balance just typed, so they telescope and
their sum is a function of the last one alone (ruling **R-FN**).

**It moves no money and is stored nowhere** (ruling#5020).  On checking, and on savings
whose interest is not estimated, a typed balance does nothing but this: the records are
the balance, and what is typed is what they are checked against.  On a credit card the
typed balance also sets what is owed (:mod:`._assertions`), and this is the same
subtraction with every such reset left out.

**On checking, what its bank had not posted is taken off the records**
(:func:`~._checked.not_posted_by`, step#1226's Decision).  What is typed there is SECU's
AVAILABLE balance, which already leaves out what is pending, while the records hold a
purchase only once it posts.  $1,000.00 of posted records, a $40.00 purchase entered and
not posted, $960.00 typed: ``1,000.00 - 40.00 = 960.00``, and nothing is unexplained.
*Compared with the posted records alone it read $40.00 of spend nobody had recorded, of a
purchase he had.*  **And what he spent later that day, once the two had matched, is left
out** (:func:`~._checked.left_out_since`), so a check that came out right stays right.

**PLAIN accounts only**, the scope :func:`~._records.records_balance_at` states too.  A
modelled account's typed balance is not a check against recorded cash: an IRA has no
record of a price moving, so the reset IS mark-to-market and the same subtraction is its
GAIN (ruling **R-FO**).  Widening the question to those kinds is finding **N-213**.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple

from app.models.account import Account
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)
from app.services.cash_ledger import CashLedgerWalk
from app.services.liability_sign import asks_owed
from app.services.money_moved import Share
from app.utils.books_boundary import first_movement_day
from app.utils.money import ZERO, round_money

from . import _cash_fold
from ._assertions import held_by_then, on_top_by
from ._checked import left_out_since, not_posted_by
from ._inputs import _require_scenario

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


class CouldHold(NamedTuple):
    """What a balance typed for a day could hold, and what was taken off to say so.

    Attributes:
        balance: What the balance typed is compared with: the opening and the records it
            holds, :attr:`waiting` taken off.  Signed into the account.
        waiting: What had been spent or paid by the day that the bank had not posted,
            which the available balance typed leaves out already: none on a debt, whose
            lender leaves a pending charge out of what is owed, as the records do
            (ruling#5060).
        movement_ids: The recorded movements :attr:`balance` holds, :attr:`waiting` apart.
    """

    balance: Decimal
    waiting: list[Share]
    movement_ids: frozenset[int]

    @property
    def not_posted(self) -> Decimal:
        """Return what :attr:`waiting` comes to: negative, or ``0.00``."""
        return _total(self.waiting)


def _total(shares: Iterable[Share]) -> Decimal:
    """Return what *shares* move the account by together."""
    return sum((share.amount for share in shares), ZERO)


def could_hold(
    account: Account,
    folded: "_cash_fold.AssembledCashFold",
    walk: CashLedgerWalk,
    day: date,
) -> CouldHold:
    """Return what a balance typed on *account* for *day* could hold.

    The ONE figure a typed balance is compared with on an account it only checks, before
    it is saved (:func:`~._records.records_balance_at`) and once it is
    (:func:`cash_outstanding_difference`), so what the form says is what the page says.

    Args:
        account: The account.
        folded: Its fold, whose purchases on their way the bank has yet to post.
        walk: The fold's walk, or that walk with a balance about to be saved in it:
            one carrying a balance typed for *day*.
        day: The day.

    Returns:
        The :class:`CouldHold`, exact.
    """
    held = held_by_then(walk, folded.card_lines, day)
    waiting = [] if asks_owed(account.account_type) else not_posted_by(
        walk, folded.plan.on_their_way, held.movement_ids, day,
    )
    return CouldHold(
        balance=held.total + _total(waiting), waiting=waiting,
        movement_ids=held.movement_ids,
    )


@dataclass(frozen=True)
class BooksSpan:
    """The days an account's books cover, up to a declared balance.

    The span the outstanding difference ACCUMULATED OVER, carried on the
    difference itself so a reader asking whether anything has checked those
    days cannot ask about a different range than the figure was taken from.
    That pairing is the shape this seam keeps closing (finding **N-354**): two
    dates and a figure passed as three arguments agree only because one caller
    spelled them consistently.

    Attributes:
        first_day: The day AFTER the books opened
            (:func:`~app.utils.books_boundary.first_movement_day`, the one
            spelling of that day since plan step ``balance:X-f3c-2b-2c``).  An
            opening equity is the CLOSING balance for ``opened_on`` (ruling
            **R-HG**), so that day is already inside the level the difference
            is measured from and no movement may be dated on it -- a
            deferrable constraint trigger makes such a row unstorable since
            plan step X-f3c-2b-1.
        last_day: The day of the account's latest assertion -- the declaration
            the difference is measured against.
    """

    first_day: date
    last_day: date

    @property
    def is_empty(self) -> bool:
        """Return whether the books cover no day before the declaration.

        **True is an ordinary state, not a defect**, and it is the state every
        account is CREATED in: ``account_service.create_account`` writes the
        opening and the origination assertion for one day from one typed
        figure, so a brand-new account's latest assertion falls ON
        ``opened_on`` and there is nothing between the two to explain.

        **It is reachable ONLY that way, and a first draft claimed otherwise.**
        That draft said this is also finding **N-400**'s state -- a back-dated
        assertion landing strictly BELOW the books -- which cannot happen:
        ``opened_on`` is the origination assertion's own day and the
        restatement door refuses moving it past any asserted day
        (``cash_ledger.reject_books_open_after_an_assertion``), so the LATEST
        assertion is never below ``opened_on`` however many are back-dated
        under it.  A back-dated assertion is simply not the governing one.  The
        test that was written to build N-400's state measured exactly that and
        is now named for it.

        Returns:
            True when the latest assertion is dated ON the day the books
            opened, so no day lies between the two.
        """
        return self.last_day < self.first_day


@dataclass(frozen=True)
class LeftOut:
    """What an account has recorded that :attr:`CashOutstandingDifference.books` leaves out.

    The page prints each on a line of its own, so its owner can add up the opening and
    everything recorded and come to the figure shown.

    Attributes:
        on_top: The purchases on a card nobody had seen post by the day, which
            the declared balance leaves out and the books therefore do too
            (ruling#5060): negative for purchases, ``0.00`` off a card.
        paid_since: The payments dated by that day and known not to be in the
            declared balance, left out for the same reason and
            signed into the account: positive into a card, for one that came after
            its balance (task#5093), and negative out of the account that paid it,
            for one its bank had yet to take (step#6528).
        not_posted: What had been spent by that day that the bank had not posted,
            taken off the books (:attr:`CouldHold.not_posted`): negative, and
            ``0.00`` on a card, whose own are :attr:`on_top`.
        spent_since: Whether what was entered later that day is left out,
            the balance having matched before it (:func:`~._checked.left_out_since`).
            Never on a card.
        already_in: What arrived and was already in the balance the account was opened with,
            on its owner's word (step#7251, **ruling#7411**): an amount, positive.  Recorded,
            and counted in :attr:`CashOutstandingDifference.opening_equity`.
        already_out: What left and was already out of it, the same way.
    """

    on_top: Decimal
    paid_since: Decimal
    not_posted: Decimal
    spent_since: bool
    already_in: Decimal
    already_out: Decimal


@dataclass(frozen=True)
class CashOutstandingDifference:
    """What an account's owner typed, beside what its records say it could hold.

    The output of :func:`cash_outstanding_difference`.

    **Both sides are published, never the difference alone.**  A single number on screen
    cannot be checked against anything; naming both sides lets the owner do the
    subtraction.

    Attributes:
        opened_on: The civil day the account's books opened.
        opening_equity: What they opened WITH, as its owner typed it (plan step X-f3c-2a,
            ruling **R-GX**), cent-quantized and LEDGER-NATIVE.
        asserted_on: The civil day of the account's latest assertion.
        asserted_at: The moment it was typed.
        asserted: The balance the owner declared for that day, cent-quantized.
        books: What the account's records say that balance could hold
            (:func:`could_hold`): :attr:`opening_equity` plus every record dated on or
            before the day, no assertion applied, less what :attr:`left_out` names.
            Cent-quantized.
        left_out: What is recorded by that day and not in :attr:`books`.
    """

    opened_on: date
    opening_equity: Decimal
    asserted_on: date
    asserted_at: datetime
    asserted: Decimal
    books: Decimal
    left_out: LeftOut

    @property
    def span(self) -> BooksSpan:
        """Return the days this difference accumulated over.

        Returns:
            The :class:`BooksSpan` from the day after the books opened through
            the assertion's own day.
        """
        return BooksSpan(
            first_day=first_movement_day(self.opened_on),
            last_day=self.asserted_on,
        )

    @property
    def leaves_purchases_out(self) -> bool:
        """Return whether :attr:`books` leaves a card's unposted purchases out.

        Returns:
            True when :attr:`LeftOut.on_top` is not zero, so the card says what it left out.
        """
        return self.left_out.on_top != ZERO

    @property
    def leaves_payments_out(self) -> bool:
        """Return whether :attr:`books` leaves out a payment made since the declaration.

        Returns:
            True when :attr:`LeftOut.paid_since` is not zero, so the card says what it left
            out.
        """
        return self.left_out.paid_since != ZERO

    @property
    def takes_purchases_off(self) -> bool:
        """Return whether :attr:`books` has anything taken off that had not posted.

        Returns:
            True when :attr:`LeftOut.not_posted` is not zero, so the page says what it took
            off.
        """
        return self.left_out.not_posted != ZERO

    @property
    def amount(self) -> Decimal:
        """Return what the records cannot explain, signed.

        **POSITIVE means the owner typed MORE than the records hold**: money the account
        has that nothing recorded put there.  Negative is the mirror: spend nobody
        recorded.  The same convention, in the same direction, as the balance form's
        preview (``accounts.difference.difference_verdict``), which is why the two share
        one verdict.  **On checking they share the figure too** (:func:`could_hold`).  On
        a card they do not: the preview measures against the balance just before the one
        about to be typed, which holds every earlier true-up's reset, and this measures
        against the records alone, so each writes its own sentences.

        ``0.00`` is what the check is for: every movement the bank showed is recorded.

        Returns:
            ``asserted - books``, exact to the cent (both sides are
            cent-quantized before they reach this).
        """
        return self.asserted - self.books


def cash_outstanding_difference(
    account: Account, ctx: BalanceContext,
) -> "CashOutstandingDifference | None":
    """Return what *account*'s records cannot explain of its latest typed balance, or ``None``.

    Reads only -- no writes, no commit, and no money moves: the figure is a subtraction
    over facts the fold has already loaded.

    **The latest assertion is read off the walk's ORDER, never re-derived.**
    :func:`app.services.cash_ledger.cash_anchor_facts` loads its rows
    ``(observed_on, created_at, id)`` ascending -- BUSINESS date first -- so the LAST
    fact is the one :func:`app.services.cash_ledger.resolve_anchor` calls current.  A
    ``max()`` here would be a second statement of that order.

    Args:
        account: The account to measure.  Must belong to ``ctx.user_id``, which
            :func:`~._cash_fold.assembled_fold` REFUSES rather than trusts.
            Must be attached to ``db.session``.  Its KIND is consulted once,
            for the scope below.
        ctx: The read pass's :class:`~._context.BalanceContext`.  Its scenario
            scopes the postings the books side folds; assertions and the
            opening are per-ACCOUNT and are the same in every scenario.  Its
            ``as_of`` decides nothing here -- every assertion has already
            happened (:func:`app.services.anchor_service.resolve_observation_day`
            refuses a future day at both write doors), so there is no clock to
            bound them by.

    Returns:
        The :class:`CashOutstandingDifference`, or ``None`` in the two cases
        where the question does not apply: an account whose balance carries a
        MODELLED tier (see the module docstring -- ruling **R-FO**, finding
        **N-213**), and an account carrying no assertion at all, which has
        declared nothing for its books to disagree with.  The second is
        production-unreachable, and what makes it so TODAY is
        ``account_service.create_account``, which writes an origination
        assertion and CHECKS that it landed; migration ``cfb15e782f86``
        backfilled the accounts that predated the rule and its own header
        records that its data path is now permanently unreachable, so it
        CLOSED the gap rather than holding it closed.  Answered rather than
        raised, exactly as the walk answers it.

    Raises:
        BaselineMissingError: When *ctx* carries no baseline scenario.
        ForeignAccountError: When *account* belongs to another owner.
        PayCalendarError: When the owner's paydays cannot define a calendar,
            and :exc:`RuntimeError` when a planned row names a pay period that
            calendar does not hold.  **Neither is this function's own**: both
            come out of :func:`~._cash_fold.assembled_fold`, which is the door
            it takes the walk through, and they are listed because a caller
            reading only this signature would not know it assembles a whole
            fold to read three fields off it.
    """
    _require_scenario(ctx)
    if classify_account(account) is not AccountProjectionKind.PLAIN:
        return None
    folded = _cash_fold.assembled_fold(account, ctx)
    if not folded.walk.anchor_facts:
        return None
    # The GOVERNING assertion: the loader's order makes it the last fact, and
    # this reads that order rather than restating it (see above).
    governing = folded.walk.anchor_facts[-1]
    typed_for = governing.observed_on.civil
    on_top = on_top_by(folded.walk, folded.card_lines, typed_for)
    compared_with = could_hold(account, folded, folded.walk, typed_for)
    since = [] if folded.walk.typed_balance_sets_it else left_out_since(
        governing, compared_with.balance, [
            *(
                share for share in folded.walk.moved
                if share.side.id in compared_with.movement_ids
            ),
            *compared_with.waiting,
        ],
    )
    since_ids = {share.side.id for share in since}
    not_posted = _total(
        share for share in compared_with.waiting if share.side.id not in since_ids
    )
    return CashOutstandingDifference(
        opened_on=folded.walk.opening.opened_on,
        opening_equity=round_money(folded.walk.opening.opening_equity),
        asserted_on=typed_for,
        asserted_at=governing.asserted_at,
        asserted=round_money(governing.anchor_balance),
        books=round_money(compared_with.balance - _total(since)),
        left_out=LeftOut(
            on_top=round_money(on_top.purchases),
            paid_since=round_money(on_top.payments),
            not_posted=round_money(not_posted),
            spent_since=bool(since),
            already_in=round_money(_total(
                share for share in folded.walk.in_the_opening if share.amount > 0
            )),
            already_out=round_money(-_total(
                share for share in folded.walk.in_the_opening if share.amount < 0
            )),
        ),
    )
