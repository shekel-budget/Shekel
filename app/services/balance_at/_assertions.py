"""Balance-at-T seam -- what a balance ASSERTION does to a running total.

Plan step **X-f3c-1** (shipped at ``2dad8512``).
The replay this module owns lived inside
:func:`app.services.cash_ledger.walk_cash_ledger` until then, and moving it here
is not a tidy-up: it is what makes the CUTOVER expressible.

**An assertion either SETS the balance or CHECKS it, and the account's walk says
which** (:attr:`~app.services.cash_ledger.CashLedgerWalk.typed_balance_sets_it`,
step#1226).  It sets it on an account whose value is estimated -- an IRA has no record
of a price movement to discard, so the user's declaration is the only fact and
re-deriving the correction on every read IS mark-to-market (ruling#100) -- and on a
card, whose day goes by the bank's own balance instead once a file has shown it whole
(:mod:`._closed_days`, step#7917).  On checking it checks: the recorded movements are
the balance (ruling#5020), so :func:`assertion_corrections` books nothing there, and what
is typed is compared with what it could hold (:func:`~._outstanding.could_hold`).

**The worked-out ledger reads this replay through the seam's public door**
(``ledger_lines._worked_out._account_lines``, task#2648): each of
these corrections, measured as the account's balance is (a card's by its fold,
with its unmarked rows in, :func:`~._card_books.card_books`, task#4583), is
what that ledger books as a balanced correction, and it could not reach them
here: ``ledger_lines`` importing ``balance_at._assertions`` is a private-module
import in every spelling (W9910,
:mod:`tools.pylint.shekel_checkers.package_privacy` -- no allowlist, and
``TYPE_CHECKING`` is not exempt).  The stored ledger's writer met the same wall,
so it kept a replay of its own, ``walk_account_ledger``, over its own STORED
postings: two statements of one running total, which rule 14 forbids however
well they agreed.  The choice this paragraph left plan step X-d was made at
task#2525 the one way that keeps a single replay --
:mod:`app.services.balance_at` re-exports :func:`assertion_corrections` and
:class:`CashAnchorCorrection`, and the account's corrections are the opening
plus one correction per element of this list (the writer's door
``walk_account_ledger`` framed them so until task#3155 deleted it).
Moving the replay DOWN into ``cash_ledger`` was the other spelling of
"reachable" and the fence refuses it: ``balance_before`` is a balance-at-T, and
that leaf's producer set is empty and stays empty (W9909).  The RESIDUE the
writer's walk used to read is the subject of a paragraph in
:mod:`app.services.cash_ledger._walk`.

**It is a prefix sum, which is the other reason it is here.**
:attr:`CashAnchorCorrection.balance_before` is the account's balance an instant
before an assertion -- a balance-at-T by any reading -- and the cash ledger's
producer set is EMPTY and stays empty (the W9909 registry's own words).  Stating
it in a private ``balance_at`` submodule is the placement that classification
exists to force, rather than a non-producer ruling that would have to argue a
running total is not a balance.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import dropwhile
from typing import NamedTuple

from app.enums import SettledDayBasisEnum
from app.services.cash_ledger import (
    CashAnchorFact,
    CashLedgerWalk,
    StatementCoverage,
)
from app.services.money_moved import Share
from app.utils.kinds_of_day import ObservedOn

from ._balance_steps import StepOf

_ZERO_MONEY = Decimal("0.00")


class CardLine(NamedTuple):
    """A line of a card's books that no dated movement records, as the replay asks it.

    What a card counts beside its recorded movements, whatever it is: a plan item
    on its own date (:meth:`~._cash_plan.OwnDatedItem.as_line`, ruling#2926), a
    redemption the card makes by itself on its own day
    (:meth:`~._card_rewards.AutomaticRedemption.as_line`, task#6167) and the
    interest worked out for a cycle on its closing day
    (:meth:`~._card_owed.InterestCharge.as_line`, step#1247).  One shape, so
    every reader of the books takes them in one list
    (:func:`~._cash_steps.card_lines`) and none can leave a kind out.

    Attributes:
        day: The day the card counts it from.
        net: What it moves the card by, signed into the account.
        counts_on_top: Whether no balance typed for the card holds it: a purchase
            or refund the bank has not been seen to take (ruling#5060).
        movement_id: The side (``budget.financial_event_sides``) it is, for a purchase
            in flight; ``None`` for one with no movement yet.
        name: What it is called.
        of: What the running total's step is of (:data:`~._balance_steps.StepOf`): the plan
            item, or the kind of money for a redemption or interest, which no item holds.
    """

    day: date
    net: Decimal
    counts_on_top: bool
    movement_id: int | None
    name: str | None
    of: StepOf


@dataclass(frozen=True)
class CashAnchorCorrection:
    """One assertion's balance correction: an opening or a true-up.

    The per-assertion result of :func:`assertion_corrections`.  The correction's
    delta is ``resets_to - balance_before``: the jump the user's assertion
    booked over what the recorded facts alone would have produced.  A correction
    whose ``balance_before`` already equals what its day is set to books nothing,
    which is the healthy steady state -- an account whose every movement is
    recorded needs no correction at all.

    On the worked-out ledger each of these books a balanced ``account_trueup``
    correction: :func:`app.services.ledger_lines._account_walk.account_corrections`
    wraps each one in an
    :class:`~app.services.ledger_lines.AccountAnchorCorrection`
    behind the account's ``account_opening`` (task#2648, as the
    stored ledger's writer framed them from task#2525; the module
    docstring says why it is reached through the seam's door).

    Attributes:
        anchor: The :class:`~app.services.cash_ledger.CashAnchorFact` this
            correction books for.
        balance_before: The replay's running balance JUST BEFORE this assertion
            resets it -- the account's OPENING EQUITY plus every source this
            assertion or an earlier one cleared, on top of the prior
            assertions.  A purchase on a card that no balance holds yet is not
            in it (ruling#5060).  It starts from the stored opening rather
            than from zero since plan step **X-f3c-2a**, which is what makes the FIRST
            assertion an ordinary correction: for an account whose books opened
            at the level its records imply, the opening's ``delta`` is
            ``0.00``, where it used to be the whole opening equity that the
            fold then had to back-project.
        resets_to: What its day is set to: the figure typed, or on a card the bank's
            own once a file has shown the day whole
            (:attr:`~app.services.cash_ledger.CashLedgerWalk.set_by_bank`, step#7917).
            :attr:`balance_before` where the figure is not read
            (:attr:`~app.services.cash_ledger.CashLedgerWalk.unread`), which so says
            what the records do and corrects nothing.
    """

    anchor: CashAnchorFact
    balance_before: Decimal
    resets_to: Decimal

    @property
    def observed_on(self) -> ObservedOn:
        """Return the civil day this correction is the closing balance FOR.

        The assertion twin of a side's bank day
        (:attr:`app.services.money_moved.Side.bank_day`), and the
        same rule: the day is resolved ONCE on the fact this correction wraps
        (ruling R-DH) and every consumer reads that one field rather than
        re-deriving one from a timestamp.

        Returns:
            The day of the assertion this correction books.
        """
        return self.anchor.observed_on

    @property
    def delta(self) -> Decimal:
        """Return the jump this assertion's RESET booked over the records.

        ``resets_to - balance_before``: what the user's declaration moved
        the running balance by, on top of what the recorded facts alone had
        produced.  ``0.00`` for the healthy steady state (an account whose every
        movement is recorded needs no correction).

        **Stated here so it is stated ONCE.**  Three readers need this pair --
        the fold's step list (``_cash_steps.running_steps``), its R-I seed, and
        the period view's assertion component
        (``_cash_periods.period_view_of``, plan step X-c1) -- and until X-c1 the
        fold RE-DERIVED it, which its own docstring had to pin with a test.  A
        property on the record retires that re-derivation.

        Returns:
            The signed correction as a ``Decimal``, in the same LEDGER-NATIVE
            sign as the asserted balance.
        """
        return self.resets_to - self.balance_before


def _posting_unsaid(share: Share) -> bool:
    """Return whether a share's day is the day the money was spent, not the day it posted.

    On a card the tick alone then says which balance typed for it has the money
    (**ruling#5060** and **ruling#5061**; :func:`_true_up_holding`).  Two kinds:

    * **a purchase dated by its tick** (``asserted``), which records the day it was made.
      One whose owner typed a posting day (``entered``) goes by that day, ticked or not;
    * **a row's own payment on another account than the row is planned on**, dated by the
      owner (``entered``): a row Credit put on a card, or a refund planned on checking and
      Received into it.  Its one day box is the day it was bought, whoever typed it.

    A bank line's own day (``observed``) says when either posted.  A bill paid on the
    account it lives on is not one of these (**ruling#2926**), nor is a transfer's side,
    whose leg is on its side's own account.

    True off a card too, for a purchase ticked there and for a bill planned on Savings and
    paid from checking, where both callers have asked first whether the account is a card.

    Args:
        share: Money the bank took.

    Returns:
        ``True`` for such a share, ticked or not.
    """
    known = share.side.bank_day.basis
    if share.is_purchase:
        return known is SettledDayBasisEnum.ASSERTED
    return (
        share.side.account_id != share.plan.account_id
        and known is SettledDayBasisEnum.ENTERED
    )


def _waits_to_post(share: Share, *, on_a_card: bool) -> bool:
    """Return whether a recorded movement on a card is waiting to post.

    A row Credit put on the card, or money Received into it, not ticked on the
    card's list and dated by no bank line (ruling#5061): its day is the day he
    bought it, which says nothing of whether the card company has posted it, and no
    balance typed for the card holds it until its tick.  A purchase recorded against
    an envelope with no tick is not one: it carries a posting day the owner typed,
    and goes by that day (ruling#5060).  A purchase nobody has dated at all is no
    recorded movement but the plan's (:attr:`~._cash_plan.OwnDatedItem.counts_on_top`).

    Args:
        share: Money the bank took.
        on_a_card: Whether the account is a card.

    Returns:
        ``True`` for such a movement; ``False`` for every other, and for every
        movement off a card.
    """
    return (
        on_a_card
        and _posting_unsaid(share)
        and share.side.balance_id is None
        and not share.is_purchase
    )


def _true_up_holding(
    share: Share, coverage: StatementCoverage, *, on_a_card: bool,
) -> "int | None":
    """Return the assertion a recorded movement not waiting to post is inside.

    The clearing rule for every movement but one kind on a card, a purchase ticked
    CC or a row Credit put there, ticked on the card's list while nobody has said when
    it posted (:func:`_posting_unsaid`).
    The day is then the day the money was spent and not the day it posted, so the
    date rule would put it in the first balance typed from that day, which may have
    left it out: **ticked, it is inside the balance it was ticked on, that one
    exactly** (ruling#5060 and ruling#5061; its tick keeps the day it was bought,
    task#2958).  Not ticked, a row Credit put on the card is waiting to post and
    inside none (:func:`_waits_to_post`), which its caller asks first.

    **A purchase whose posting day its owner typed goes by that day, ticked or not**
    (step#6891).  Bought Jan 17, $250.00 typed for Jan 18, $305.00 for Jan 20 and ticked
    there: Jan 18 owes $305.00.  Posted Jan 18, typed, the $250.00 held it, and Jan 18
    owes $250.00.

    **A bank line matched to either states the day it posted, and it goes by that
    day, ticked or not** (task#5094).  Bought Jan 18, $250.00 typed for Jan 20,
    $305.00 for Jan 22 and ticked there: Jan 20 owes $305.00.  Matched to a line
    posted Jan 18, the $250.00 held it, and Jan 20 owes $250.00.  *The purchase's
    tick was read before its day's basis until then, so it stayed at $305.00 and the
    payment due on what Jan 20 owed asked $55.00 too much, where a Credit row in the
    same state read $250.00.*

    A bill that lives on the card goes by its own date, ticked or not
    (ruling#2926, "marked or not"), by the rule a planned one's day is asked
    (:meth:`~app.services.cash_ledger.StatementCoverage.planned_anchor_holding`), so
    marking it paid moves it into no balance and out of none.

    Args:
        share: The movement, not waiting to post.
        coverage: The account's clearing rule.
        on_a_card: Whether the account is a card.

    Returns:
        The assertion's id, or ``None`` where none is typed late enough to hold it
        yet.
    """
    if (
        on_a_card and _posting_unsaid(share)
        and share.side.balance_id is not None
    ):
        return coverage.named_anchor_id(share.side)
    return coverage.anchor_holding(share.side)


def _card_line_held_by(
    coverage: StatementCoverage, line: CardLine,
) -> "int | None":
    """Return the assertion a line of a card's books that nothing records is inside.

    The clearing rule for a :class:`CardLine`: its day decides, but for one that
    counts on top of every balance typed, which none holds (ruling#5060).

    Args:
        coverage: The account's clearing rule.
        line: The line.

    Returns:
        The assertion's id, or ``None`` where none holds it.
    """
    if line.counts_on_top:
        return None
    return coverage.planned_anchor_holding(line.day, None)


def day_held(walk: CashLedgerWalk, line: CardLine) -> "date | None":
    """Return the day of the balance typed for a card that first says a figure holding *line*.

    The clearing rule the replay asks (:func:`_card_line_held_by`), as a day: what a
    charge the walk of a card's closes works out needs to know, because from that day
    on what the card owes is the figure typed, the charge in it
    (:mod:`._card_owed`).

    Args:
        walk: The card's walk.
        line: The line.

    Returns:
        The day, or ``None`` where no balance typed holds it.
    """
    return _day_of(walk, _card_line_held_by(walk.coverage, line))


def day_recorded_held(walk: CashLedgerWalk, share: Share) -> "date | None":
    """Return the day of the balance typed that first says a figure holding a recorded charge.

    :func:`day_held` for a movement the walk records, by the rule the replay places it
    with (:func:`_true_up_holding`): what a card would owe without a charge its bank
    dated (:attr:`~._card_owed._CardOwed.without`) needs to know when a figure typed has
    it.

    Args:
        walk: The card's walk.
        share: One of its movements, not waiting to post (:func:`_waits_to_post`), as
            no interest charge is: it is an entry under the card's Interest item, whose
            row budgets nothing of its own.

    Returns:
        The day, or ``None`` where no balance typed holds it.
    """
    return _day_of(walk, _true_up_holding(share, walk.coverage, on_a_card=True))


def _day_of(walk: CashLedgerWalk, anchor_id: "int | None") -> "date | None":
    """Return the day from which a typed figure has what the assertion *anchor_id* holds.

    That assertion's own day, or where its figure is not read
    (:attr:`~app.services.cash_ledger.CashLedgerWalk.unread`) the next one's whose is;
    ``None`` with none, and for ``None``.
    """
    if anchor_id is None:
        return None
    from_it = dropwhile(lambda anchor: anchor.anchor_id != anchor_id, walk.anchor_facts)
    return next((
        anchor.observed_on.civil for anchor in from_it
        if anchor.anchor_id not in walk.unread
    ), None)


@dataclass(frozen=True)
class _Line:  # pylint: disable=too-many-instance-attributes
    """One line of the account's books, and the assertion it is inside.

    Pylint: ``too-many-instance-attributes`` (8/7) -- the eight are one line's facts: its
    two days, what it moves, how a typed balance stands to it (three), and what it is
    (its movement, or a name).  Each reader here takes a different few, so a group would
    be unwrapped by all and read as a unit by none.

    Attributes:
        day: The day the account counts it from.
        taken_on: The day the bank took it, for a recorded movement: :attr:`day`, or
            later where a balance typed before the bank took it already held it
            (:meth:`~app.services.cash_ledger.StatementCoverage.counted_from`,
            step#6768).  ``None`` for a :class:`CardLine`, which no movement dates.
        amount: What it moves the account by, signed into the account.
        waiting: Whether it is a card's line waiting to post (ruling#5371): a
            purchase or a refund the bank has not been seen to take
            (:attr:`CardLine.counts_on_top`), or a row Credit put
            on the card and not ticked (:func:`_waits_to_post`).  No balance typed
            for the card holds one, and no bank line shows one.  ``False`` on every
            other account, where a purchase in flight is planned.
        held_by: The assertion's id, or ``None`` where no assertion holds it:
            always for a line :attr:`waiting`, and for any other line dated after
            the last balance typed.
        came_after: Whether it is a payment known not to be in a balance typed for
            the account: into a card, made after it, or out of the account that paid
            one, whose bank had yet to take it.
        movement_id: The side (``budget.financial_event_sides``) it is, recorded or in
            flight; ``None`` for a planned row or payment, for a redemption the
            card makes by itself and for its worked-out interest, which have none
            yet.
        name: What the movement, or the :class:`CardLine`, is called; ``None`` for a
            transfer's side no movement records yet.
    """

    day: date
    taken_on: date | None
    amount: Decimal
    waiting: bool
    held_by: int | None
    came_after: bool
    movement_id: int | None
    name: str | None

    @property
    def is_early(self) -> bool:
        """Return whether a typed balance held it before the bank took it (step#6768)."""
        return self.taken_on is not None and self.day < self.taken_on


class OnTop(NamedTuple):
    """What the books count by a day that no balance typed by then holds, by what it is.

    Attributes:
        purchases: The purchases on a card nobody had seen post by the day, a row
            Credit put on it among them (ruling#5060 and ruling#5061): negative,
            or positive where refunds outweigh them.
        payments: The payments known not to be in the account's last balance by the
            day, signed into the account: into a card and made after it, positive
            (task#5093), or out of the account that paid one, whose bank had yet to
            take it, negative (step#6528).
        purchase_ids: The movements :attr:`purchases` sums, which the card's tick
            list offers (:func:`~._card_books.movements_on_top`), so the list and
            the balance read one rule (task#5094).
    """

    purchases: Decimal
    payments: Decimal
    purchase_ids: frozenset[int]


def _lines(
    walk: CashLedgerWalk, card_lines: Iterable[CardLine] | None,
) -> list[_Line]:
    """Return every line of the books with the assertion each is inside.

    The one classification of a line, read by :func:`assertion_corrections` (what
    each assertion absorbs), :func:`on_top_by` (what none has by a day) and
    :func:`dated_lines` (what of a day's movement is waiting to post) and
    :func:`lines_on` (what a day's movement is made of), so none can part from
    another.  Whether a line is waiting to post is decided first, and a
    line waiting is inside no balance, so the on-top figure and the waiting tier
    read one answer (ruling#5371).

    Args:
        walk: The account's walk.
        card_lines: As :func:`assertion_corrections`.

    Returns:
        The recorded movements, then what a card counts beside them.
    """
    coverage = walk.coverage
    on_a_card = card_lines is not None
    lines = []
    for share in walk.moved:
        waiting = _waits_to_post(share, on_a_card=on_a_card)
        lines.append(_Line(
            day=walk.counted_from(share.side),
            taken_on=share.side.bank_day.civil,
            amount=share.amount, waiting=waiting,
            held_by=None if waiting
            else _true_up_holding(share, coverage, on_a_card=on_a_card),
            came_after=share.side.after_balance_id is not None,
            movement_id=share.side.id, name=share.name,
        ))
    lines.extend(
        _Line(
            day=line.day, taken_on=None,
            amount=line.net, waiting=line.counts_on_top,
            held_by=_card_line_held_by(coverage, line),
            came_after=False,
            movement_id=line.movement_id, name=line.name,
        )
        for line in card_lines or ()
    )
    return lines


class DatedLines(NamedTuple):
    """The books' lines as dated steps, a card's waiting to post apart from the rest.

    Attributes:
        recorded: ``(day, amount)`` for every line not waiting to post, on the day an
            outside record would show it: the account's settled movements on their bank
            days, and on a card its rows and payments
            counted from their own dates (ruling#2926), the redemptions it
            makes by itself (task#6167) and its worked-out interest (step#1247).
        waiting: ``(day, amount)`` for every line of a card's waiting to post
            (:attr:`_Line.waiting`); empty on every other account.
        early: ``(day, amount)`` for every line of :attr:`recorded` a typed balance held
            before the bank took it, on the day the account counts it from (step#6768).
        caught_up: The same lines on the days the bank took them, where the account's
            balance, which has them already, no longer moves.
    """

    recorded: list[tuple[date, Decimal]]
    waiting: list[tuple[date, Decimal]]
    early: list[tuple[date, Decimal]]
    caught_up: list[tuple[date, Decimal]]


def dated_lines(
    walk: CashLedgerWalk, card_lines: Iterable[CardLine] | None,
) -> DatedLines:
    """Return the books' lines on their days, split by whether each waits to post.

    What a day's facts read (:func:`~._cash_day_facts.day_facts`), so the waiting
    tier is decided by the one test that keeps a line out of every typed balance,
    the test :func:`on_top_by` reads, never a second spelling of it
    (ruling#5371).  :attr:`~DatedLines.recorded` and :attr:`~DatedLines.waiting` together
    hold every line once: the walk's movements and the :class:`CardLine` values,
    the same two lists the running total steps on
    (:func:`~._cash_steps.running_steps`).  That total steps a line on the day it counts
    from, so it is those two, plus :attr:`~DatedLines.early`, less
    :attr:`~DatedLines.caught_up`.

    Args:
        walk: The account's walk.
        card_lines: As :func:`assertion_corrections`.

    Returns:
        The :class:`DatedLines`, each list in no promised order.
    """
    split = DatedLines(recorded=[], waiting=[], early=[], caught_up=[])
    for line in _lines(walk, card_lines):
        if line.waiting:
            split.waiting.append((line.day, line.amount))
        elif line.is_early:
            split.recorded.append((line.taken_on, line.amount))
            split.early.append((line.day, line.amount))
            split.caught_up.append((line.taken_on, line.amount))
        else:
            split.recorded.append((line.day, line.amount))
    return split


class BooksLine(NamedTuple):
    """One line of the books on its day, as a reader listing what made up the day takes it.

    Attributes:
        movement_id: The side (``budget.financial_event_sides``) it is, recorded or in
            flight, or ``None`` for a card's row or payment counted from its date
            (ruling#2926), a redemption the card makes by itself (task#6167) and
            its worked-out interest (step#1247), which no movement records yet.
        amount: What it moves the account by, signed into the account.
        waiting: Whether it is a card's line waiting to post (:attr:`_Line.waiting`,
            ruling#5371): in the day's ``waiting``, not its ``recorded``.
        name: What it is called: a recorded movement's own name, or a card's item
            counted from its own date, its own redemption or its interest.
            ``None`` for a transfer's side no movement records yet, which has no
            name of its own.
        taken_later_on: On the day a typed balance already held it, the later day the
            bank took it (step#6768); ``None`` for every other line.  Not in the day's
            ``recorded``, which has it on that later day.
        counted_since: On the day the bank took it, the earlier day the account has
            counted it from, a typed balance having held it; ``None`` for every other.
    """

    movement_id: int | None
    amount: Decimal
    waiting: bool
    name: str | None
    taken_later_on: date | None
    counted_since: date | None


def lines_on(
    walk: CashLedgerWalk, card_lines: Iterable[CardLine] | None, day: date,
) -> list[BooksLine]:
    """Return the books' lines dated *day* that move money, each saying whether it waits.

    The lines a day's ``recorded``, ``waiting`` and ``early`` sum
    (:func:`~._cash_day_facts.day_facts`), off the one classification those are
    split by.  A line a typed balance held before the bank took it is on both its days,
    each naming the other (step#6768), and those counted ahead of the bank sum to
    ``early``; of the rest, the lines not waiting sum to the day's ``recorded`` and the
    others to its ``waiting``.  A line moving ``$0.00`` is left out: it adds nothing to either,
    and a reader listing it would invite the owner to chase what moved no money.

    Args:
        walk: The account's walk.
        card_lines: As :func:`assertion_corrections`.
        day: The day.

    Returns:
        The :class:`BooksLine` values, the recorded movements first, then what a
        card counts beside them.
    """
    return [
        BooksLine(
            movement_id=line.movement_id, amount=line.amount,
            waiting=line.waiting, name=line.name,
            taken_later_on=line.taken_on if line.is_early and line.day == day else None,
            counted_since=line.day if line.is_early and line.taken_on == day else None,
        )
        for line in _lines(walk, card_lines)
        if day in (line.day, line.taken_on) and line.amount != _ZERO_MONEY
    ]


def on_top_by(
    walk: CashLedgerWalk,
    card_lines: Iterable[CardLine] | None,
    day: date,
) -> OnTop:
    """Return what the books count by *day* that no balance typed by then holds.

    The purchases on a card nobody has seen post by *day* (ruling#5060), and
    the rows Credit put on it (ruling#5061): not ticked, or ticked on a later
    balance.  $250.00 typed Jan 20 with $55.00 bought
    Jan 18 and not ticked: ``-$55.00`` on Jan 20, and the card owes $305.00.
    And the payments into it that came after the day's last balance
    (task#5093): $800.00 typed Jan 17 and the $800.00 payment marked paid that day is
    ``$800.00``, and the card owes nothing.
    On the account that paid it, the payments its bank had yet to take (step#6528):
    $200.00 sent Jan 13 and not yet out of the $2,000.00 typed that day is ``-$200.00``,
    and the account holds $1,800.00.  Otherwise ``$0.00`` off a card, whose assertion
    holds everything dated by it.

    Asked only of a day the walk carries an assertion FOR: on any other day a line
    waiting for the next assertion is held by none yet and would be counted here.

    Args:
        walk: The account's walk, carrying an assertion dated *day*.
        card_lines: As :func:`assertion_corrections`.
        day: The assertion's day.

    Returns:
        The :class:`OnTop`, each sum signed into the account.
    """
    return _on_top(walk, card_lines, day, _typed_by(walk, day))


def purchases_waiting_when_typed(
    walk: CashLedgerWalk,
    card_lines: Iterable[CardLine] | None,
    anchor: CashAnchorFact,
) -> Decimal:
    """Return the purchases on a card that *anchor*'s balance left out when it was typed.

    :func:`on_top_by`'s purchases, asked of one balance and not of a day (step#7183): a
    purchase ticked on a later balance of the same day was still waiting when the first
    was typed.  $250.00 typed twice for Jan 28 with $650.00 bought by then and ticked on
    the second: the first left out ``-$650.00``, and the second ``$0.00``.

    Args:
        walk: The account's walk, carrying *anchor*.
        card_lines: As :func:`assertion_corrections`.
        anchor: The balance.

    Returns:
        Their sum, signed into the account: negative, or positive where refunds
        outweigh the purchases.
    """
    position = walk.anchor_facts.index(anchor)
    return _on_top(
        walk, card_lines, anchor.observed_on.civil,
        frozenset(fact.anchor_id for fact in walk.anchor_facts[:position + 1]),
    ).purchases


def _on_top(
    walk: CashLedgerWalk,
    card_lines: Iterable[CardLine] | None,
    day: date,
    typed: frozenset[int],
) -> OnTop:
    """Return what the books count by *day* that none of the balances *typed* holds.

    Args:
        walk: The account's walk.
        card_lines: As :func:`assertion_corrections`.
        day: The last day a line counts from.
        typed: The ids of the balances typed by then.

    Returns:
        The :class:`OnTop`, each sum signed into the account.
    """
    on_top = [
        line for line in _lines(walk, card_lines)
        if line.day <= day and line.held_by not in typed
    ]
    purchases = [line for line in on_top if not line.came_after]
    return OnTop(
        purchases=sum((line.amount for line in purchases), _ZERO_MONEY),
        payments=sum(
            (line.amount for line in on_top if line.came_after), _ZERO_MONEY,
        ),
        purchase_ids=frozenset(line.movement_id for line in purchases),
    )


class Held(NamedTuple):
    """What a balance typed for a day holds of an account's books.

    Attributes:
        total: What the account held before its records and every line held, signed into
            the account.
        movement_ids: The recorded movements among those lines.
    """

    total: Decimal
    movement_ids: frozenset[int]


def held_by_then(
    walk: CashLedgerWalk,
    card_lines: Iterable[CardLine] | None,
    day: date,
) -> Held:
    """Return what the account's opening and the lines in a balance typed by *day* come to.

    The records' part of what a balance typed for *day* is compared with
    (:func:`~._outstanding.could_hold`): the opening, and every line of the books an
    assertion dated by then holds.  A line it is known not to hold is left out,
    as :func:`on_top_by` names it, and money said to be already out of it that the bank
    took later is in.  $2,000.00 typed for checking on Jan 17 with $200.00 on its way to
    a card already out of it, taken Jan 18, over $2,200.00 of records: they come to
    $2,000.00, though the account holds $2,200.00 until the 18th.

    Asked only of a day the walk carries an assertion FOR, as :func:`on_top_by` is.

    Args:
        walk: The account's walk, carrying an assertion dated *day*.
        card_lines: As :func:`assertion_corrections`.
        day: The assertion's day.

    Returns:
        The :class:`Held`, its total exact.
    """
    typed_by_then = _typed_by(walk, day)
    held = [
        line for line in _lines(walk, card_lines) if line.held_by in typed_by_then
    ]
    return Held(
        total=walk.opening_level + sum(
            (line.amount for line in held), _ZERO_MONEY,
        ),
        movement_ids=frozenset(
            line.movement_id for line in held if line.movement_id is not None
        ),
    )


def _typed_by(walk: CashLedgerWalk, day: date) -> frozenset[int]:
    """Return the ids of the balances typed for *day* or an earlier one."""
    return frozenset(
        anchor.anchor_id for anchor in walk.anchor_facts
        if anchor.observed_on.civil <= day
    )


def assertion_corrections(
    walk: CashLedgerWalk,
    card_lines: Iterable[CardLine] | None,
) -> list[CashAnchorCorrection]:
    """Replay *walk*'s facts under the RESET, returning one correction each.

    Seeds the running balance at what the account held before its records
    (:attr:`~app.services.cash_ledger.CashLedgerWalk.opening_level`) and, per
    assertion in business-date order, advances it by every settled source that
    assertion CLEARED
    (:meth:`app.services.cash_ledger.StatementCoverage.anchor_holding`),
    records what the balance was JUST BEFORE, then RESETS it to the asserted
    value, or to the bank's own for a card's day a file has shown whole
    (:attr:`~app.services.cash_ledger.CashLedgerWalk.set_by_bank`, step#7917).

    **The seed is a RECORDED FACT since plan step X-f3c-2a, and that is what
    makes every assertion the same kind of thing.**  This replay started at
    zero, so the first assertion's correction came out as the whole of what the
    account held before its records began -- a quantity the fold then had to
    move into its own seed and cancel with an equal-and-opposite step (ruling
    **R-I**), and which was silently re-elected whenever an assertion was
    BACK-DATED, because "the opening" was decided by sort position.  Reading
    the level from ``budget.account_openings`` deletes the special case rather
    than relocating it: ``corrections[0]`` is now an ordinary correction whose
    delta is the difference between what the owner declared and what the books
    say, ``$0.00`` on every production account the migration seeded.

    **Resetting at EVERY assertion -- not seeding from the latest one -- is what
    makes the past the assertion history.**  The shipping projection read only
    the newest anchor (:func:`app.services.cash_ledger.resolve_anchor`) and
    carried it BACKWARD over the past, which is why a pre-anchor date read
    today's balance rather than the balance the user actually asserted then
    (finding B-18 / cash D3: measured on production 2026-07-25, the scalar
    answers ``$2,932.41`` for 2026-06-03 while the period map omits those 8
    periods entirely).  Replaying all of them -- **61 on the real Checking
    account, measured on a production clone 2026-08-27** against the 52 over 119
    days ``typed_balances.cash_anchor_facts`` records for 2026-07-25 -- means the past
    is what the user recorded rather than a back-projection of the present.

    **A settled source attributed AFTER the latest assertion rides on top of it,
    and that is the money the app currently loses.**  Today's shipping
    projection excludes every settled row (the anchor is assumed to reflect
    them) and the anchor predates them, so they are counted by NO producer until
    the user re-asserts the balance: measured on production 2026-07-25,
    ``$2,108.15`` invisible at that instant, and ``$53,880.81`` gross across 130
    rows over 45 assertion gaps historically (finding cash D1).  Here such a
    source is in no bucket at all and the fold's own step list carries it.

    **Which assertion clears a source is ASSIGNED, not scanned, and that is
    ruling R-FL** (plan step X-f3a-1).  This advanced a monotonic ``absorbed``
    pointer through the day-sorted sources while the current assertion
    ``covers`` them, which was correct only while "cleared by this assertion"
    was monotone in the day.  A RECORDED clearing fact is not: statement B
    legitimately clears a line dated before one of statement A's, and a pointer
    meeting that line halts and silently shorts every later assertion.  So
    :class:`~app.services.cash_ledger.StatementCoverage` answers per source,
    this loop groups by the answer, and the loaders' ordering stops being a
    precondition of the money being right.  Two assertions about ONE day are
    still not a conflict: an unlinked source lands on the first of them, the
    second absorbs nothing, and the LAST is that day's closing balance -- which
    is what a user re-reading their bank later the same day means.

    **The loaders' ordering is still a contract, for a smaller reason.**
    ``cash_anchor_facts`` returns assertions ascending by
    ``(observed_on, created_at, id)`` -- BUSINESS date first, which is what the
    coverage rule bisects and what makes "the FIRST is the opening" true -- and
    ``money_moved.moved_on`` returns the money that moved in the bank's order,
    which keeps the replay reproducible.  Neither is load-bearing for WHICH assertion absorbs what.

    **There are none on an account a typed balance only checks** (step#1226,
    ruling#5020): checking, and savings whose interest is not estimated
    (:attr:`~app.services.cash_ledger.CashLedgerWalk.typed_balance_sets_it`).  Its
    balance is its opening and its records, so every caller booking these books
    nothing there, and none has to know which accounts those are.  What such an
    account's typed balance is compared with is :func:`~._outstanding.could_hold`'s.

    **A true-up includes a card's unmarked row dated on or before it**
    (ruling#2926).  Such a row is a step on the running total from its own date, so
    the balance just before the reset holds it, and the reset then books the
    difference from THAT rather than laying the row on top: typed $800 over an
    unmarked $800 reads $800 and not $1,600.  The clearing rule is the same one a
    recorded movement takes.

    **It does not include a purchase on the card nobody has seen post**
    (ruling#5060; :attr:`CardLine.counts_on_top`).  A card company
    leaves a pending charge out of the balance it shows, so the balance typed is
    taken not to hold one until its tick or its posting day says so: typed $250
    with a $55 purchase bought by then, the card owes $305 from that day.  The
    purchase stays a step on its own date and no correction absorbs it.  Ticked, it
    is a recorded movement, and so is a row Credit put on the card, which counts on
    top the same way until its own tick (ruling#5061;
    :func:`_true_up_holding`).

    **It includes a redemption the card made by itself on or before its day**
    (task#6167), whether or not a statement showing it is recorded: the figure
    typed off the card's site is net of it.  $1,250.00 bought Feb 3 redeems $25.00 on
    Feb 4, and $1,225.00 typed Feb 10 measures $0.00 of difference.  *Until then the
    redemption was dated the reader's tomorrow, after every true-up, so the
    $25.00 came off the $1,225.00 a second time.*

    **It includes the interest worked out for a cycle that closed on or before its
    day** (step#1247): $800.00 owed, $19.94 charged Feb 5 and $819.94 typed Feb 10
    measure $0.00 of difference.  One typed on the closing day is taken to hold it,
    though the card company may post it that night; the next one typed puts that
    right.

    **Every caller says whether the account is a card, and what it lays on the
    records, and nothing is the default** (task#4583): the read fold hands a
    card's lines (:func:`~._cash_steps.card_lines`), and the worked-out ledger reads
    a card's corrections off that fold (:func:`~._card_books.card_books`) and asks
    this with ``None`` only of an account that is no card
    (``ledger_lines._worked_out._account_lines``).  The items defaulted to none
    until then, and the ledger's framing took the default for a card too, so
    its true-ups parted from the fold's while a row on the card was unmarked.

    Args:
        walk: The account's :class:`~app.services.cash_ledger.CashLedgerWalk`.
        card_lines: What a card counts that no dated movement records
            (:func:`~._cash_steps.card_lines`), empty where it counts nothing so;
            ``None`` for an account that is no card.

    Returns:
        One :class:`CashAnchorCorrection` per assertion, in the walk's
        business-date order, so ``[0]`` is the OPENING.  Empty for a walk with
        no assertions, and for an account a typed balance only checks.
    """
    if not walk.typed_balance_sets_it:
        return []
    cleared: dict[int, Decimal] = {}
    for line in _lines(walk, card_lines):
        if line.held_by is not None:
            cleared[line.held_by] = (
                cleared.get(line.held_by, _ZERO_MONEY) + line.amount
            )

    corrections: list[CashAnchorCorrection] = []
    # The books start at what the account HELD before its records begin, a
    # recorded fact since plan step X-f3c-2a rather than a constant this replay
    # backed out of its own first assertion.  Seeding at zero is what made the
    # opening's correction the whole opening equity and forced the fold to
    # back-project it (ruling R-I); from the real level every assertion is one
    # kind of thing, and the FIRST is no longer special.
    running = walk.opening_level
    for anchor in walk.anchor_facts:
        running += cleared.get(anchor.anchor_id, _ZERO_MONEY)
        correction = CashAnchorCorrection(
            anchor=anchor, balance_before=running,
            # One not read says what the records do, whatever they are.
            resets_to=running if anchor.anchor_id in walk.unread
            else walk.set_by_bank.get(anchor.anchor_id, anchor.anchor_balance),
        )
        corrections.append(correction)
        # The assertion resets the walked total: what its day is set to outranks
        # the recorded facts before it.
        running = correction.resets_to
    return corrections
