"""The door that turns a bank line of money COMING IN into the row it is.

Ruling **bank_import:R-GW**, plan step ``bank_import:X-gf-1``.  **It MOVES MONEY**: a line
recorded here becomes a cash movement the app did not have, dated the day the
bank posted it.

**It exists because the two refusals that bound the create arm point at each
other, and an inflow sits between them.**  :func:`~._accept._reject_empty_side`
refuses a match with no app row, saying *"a bank line with no app row is what
X-f6a-3b turns into a purchase"*; :func:`~._create._load_line` refused EVERY
inflow, saying -- until this step rewrote it to name this door too --
*"Match it to the row it belongs to instead"*.  (It refuses only the inflows
no container answer claims since plan step ``bank_import:X-gj-2b-2``.)

**THAT STEP TOOK PART OF THIS DOOR'S OWN CASE, and the honest thing is to say
which part.**  Measured 2026-09-01 on a clone of the developer's data, over
every recorded inflow smaller than `$39.54`: **13 lines, of which 5 are card
refunds and every one of those 5 carries a container answer** -- Walmart
`$11.73` and `$18.06`, Amazon `$20.58`, `$28.29` and `$37.80`.  They are the
PURCHASE door's now.  What remains this door's is the other 8, the `$0.10` to
`$0.22` dividends, which no rule claims.  The argument above is unchanged in
its SHAPE -- a deposit no row explains and no rule claims still has no other
act -- and narrower in its extension than the measurement beneath it, which was
taken before a refund could be filed at all.  Each refusal is right on its
own.
Together they leave a whole DIRECTION of movement with no act at all, and the
review screen counts every one of those lines as work forever.

**Measured on the developer's own dev database 2026-08-27**, over the 27 lines
``awaiting_review_count`` reports: EIGHT are inflows smaller than `$39.54`, the
smallest positive row the hand-build form offers -- five dividends of `$0.12`
to `$0.22` and three card refunds of `$11.73` to `$28.29`, **`$58.87`**
together.  No single row and no SUM of positive rows can equal one of them, so
every match that would dispose of one asserts a falsehood and books a residual
nobody owes.  This door is what makes them disposable TRUTHFULLY, by recording
the money instead of the opinion.

**Why an INCOME row and never a purchase.**  A purchase is the app's record of
one payment against a container that reserves for it, and a DEPOSIT reserves
nothing.

**That argument is about a deposit and NOT about every inflow, which the schema
no longer decides for it** (ruling **bank_import:R-II**, plan step
``bank_import:X-gj-2b``).  It used to end *-- ``ck_transaction_entries_positive_amount``
says so in the schema*, and that citation is now false: the CHECK is
``amount <> 0``, so a NEGATIVE purchase is writable and a merchant credit is one
-- a refund back into the container its merchant rule names.  What still holds
is the case this door is for: a deposit that no spending rule claims reserves
nothing, so there is no container to file it against and income is the honest
record.
So this door asks the owner for no destination at all: there is nothing to pick
between, which is why its control is a tick rather than a select.

**A standing rule DOES reach it now** (ruling **R-HT(a)**, plan step
``bank_import:X-gj-2a``), and this paragraph said the opposite until then: *no
merchant rule reaches it -- a rule says where SPENDING goes*.  Ruling **R-GI**
made that true and **R-HT(a)** amended R-GI, giving the answer set a fifth
member that says what a DEPOSIT from a signature IS.  What the rule supplies is
a CLASSIFICATION and not a destination -- the row is still filed against
nothing -- so the tick-not-a-select argument above survives the amendment
whole.

**The ROW is the one :func:`~._variance.mint` already writes**, through the
shared :func:`~._uncategorized.mint_uncategorized`.  **Uncategorized unless a
standing rule says otherwise** (**R-HT(a)**, plan step
``bank_import:X-gj-2a``): with no rule the ledger books it to the per-owner
Uncategorized fallback and the owner categorises it whenever they know what it
was, because the app does not know what a `$0.15` dividend belongs under and
inventing an answer is the misfiling ruling **R-FN** refused one door over.
Where the owner HAS said, that is not an invention -- it is their answer, and
writing the row uncategorized would discard it.

**On a CREDIT CARD this door takes cash back and nothing else by default**
(task#5052, ruling#5048).  Money coming in on a card is a
payment, a refund or cash back: the first is the transfer that paid the card,
the second goes back into the envelope it was spent from, and only the third is
this door's -- a credit ON THE CARD, lowering what it owes (design
``docs/design/credit_card_from_scratch.md`` 3.7).  A deposit the owner's own
rule names an income category for is recorded on any account, because then they
have said what it is.

**Cash back is a REDEMPTION, an entry under the card's one Cash back item**
(step#1038, ruling#5568), never a one-off of its own and never income: the
item is a spending item whose entries are money back (ruling#5812), and it is
how every reader knows an entry redeemed the card's rewards, by its
definition's id rather than by a name (:mod:`app.services.card_cash_back`).
So a line the card's statement calls cash back
(:meth:`~._bars.CreationBars.redeems_cash_back`) is recorded as a refund is,
a purchase below zero carrying the bank's day, under the item
(:func:`_redeemed`).  No answer the owner gave decides that or what it is
filed under: the item's own category does.  A deposit a rule names an income
category for, from any other merchant, is not a redemption and stays the
one-off it was.

**Cash back the card TOOK BACK is this door's too, the one line of money going
out it takes** (task#5679, finding#5659).  It undoes a redemption: the card
owes that much more and its cash back holds that much more.  So it is the same
entry under the same item, above zero, by the same writer, and nothing here
asks its direction but the words that name it.  As a purchase it would count a
reward taken back as spending and earn cash back on it.

**What it deliberately does NOT do.**  It does not touch the PARKED lines
(ruling **R-GJ**): those are outflows whose money the budget already holds in
another shape, so recording them is the `$7,412.94` double count that ruling
closed.  Their disposition is a group match, and where no group exists the
badge stays non-zero because the books really are missing that money -- which
is the card arc's to dissolve (**N-337**, ``credit_card:CC3b``).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import.  It MUTATES and does NOT commit -- the
route owns the unit of work.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.models.statement_import import BankStatementLine
from app.services.card_cash_back import Redemption, place_redemption
from app.services.pay_calendar import DerivedPeriod
from app.services.scenario_resolver import require_baseline_scenario
from app.services.settle_day import SettleDay
from app.services.stated_figure import StatedFigure
from app.services.status_seam import reject_future_settle_day
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_INCOME_RECORDED,
    log_event,
)

from ._accept import MatchContent, record_match
from ._adding import AddPass
from ._bars import MerchantAnswers, reject_barred_line
from ._candidates import MatchedSubjects, matched_subjects
from ._creations import (
    CreatedSubject,
    FiledUnder,
    IncomeCreation,
    RecordedIncome,
    created_with_its_row,
)
from ._offers import merchant_label
from ._placement import inflow_placement_for
from ._rules import LinePipeline, is_inflow
from ._resolve import load_lines
from ._scope import ReviewScope
from ._subjects import CandidateRow
from ._uncategorized import MovementToRecord, mint_uncategorized
from ._valuation import purchase_candidate

_logger = logging.getLogger(__name__)


#: Why an OUTFLOW is not this door's.  A constant beside its sibling because
#: the two are one refusal worded two ways, and a reader comparing them has to
#: be able to see both without leaving the arm that chooses between them.
_NOT_ARRIVING = (
    "Only money ARRIVING in the account can be recorded this way, and that "
    "line is money going out.  Record it as a purchase, or match it to the "
    "row it belongs to.  Nothing was changed."
)

#: Why a merchant credit is not this door's (ruling **R-II**): the owner has
#: said where the merchant's spending goes, or the line is on a card and its
#: statement does not call it cash back (ruling#5048).
_IS_A_REFUND = (
    "Money coming back from this merchant is a REFUND against the budget line "
    "it was spent from rather than income.  Record it there instead.  "
    "Nothing was changed."
)


def _load_line(
    creation: IncomeCreation,
    matched: MatchedSubjects,
    scope: ReviewScope,
    answers: MerchantAnswers,
) -> BankStatementLine:
    """Return the submitted line, refusing one this door may not record.

    **The account scope and the already-matched refusal are
    :func:`~._resolve.load_lines`'**, not restated here, for the reason
    :func:`~._create._load_line` gives: *is this line on this account, and has
    something already claimed it* has to be ONE answer, or it is two places for
    a refusal to stop firing.

    The second refusal IS this door's own, and it is the exact mirror of the
    one :mod:`._create` applies: this door takes the lines
    :func:`~._bars.line_pipeline` routes to :attr:`~._rules.LinePipeline.
    INCOME` and no others, a card's cash back in both directions among them.
    **Every line the schema allows is exactly one
    door's by this test**, though a bar may then refuse it there -- a payment
    to this card is refused by both.  The two lists the screen builds are that
    same partition (:func:`~._leftovers._by_pipeline`).

    **ONE refusal asking the dispatcher, worded by what the line is** (plan step
    ``bank_import:X-gj-2b``, after that step's own adversarial review).  It was
    TWO: a sign test here and a ``pipeline_for`` test further down
    :func:`record_income_from_line`.  Their fail sets were nested rather than
    disjoint -- an outflow routes to ``PURCHASE``, so the lower one refused
    every line this one did -- and the lower one's sentence was FALSE about the
    class only it would have seen, telling the owner of an ordinary debit that
    they had *said where this merchant's spending goes*.  Two guards for one
    fact is what :meth:`~._bars.CreationBars.bar_for` records having had to
    delete; the surviving one is the dispatcher's, because that is where the
    partition is decided.

    **What follows it chooses the SENTENCE and not the decision.**  Which arm
    refused is not recoverable from a :class:`~._rules.LinePipeline` -- all
    come back ``PURCHASE`` -- and the sentences are not interchangeable: money
    leaving, money the purchase door would refuse too (its own bar's sentence,
    which for a payment to this card says to match its transfer), and a refund
    that door records.  :func:`~._rules.is_inflow` and
    :func:`~._bars.reject_barred_line` are the statements the routing and the
    purchase door themselves decide by, so nothing is re-derived.

    **Refusing HERE moves it above the day refusals, and that ordering is
    deliberate.**  Whether this door owns the line at all precedes whether the
    day it names is one the books can take, and it is the order
    :func:`~._create._load_line` already keeps.

    Args:
        creation: What the owner submitted.
        matched: What this account's matches have already claimed, as of this
            act.
        scope: The pass, which is the ONE statement of which account's lines
            may be reached.
        answers: What the owner has said about this account's merchants and
            what its sources say of them (:class:`~._bars.MerchantAnswers`),
            which is what decides whether an INFLOW is a refund the PURCHASE
            door owns -- see the refusal below.

    Returns:
        The line.

    Raises:
        ValidationError: On any of the three.
    """
    line = load_lines(
        scope.account_id, frozenset({creation.line_id}), matched,
        for_write=True,
    )[0]
    if answers.pipeline_of(line) is LinePipeline.INCOME:
        return line
    if not is_inflow(line.amount):
        raise ValidationError(_NOT_ARRIVING)
    reject_barred_line(line, answers.bars)
    raise ValidationError(_IS_A_REFUND)


def _observed(line: BankStatementLine) -> SettleDay:
    """Return *line*'s posting day as a day a bank statement SHOWED.

    One construction for the two things that need it -- the refusal that runs
    before the write, and the day the row settles on -- because a refusal
    tested against one value and a write performed with another is two answers
    to one question.  :mod:`._create` states the same helper for the same
    reason.

    Args:
        line: The bank line being recorded.

    Returns:
        A :class:`~app.services.settle_day.SettleDay` over ``posted_on`` on the
        ``observed`` basis (plan step ``balance:X-az``): the bank line IS why
        this money is recorded, so its posting day is a day a statement showed rather
        than a bound or a day the owner typed.
    """
    return SettleDay(
        day=line.posted_on, basis=SettledDayBasisEnum.OBSERVED,
    )


@dataclass(frozen=True)
class _Recorded:
    """What one arm of :func:`record_income_from_line` wrote, for its one match.

    Attributes:
        candidate: What the bank line IS, which the match names: the deposit's
            row, or the redemption's entry.
        created: Every row the arm brought into existence, which an undo takes
            back.
        transaction_id: The row holding the money
            (:attr:`~._creations.RecordedIncome.transaction_id`).
        cash_back_item: The name of the item a redemption, or one taken back,
            is recorded under; ``None`` for a deposit.
    """

    candidate: CandidateRow
    created: "tuple[CreatedSubject, ...]"
    transaction_id: int
    cash_back_item: "str | None" = None


def _redeemed(
    line: BankStatementLine, amount: Decimal, period: DerivedPeriod,
    scope: ReviewScope,
) -> _Recorded:
    """Record *line* as a redemption under its card's Cash back item.

    The redemption arm of :func:`record_income_from_line` (step#1038,
    ruling#5568, ruling#5812): an entry below zero under the item, as a refund
    is under its envelope, or above zero where the card took cash back back
    (task#5679), born carrying the day the statement showed it.  **It
    counts from the day it POSTED**, whatever day the line says it was made:
    the card credited it then, and a statement holds what posted by its close.

    Args:
        line: The cash-back line, already proved this door's.
        amount: Its figure, as the door read it off the line: positive for a
            redemption, below zero for one taken back.
        period: The paycheck holding its posting day.
        scope: The pass: whose card, and whose baseline scenario.

    Returns:
        The :class:`_Recorded`, its item's name read off the definition of the
        row the entry is under.
    """
    placed = place_redemption(
        db.session.get(Account, scope.account_id), period,
        Redemption(
            on=line.posted_on,
            paid_out=StatedFigure(
                amount=amount, source=MovementFigureSourceEnum.OBSERVED,
            ),
            # The merchant's own name, for the reason a purchase takes it
            # (:func:`~._create.create_purchase_from_line`), and bounded as
            # that one is.
            description=merchant_label(
                line.merchant_name, line.description,
            )[:200],
            posted=_observed(line),
        ),
        scenario_id=require_baseline_scenario(scope.owner_id).id,
    )
    candidate = purchase_candidate(placed.entry, scope.calendar)
    return _Recorded(
        candidate=candidate,
        created=created_with_its_row(candidate, placed.row, placed.row_placed),
        transaction_id=placed.row.id,
        cash_back_item=placed.row.template.name,
    )


def _deposited(movement: MovementToRecord, scope: ReviewScope) -> _Recorded:
    """Record a deposit as what it is: a row of its own, settled on its day.

    **Created AND named**, which is the purchase's asymmetry without its
    exception: this row is what the bank line IS, and this act is the only
    reason it exists, so an undo takes it back whole.  There is no container
    beside it to leave out.

    Args:
        movement: What the row records, as the door resolved it.
        scope: The pass.

    Returns:
        The :class:`_Recorded`.
    """
    candidate = mint_uncategorized(movement, scope)
    return _Recorded(
        candidate=candidate, created=(CreatedSubject.of(candidate),),
        transaction_id=candidate.row_id,
    )


def _category_name(candidate: CandidateRow) -> "str | None":
    """Return the display name of the category *candidate* is filed under.

    Read off the row an arm has just written, for the receipt (task#5678), so
    what the receipt says is what the books hold: a rule's category for a
    deposit, the Cash back item's for a redemption.

    Args:
        candidate: The deposit's row, or the redemption's entry, whose
            category is its row's
            (:attr:`~._subjects.CandidateRow.category_id`).

    Returns:
        The name, or ``None`` for a row filed under no category.
    """
    if candidate.category_id is None:
        return None
    return db.session.get(Category, candidate.category_id).display_name


def record_income_from_line(
    creation: IncomeCreation, adds: AddPass,
) -> RecordedIncome:
    """Record one bank line of money coming in, and match the line to it.

    A deposit becomes an income row of its own (:func:`_deposited`); a card's
    cash back, or cash back it took back, an entry under its Cash back item
    (:func:`_redeemed`).

    The whole act, in the order its refusals have to happen: the line is
    checked, the paycheck that holds it is resolved -- which can refuse -- what
    the owner was shown is checked against what the books hold now
    (:meth:`~._adding.AddPass.reject_unreviewed`), and only then is anything
    written.  The match goes through
    :func:`~._accept.record_match`, so the correspondence is written by the
    same function that writes every other one, with ruling **R-FT**'s table,
    ruling **R-FV**'s identity-only rule and every guard those carry.

    **The row is placed by the POSTING day**, and that is the residual's rule
    rather than the purchase's.  A purchase has a budget clock of its own -- the
    day it was made -- and this row has none: it IS the movement, so the day the
    bank credited the account is the only day it has.  ``transaction_on`` is
    read for nothing here, which is why it is not read.

    **It records the row it just built rather than asking a door to find it**,
    which is plan step ``bank_import:X-f6a-3c-2``'s rule: a row created inside
    a pass cannot be in an offer set derived before that pass, so proving it
    offerable would refuse every line this door records.

    Does NOT commit -- the caller owns the session boundary.

    Args:
        creation: What the owner submitted: one line, and what their page
            showed them for it.  **There is no destination and no figure**: a
            deposit has no container to choose between and a redemption's is
            its card's one item, and the amount and
            the day are read from the recorded LINE inside this transaction, so
            a stale page cannot commit a number the bank did not state.
        adds: What every ADD in this pass reads (:class:`~._adding.AddPass`),
            shared with the purchase door.  Its merchant answers decide whether
            the line is this door's own and what the deposit is filed under.

            **The DOOR derives it, and that is the whole of ruling R-HT(a)'s
            consent story** (plan step ``bank_import:X-gj-2a``, corrected by
            adversarial code review 2026-08-31).  A first version carried the
            category on the :class:`~._creations.IncomeCreation` instead, set
            only by :meth:`~._placement.InflowPlacement.creation_for` -- which
            is reachable from the import-time rule pass and from nowhere else.
            So the Reconcile card said *Add as Interest income*, the owner
            pressed OK, and the row was written UNCATEGORIZED: the automatic
            door and the press were two answers to *what is this deposit*, on
            the door that moves money.  Deriving here makes them one answer
            because it is one derivation, which is what that field's own
            docstring had claimed and nothing performed.

    Returns:
        The :class:`~._creations.RecordedIncome`.

    Raises:
        ValidationError: On any of this door's refusals, the settle day's,
            the period resolution's or the answer check's -- all of which fire
            BEFORE anything is
            written.  A 400: every one is reachable by an ordinary owner
            working from a stale page.
    """
    # ONE read of what this account's matches have claimed, for this act: the
    # line refusal narrows with it.
    scope, answers = adds.scope, adds.review.answers
    matched = matched_subjects(scope.account_id)
    line = _load_line(creation, matched, scope, answers)
    amount = Decimal(str(line.amount))
    # **A redemption whatever was answered** (step#1038): no stored answer is
    # read for one, so none can file it elsewhere.
    redeems = answers.bars.redeems_cash_back(line.merchant_id)
    what = "this cash back" if redeems else "this deposit"
    # **EVERY refusal this act owes fires BEFORE anything is written**, and
    # the second one is here because an adversarial review 2026-08-27 measured
    # it firing AFTER: ``mint_uncategorized`` writes and settles, and the
    # settle verb is what refuses a day that has not happened yet, so a
    # future-dated line left a settled row behind for the batch's SAVEPOINT to
    # take back -- a dependency :mod:`._accept` explicitly declines, and one
    # this door's only other caller (a direct ``__init__`` import) does not
    # have at all.
    #
    # It is the status seam's OWN refusal, called early rather than restated:
    # :func:`~app.services.status_seam.reject_future_settle_day` is the rule,
    # and :func:`~app.services.status_seam.day_is_in_the_future` is the same
    # predicate the screen asks so it renders no tick for such a line.
    reject_future_settle_day(_observed(line))
    # **The other end of the same clock** (plan step **balance:X-f3c-2b-2b**,
    # finding **N-383**): the refusal above bounds the line at TODAY, and this
    # one bounds it at the day the account's books open.  ``mint_uncategorized``
    # writes and settles, and the settle verb refuses the day only after the
    # row exists -- which is the ordering this comment's neighbour above
    # exists because of, one bound over.
    scope.reject_line_before_books_open(line.posted_on, what)
    # **The REFUSALS stay above the READ, and that ordering is the merge's own
    # decision** (``balance:X-f3c-2b-2b`` into ``bank_import:X-gj-2a``,
    # 2026-08-31).  Resolving a refusal BELOW the derivation it guards still
    # refuses, so every case asserting a ``ValidationError`` stays green -- and
    # what leaks is the work done in between.  Nothing here writes, so this
    # particular order is not load-bearing TODAY; it is written this way
    # because the paragraph above states the rule as *every refusal this act
    # owes fires before anything is written*, and a derivation that later grew
    # a write would inherit the wrong side of it.
    placement = (
        None if redeems
        else inflow_placement_for(line.merchant_id, answers.view)
    )
    # What the owner SAID a deposit is, for the WRITE alone.  The receipt and
    # the log read the row that was written (``wrote.candidate``), so neither
    # can say anything of it but what it holds.
    filed_under = (
        placement.category_id
        if placement is not None and placement.records else None
    )
    # A line posted past the last SAVED pay period is not split off by the
    # review screen's own bounds, so this refusal is live rather than
    # theoretical.
    period = scope.period_holding(line.posted_on, what)
    # The purchase door asks its line the same, on the same terms: the owner
    # has answered for every row this deposit could be, as the row now stands
    # (ruling#5150).
    adds.reject_unreviewed(creation, line)
    wrote = _redeemed(line, amount, period, scope) if redeems else _deposited(
        MovementToRecord(
            # What the BANK NAMES the merchant, not the whole line, for the
            # reason a recorded purchase takes the same label: the app's own
            # rows are called "Dividend Earned", and a row named ``POINT OF
            # SALE CREDIT L340 DATE 04-15 AMAZON MKTPLA...`` would be the only
            # one on the grid nobody can read.  The bank's full wording is not
            # lost -- it stays on the statement line, which the match this door
            # records ties to this row.  ``merchant_label`` is TOTAL: it falls
            # back to the description for a source that names no merchant.
            name=merchant_label(line.merchant_name, line.description),
            signed_amount=amount,
            period=period,
            posts_on=line.posted_on,
            # **What the owner SAID this money is, or nothing** (**R-HT(a)**).
            # It is not read from the wire: the Reconcile card renders no
            # category picker, so it is resolved from the stored rule HERE, and
            # the automatic door and the owner's own OK reach one answer rather
            # than two.  A placement that does not RECORD -- no rule, *ask me
            # every time*, a spending answer whose refund arm is
            # ``bank_import:X-gj-2b``'s, or an ARCHIVED category -- names no
            # category, and the row is the uncategorized one this door has
            # always written.
            category_id=filed_under,
        ),
        scope,
    )
    accepted = record_match(
        scope,
        MatchContent(
            lines=[line], rows=[wrote.candidate], created=wrote.created,
        ),
        # **A rule CAN reach this door since plan step
        # ``bank_import:X-gj-2a``** (ruling **R-HT(a)**), where it was a
        # literal ``False`` on ruling **bank_import:R-GW**'s ground that a
        # merchant answer only ever said where SPENDING goes.  R-HT(a) gave the
        # answer set a fifth member that says what a DEPOSIT is, so the flag is
        # now the caller's to state and this door records what it is told
        # rather than asserting what it assumed.
        filed_at_import=adds.filed_at_import,
    )
    recorded = RecordedIncome(
        transaction_id=wrote.transaction_id,
        match_id=accepted.match_id,
        label=wrote.candidate.label,
        # **From the CANDIDATE, not from a second copy of the arithmetic.**
        # The writer stored the figure and the candidate carries what it
        # is worth, so reading it back is the one place it is stated -- a
        # receipt that recomputed it could report a figure the database does
        # not hold.
        amount=wrote.candidate.cash_amount,
        posts_on=line.posted_on,
        pay_period_id=period.period_id,
        filed_under=FiledUnder(
            category=_category_name(wrote.candidate),
            cash_back_item=wrote.cash_back_item,
        ),
    )
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_INCOME_RECORDED, BUSINESS,
        "A bank statement line of money coming in, or of a card's cash back, "
        "was recorded.",
        user_id=scope.owner_id,
        account_id=scope.account_id,
        line_id=line.id,
        transaction_id=recorded.transaction_id,
        match_id=recorded.match_id,
        amount=str(recorded.amount),
        # **WHICH category, or none**, so the log tells the two cases apart --
        # a rule-filed deposit and a hand-ticked one write different rows and
        # an event that named neither could not say which had happened.  Read
        # off the row, so a redemption names its item's category, which no
        # answer of the owner's states; the event says it is one besides.
        category_id=wrote.candidate.category_id,
        redeems_cash_back=redeems,
        posts_on=recorded.posts_on.isoformat(),
        pay_period_id=recorded.pay_period_id,
    )
    return recorded
