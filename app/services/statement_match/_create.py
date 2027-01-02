"""The door that turns a bank line the app has no row for INTO a purchase.

Ruling **R-FS**'s third shape, plan step ``bank_import:X-f6a-3b``.  **It MOVES
MONEY**: a line recorded here becomes a cash movement the app did not have,
dated the day the bank posted it.

**The card-swipe lines an envelope aggregates have no counterpart to match**,
because the app records a period's groceries as one envelope and the bank
records every swipe.  Measured on the developer's own 2026-08-16 statement
against a 2026-08-18 production clone: after every proposal the matcher offers,
**91 unmatched outflows** remain -- 74 of them card swipes worth `$3,383.49`,
the case R-FS names -- and they are not the same money at a different grain: in
period 9 the app holds 8 debit purchases, the matcher pairs ALL 8, and the bank
then shows 12 more the app has nothing for.  Over the assertion span the app's
own records state `+$3,000.46` of movement where the bank states `+$558.28`.

**Every bank line becomes a PURCHASE, but for one filed under a bill's name.**  A purchase
is the app's record of one payment; a transaction is a budget line that reserves.  So the only
question the owner answers is which budget line CONTAINS it, and there are exactly two answers:

* an existing envelope, from the set :func:`~._destinations.destinations_for` offers;
* a NEW envelope this door creates in the line's own pay period, named from
  what the bank called it.

**The second arm always creates an ENVELOPE rather than a plain row**, so an
unbudgeted expense gets a container that can take later purchases too, and so
the app's shape does not depend on whether a category happened to be budgeted.

**One name is one item** (ruling#6571, step#6532), so a new envelope called by a bill's name is
that bill's row, and a bill holds no purchases.  The line is then a plan of its own in that row,
planned at nothing and paid by the line (:func:`_paid_by_the_line`), and the bill is not touched.

**Nothing here decides which** (ruling **R-FP**): the owner picks, and the
picking is what makes this a review rather than an import that rewrites a
budget.

**...and since plan step ``bank_import:X-ge`` the owner may have picked
EARLIER** (ruling **R-GH**).  A standing merchant
rule is the owner saying where that merchant's money goes, so an import may
open this door for a NEW swipe line without a second act.  Nothing about the
purchase changes: the destination is resolved from the same offer set, the
figure and both days come from the same recorded line, and the act records
WHICH consent it had (``filed_at_import``) so an owner reading the receipt can
tell the two apart and undo either.

**...but some lines have no answer at all, and this door refuses them** (ruling
**R-GJ**, plan step ``bank_import:X-ga``).  A merchant the owner has answered
*never a purchase* for, and one a SOURCE files as a payment to a credit card
that they have not answered for, are BARRED: no destination makes such a line
legal, because the money it moved is already in the budget in another shape.
The screen renders no create control for one, on EITHER of the two lists the
pass files a barred line in (:attr:`~._reads.ReviewSet.parked` and
``add_shut``, split at plan step ``bank_import:X-gj-4c``), and
:func:`~._bars.reject_barred_line` refuses it at this door, which is the half a
crafted body or a stale page reaches.  **This door is blind to which list**,
because it reads :meth:`~._bars.CreationBars.bar_for` rather than the screen's
partition -- so the split moved no refusal.  Measured on the developer's own
dev database: nine Capital One ACH payments became `$7,412.94` of purchases in
eight new envelopes, beside 22 ``CC Payback`` rows RECORDING `$6,286.46` of the
same card's spending, in one pass, past a warning paragraph.  Closing this door
repaired nothing behind it: removing what it had made was
``bank_import:X-gb``'s.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import.  It MUTATES and does NOT commit -- the
route owns the unit of work.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from app.services.account_projection import is_revolving
from app.services.cash_ledger import movement_figure_for
from app.services.money_moved import Share, payments_of
from app.services.money_writer import Made
from app.services.settle_day import SettleDay
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_LINE_RECORDED,
    log_event,
)

from ._accept import MatchContent, record_match
from ._adding import AddPass
from ._bars import MerchantAnswers, reject_barred_line
from ._container import (
    MintedEnvelopes,
    close_container,
    reject_ambiguous_destination,
    reject_incomplete_new_envelope,
    resolve_destination,
    ActReads,
)
from ._resolve import load_line
from ._creations import (
    CreatedPurchase,
    PurchaseCreation,
    created_with_its_row,
)
from ._offers import as_bank_line, merchant_label
from ._outcome import FiledMerchant
from ._naming import name_the_filed_definition
from ._rules import LinePipeline
from ._sign import is_inflow
from ._scope import ReviewScope, reject_impossible_days
from ._valuation import recorded_row

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar

_logger = logging.getLogger(__name__)


def _load_line(
    line_id: int, scope: ReviewScope, answers: MerchantAnswers,
) -> BankStatementLine:
    """Return the submitted line, refusing one this door may not record.

    **The account scope and the already-matched refusal are
    :func:`~._resolve.load_line`'s, not restated here** (plan step
    ``bank_import:X-f6a-3c-2``).  This door records a match like every other,
    so *is this line on this account, and has something already claimed it* has
    to be ONE answer; it carried a second copy of both while that function was
    private, which is two places for a refusal to stop firing.  The
    already-matched half matters here for the same reason it does there:
    ``uq_statement_matches_bank_line`` refuses the second act anyway, but it
    arrives as an ``IntegrityError`` after a purchase has been created, which
    reaches the user as "Something went wrong" and logs a traceback for an
    ordinary stale page.

    The third refusal IS this door's own, because it is about what THIS DOOR
    builds rather than about matching: the line must be one
    :func:`~._bars.line_pipeline` routes to
    :attr:`~._rules.LinePipeline.PURCHASE`.

    **It was *the line must be money LEAVING*, and neither half of that is the
    rule any more** (ruling **bank_import:R-II**, plan step
    ``bank_import:X-gj-2b``).  The REASON was the schema -- *a purchase is an
    expense, so a deposit or a
    refund cannot become one* -- and it asks only that a purchase is not nothing
    now, so a refund IS a purchase the table can hold: a negative one, against the
    envelope its merchant rule names.  The TEST was the sign, and plan step
    ``bank_import:X-gj-2b-2`` built the act that files such a line, so the sign
    no longer decides: an inflow whose merchant carries a container answer is a
    refund this door owns, and on a bank account every other inflow is
    :func:`~._income.record_income_from_line`'s.  Asking the dispatcher is what
    keeps this refusal and the screen's own partition one answer.

    **What is still refused on a bank account, and why it is not a guess** --
    an inflow the owner has said NOTHING about.  Filing one against a budget
    line would name a container they never gave, which is what ruling **R-HX**
    refused.  16 of the developer's own unexplained lines are inflows, so this
    is the ordinary shape rather than a crafted request.  **On a credit card
    such a line IS this door's** (task#5052, ruling#5048): it is
    a refund, and the envelope it goes back to is the one the owner picked on
    the card, so nothing is guessed.  The card's cash back is the income
    door's, and a payment to the card is refused by its bar.

    **What it SENDS the owner to changed at ruling bank_import:R-GW**, and the sentence
    with it.  It used to say *match it to the row it belongs to instead*,
    which was the only other act there was -- and for an inflow no row
    explains, it was advice to do something impossible: eight of the
    developer's own deposits are smaller than the smallest row the match form
    offers.  :func:`~._income.record_income_from_line` is the other half now,
    so the refusal names both and the two doors are total over the lines the
    schema allows (``ck_bank_statement_lines_amount_real_nonzero``).

    Args:
        line_id: The bank line submitted.
        scope: The pass, which is the ONE statement of which account's lines
            may be reached.
        answers: What the owner has said about this account's merchants
            (:class:`~._bars.MerchantAnswers`), which is what decides whether
            an INFLOW is a refund this door may file -- see the refusal below.

    Returns:
        The line.

    Raises:
        ValidationError: On any of the three.
    """
    line = load_line(scope.account_id, line_id, for_write=True)
    # **An inflow is a purchase only where the owner's own rule claims it**
    # (plan step ``bank_import:X-gj-2b-2``, ruling **R-HT(a)**).  A merchant
    # credit from a merchant whose SPENDING the owner has placed is a refund
    # back into that same container; a deposit nobody has claimed is not, and
    # filing one against a budget line would be the guess ruling **R-HX**
    # refused.  Asked through :func:`~._bars.line_pipeline`, which is the SAME
    # function :func:`~._leftovers.leftovers` routes by -- so this door refuses
    # exactly the lines the screen renders no create control for, and the two
    # cannot come to disagree.
    # On a CARD the owner's pick on this line is claim enough for a refund, and
    # what is turned away here is its cash back (task#5052), whichever way it
    # went: its own sentence, because one taken back is not money coming in
    # (task#5679).
    if answers.pipeline_of(line) is not LinePipeline.PURCHASE:
        if answers.bars.redeems_cash_back(line.merchant_id):
            raise ValidationError(
                "This card's statement calls that line cash back, so it is "
                "not a refund or a purchase: it is recorded under the card's "
                "Cash back item. Nothing was changed."
            )
        raise ValidationError(
            "That line is money coming IN, and you have not said where this "
            "merchant's spending goes -- so it is not a refund this app can "
            "file. Record it as income, or match it to the item it belongs to, "
            "instead. Nothing was changed."
        )
    return line


def line_to_add(
    line_id: int, adds: AddPass, subject: str,
) -> BankStatementLine:
    """Return a bank line that may be added as money spent, refusing every other.

    What is refused of the LINE, whatever it is added to, for the two doors that add
    one: a purchase (:func:`create_purchase_from_line`) and another charge of a bill
    (:func:`~._bill_charge.add_charge_to_bill`, step#8039).  A line no purchase may be
    made of is no charge of a bill either.

    Args:
        line_id: The bank line submitted.
        adds: What every ADD in this pass reads.
        subject: What is being recorded, as the owner would name it: "this purchase".

    Returns:
        The line, locked.

    Raises:
        ValidationError: On any of the refusals.
    """
    scope, answers = adds.scope, adds.review.answers
    line = _load_line(line_id, scope, answers)
    # **Before anything is staged**, and before the destination is even looked
    # at: for a barred line there is no destination that would make it legal,
    # so resolving one first would answer a request that may not be made with a
    # sentence about the answer it gave (ruling **R-GJ**).
    reject_barred_line(line, answers.bars)
    # **Before the destination is resolved and before anything is staged**
    # (plan step **balance:X-f3c-2b-2b**, finding **N-383**).  A line the
    # account's books cannot hold is money already inside its opening equity,
    # so there is no destination that would make recording it legal -- the
    # same reason the bar above runs where it does.  ``create_entry``'s settle
    # verb refuses the day too, and refuses it AFTER ``resolve_destination``
    # may have minted an envelope for a purchase that will never exist; this
    # module's own promise is that every refusal fires before anything is
    # written (:func:`~._income.record_income_from_line`), and the savepoint
    # that would have covered it is the batch's rather than this door's.
    scope.reject_line_before_books_open(line.posted_on, subject)
    # An archived account takes no new purchase, whichever envelope it would go in.
    scope.reject_add_on_an_archived_account()
    # **The third refusal that has to fire here for the same reason** (plan
    # step ``bank_import:X-gm``, finding **N-325**).  A line the bank dates
    # MADE after it POSTED can become no purchase at all: ``create_entry``
    # refuses the resulting pair through
    # ``entry_service._reject_settled_before_purchase`` -- and refuses it
    # AFTER ``resolve_destination`` may have minted an envelope, which is
    # exactly what the comment above says this module does not do.  The screen
    # withholds the ADD control on the same sentence
    # (:func:`~._leftovers._add_refusal`), so a stale page and a crafted body
    # are answered in the same words.  **The BankLine is built rather than the
    # comparison re-spelled**: the predicate is
    # :attr:`~._offers.BankLine.states_impossible_days` and this door asks it
    # through the view model the page reads.
    reject_impossible_days(as_bank_line(line))
    return line


def observed_day(line: BankStatementLine) -> SettleDay:
    """Return *line*'s posting day as a day a bank statement SHOWED.

    One statement of the basis an ADD writes, for the places that write it --
    the purchase born from the line, the envelope made for it
    (:func:`~._container.close_container`), and the payment added to a bill
    (:mod:`._bill_charge`) -- because a second spelling of
    "what kind of day is a bank line's posting day" is the shape finding
    **N-332** is about one tier down.

    Args:
        line: The bank line being recorded.

    Returns:
        A :class:`~app.services.settle_day.SettleDay` over ``line.posted_on`` on
        the ``observed`` basis.
    """
    return SettleDay(
        day=line.posted_on, basis=SettledDayBasisEnum.OBSERVED,
    )


def _born_purchase(
    line: BankStatementLine,
    envelope: Transaction,
    made_on: date,
    observed: SettleDay,
    scope: ReviewScope,
) -> Share:
    """Create the purchase this bank line IS, carrying BOTH of its days.

    Ruling **R-FW**.  Recording them in one ``create_entry`` call rather than
    creating and then updating is what keeps a purchase the bank has already
    taken from existing, even briefly, as an outstanding one -- and it is why
    the match this door records afterwards moves no day: the row already
    carries the ones the bank stated.

    Args:
        line: The recorded line, already proved recordable.
        envelope: The container it goes in.
        made_on: The day the bank says it was MADE, which is the purchase's own
            budget clock (:func:`_made_on`).
        observed: The day the bank TOOK it, on the ``observed`` basis (plan step
            **X-az**) -- the bank line IS why this purchase exists, so its
            posting day is a day a statement showed rather than a bound or a day
            the owner typed.  **This is the only door that BORNS a purchase
            carrying a posting day, and the only one whose basis could never be
            anything else.**  Taken rather than built, because the container's
            own close needs the identical value and a second construction is the
            duplication :func:`observed_day` exists to remove.
        scope: The pass, which is the ONE statement of whose account this is.
            **The purchase names the STATEMENT's account whatever account its
            envelope is on** (task#5051, design
            ``docs/design/credit_card_from_scratch.md`` 3.2): the bank says
            the money moved there, so a card's swipe filed into a Checking
            envelope leaves the envelope and is owed on the card, and
            Checking's cash does not move.  **A card other than the
            envelope's own is named by the CC tick** (``on_card``, task#2930),
            the one act that puts a purchase on a card: "Paid from"
            (``account_id``) lists only the envelope's own account and the
            accounts that hold cash, never a card (ruling#3227).

    Returns:
        The purchase as recorded.
    """
    on_a_card = (
        scope.account_id != envelope.account_id
        and is_revolving(db.session.get(Account, scope.account_id))
    )
    return entry_service.create_entry(
        transaction_id=envelope.id,
        user_id=scope.owner_id,
        details=entry_service.EntryDetails(
            # **The line's own figure, in the ENVELOPE's direction**
            # (``cash_ledger.movement_figure_for``, plan step X-bi-3b): the
            # bank states an outflow as negative and a purchase under an
            # expense records what it cost, so the conversion is the sign
            # rule read the other way -- TOTAL over both directions without
            # a branch, which is why ruling **bank_import:R-II** needed no
            # new arithmetic here: an inflow of ``+28.29`` becomes a refund
            # of ``-28.29`` by the same expression.  Plan step
            # ``bank_import:X-gj-2b-2`` is what lets a refund reach this line,
            # and it needed nothing added here to file one.  It was spelled
            # ``-line.amount`` here, the expense arm alone, until X-bi-3b.
            figure=movement_figure_for(envelope, Decimal(str(line.amount))),
            # What the BANK NAMES the merchant, not the whole line
            # (:func:`~._offers.merchant_label`).  The app's own purchases are
            # named "Walmart" and "Food Lion", and a purchase called
            # ``POINT OF SALE DEBIT L340 DATE 08-13 Amazon.com*5H2RA5V...``
            # would be the only row in the entries list nobody can read.  The
            # bank's full wording is not lost: it stays on the statement line,
            # which the match this door records ties to this purchase.
            # **The LABEL, not the key** (plan step X-f6a-3d): it falls back to
            # the description for a source that names no merchant, because
            # a purchase must have a name and this door
            # calls ``create_entry`` directly.
            description=merchant_label(
                line.merchant_name, line.description,
            )[:200],
            purchased_on=made_on,
            settle_day=observed,
            account_id=None if on_a_card else scope.account_id,
            on_card=on_a_card,
            card_account_id=scope.account_id if on_a_card else None,
        ),
    )


def _paid_by_the_line(
    line: BankStatementLine, plan: Transaction, observed: SettleDay, scope: ReviewScope,
) -> Share:
    """Record the payment this bank line IS of the plan just made for it, under a bill's name.

    On the statement's account whatever account the plan is on, as a purchase is
    (:func:`_born_purchase`): a card's line under a bill of Checking's is owed on the card.

    Args:
        line: The recorded line, already proved recordable.
        plan: The plan made for it (:func:`~._container.resolve_destination`).
        observed: The day the bank took the money, or gave it back.
        scope: The pass.

    Returns:
        The payment as recorded.
    """
    transaction_service.settle_as_the_line_says(
        plan, figure=movement_figure_for(plan, Decimal(str(line.amount))),
        settle_day=observed, account_id=scope.account_id,
    )
    db.session.flush()
    (payment,) = payments_of(plan)
    return payment


def _match_content(
    entry: Share,
    line: BankStatementLine,
    envelope: Transaction,
    created: bool,
    calendar: "PayCalendar",
) -> MatchContent:
    """Return what this act ASSERTS and what it BROUGHT INTO EXISTENCE.

    **Two relations, built together because they are decided together** (plan
    step ``bank_import:X-f6f``, ruling **R-GG**), and read from ONE candidate:
    :func:`~._valuation.recorded_row` describes the purchase this act just made,
    and both the membership and the creation record are that same value rather
    than two derivations of it.

    **No residual, and it can never have one**: this door built the purchase at
    the line's own figure, so the two sides agree to the cent by construction
    and there is no difference for ruling **R-FN**'s row to record (plan step
    ``bank_import:X-f6d-4``).

    **A payment goes with its plan**, so the plan alone is said to be made, as for a deposit
    filed from its line (:func:`~._uncategorized.mint_uncategorized`).

    Args:
        entry: The purchase this act created, or the payment.
        line: The bank line it explains.
        envelope: The budget line it went into.
        created: Whether THIS act made that budget line.
        calendar: The pass's calendar, which the candidate's placement is
            read from -- the constructor takes it since plan step
            ``bank_import:X-gz``, and this door hands it the one the pass
            holds rather than loading a second.

    Returns:
        The :class:`~._accept.MatchContent`.
    """
    candidate = recorded_row(entry, calendar)
    return MatchContent(
        line=line, rows=[candidate],
        created=(
            created_with_its_row(candidate, envelope, created) if entry.is_purchase
            else (Made(transaction_id=envelope.id),)
        ),
    )


def create_purchase_from_line(
    creation: PurchaseCreation, adds: AddPass, minted: MintedEnvelopes,
) -> CreatedPurchase:
    """Record one bank line as a purchase, and match the line to it.

    The whole act, in the order its refusals have to happen: the destination
    is what it has become since the page was drawn
    (:meth:`~._adding.AddPass.aimed`), the line is checked, the merchant is
    checked against ruling **R-GJ**'s bars, what the owner was shown is
    checked against what the books hold now
    (:meth:`~._adding.AddPass.reject_unreviewed`), the destination is resolved
    against the set the screen may offer, and only then is anything staged.  The
    match itself goes through
    :func:`~._accept.record_match`, so the correspondence is written by the same
    function that writes every other one -- ruling **R-FT**'s table, ruling
    **R-FV**'s identity-only rule, and every guard those already carry.

    **It records the row it just built rather than asking a door to find it**
    (plan step ``bank_import:X-f6a-3c-2``).  It called ``accept_match`` with the
    new purchase's id until this step, which re-derived all 827 of the account's
    candidate rows to prove that id was in scope -- 3.593 s per line on the
    developer's own clone, over 91 of them, and finding **N-309**'s third payer.
    Worse, it made the act unshareable: a purchase created inside a pass cannot
    be in an offer set derived before the pass, so running a whole statement
    against one derivation refused **all 91** of these lines as "no longer
    available to match".  A door that created a row does not need to prove that
    row is offerable, so it states the candidate itself, through the same
    :func:`~._valuation.recorded_rows` the offer set is built from.

    **The purchase is BORN carrying both of its days** (ruling **R-FW**): the
    day the bank says it was made, and the day the bank took the money.
    Recording them in one ``create_entry`` call rather than creating and then
    updating is what keeps a purchase the bank has already taken from existing,
    even briefly, as an outstanding one.  It is why the match this door records
    moves no day: the row already carries the ones the bank stated.

    Does NOT commit -- the caller owns the session boundary.

    Args:
        creation: What the owner submitted: one line, one destination, and
            what their page showed them for it.
        adds: What every ADD in this pass reads (:class:`~._adding.AddPass`):
            the scope, the review as the pass's matches left it, what the owner
            has said about this account's merchants, and whether an IMPORT
            performed the act rather than a person ticking it (ruling **R-GT**).
            One value because one pass reads each once, and two of them taken
            separately could come from two instants.
        minted: What this REQUEST has already created
            (:class:`MintedEnvelopes`), so one press mints one definition
            per answer and places one row of it per pay period rather than
            one per line (finding **N-327**).  **Required rather than
            defaulted**: a default would silently mean *converge with
            nothing*, and the caller that forgot it would mint the fragments
            this parameter exists to stop.

    Returns:
        The :class:`CreatedPurchase`.

    Raises:
        ValidationError: On any of this door's refusals or a settle door's.
            A 400: every one is reachable by an ordinary owner working from a
            stale page.
    """
    reject_ambiguous_destination(creation)
    reject_incomplete_new_envelope(creation)
    submitted, creation = creation, adds.aimed(creation)
    # The destination refusal re-asks the row itself
    # (``_destinations.current_destinations``).
    scope, answers = adds.scope, adds.review.answers
    line = line_to_add(creation.line_id, adds, "this purchase")
    # The day the bank says it was MADE, by the package's one spelling
    # (:attr:`~app.utils.bank_line_days.BankDays.made_on`).  SECU states one
    # on 182 of 361 lines.
    made_on = line.days.made_on
    # ONE construction of the bank's own day for this act, for the two
    # writers that need it: the purchase is born carrying it, and the
    # container may close on it.  A second construction is the
    # duplication :func:`observed_day` exists to remove.
    observed = observed_day(line)

    # ONE period for both arms, resolved once: it is where the purchase is
    # BUDGETED, so it decides which envelopes may hold it and which period a
    # new one is created in.  Resolving it per arm is how the two came to
    # disagree.
    # **The day it was MADE decides, not the day it posted**, and the
    # difference is real at a period boundary: a swipe made on the last
    # day of one pay period and posted on the first day of the next
    # belongs to the budget of the period it was made in.
    # ``purchased_on`` is the budget clock and its container's period is
    # what the app budgets against, so placing the row by the posting day
    # would file already-spent money against the wrong paycheck -- and
    # would raise the entry list's out-of-period warning
    # (``entry_service.entry_list_view``, which asks
    # ``DerivedPeriod.covers``) on a row this door had just built.
    period = scope.period_holding(made_on, "this purchase")
    # **Asked before anything is staged** (card step#4856): the refusals above
    # say this line may not become a purchase at all, and this one says the
    # owner has not answered for it as it now stands.  It comes before
    # ``resolve_destination``, which refuses a destination the pass does not
    # offer and otherwise may write the envelope.
    # **As submitted**, both of them: the name its owner gave a new item can be a bill's,
    # whatever the item has become by now (step#8039).
    adds.reject_unreviewed(submitted, line)
    adds.reject_a_paid_bills_name(submitted, line)
    envelope, created = resolve_destination(
        creation, period,
        ActReads(
            scope=scope, minted=minted,
            placeable=frozenset(answers.view.placeable),
            posted_on=line.posted_on,
        ),
    )

    if envelope.tracks_purchases:
        entry = _born_purchase(line, envelope, made_on, observed, scope)
        close_container(creation, observed, envelope, created, entry)
    else:
        entry = _paid_by_the_line(line, envelope, observed, scope)

    # **The act's own writes are FLUSHED before its creation records are
    # read** (plan step ``bank_import:X-f6f``).  A container this door creates
    # is written TWICE -- born Projected, then closed on the bank's day -- and
    # ``version_id`` only reaches the instance when the UPDATE is emitted, so
    # reading it before the flush would record the revision this act found
    # rather than the one it left, and the undo would then report its own
    # second write as somebody else's edit.
    db.session.flush()
    accepted = record_match(
        scope,
        _match_content(entry, line, envelope, created, scope.calendar),
        # **The PASS's own answer, threaded rather than decided here** (ruling
        # **R-GT**).  This door has two entrances since plan step
        # ``bank_import:X-ge`` -- the review screen's destination select and an
        # import filing a new swipe under a stated rule -- and they build the
        # identical purchase in the identical place.  The only fact that
        # differs is who asked, which is why it arrives as an argument instead
        # of being read off anything here.
        filed_at_import=adds.filed_at_import,
    )
    # The merchant's NEW-ENVELOPE answer coming to NAME the definition filed
    # into (leaf 7b-3 of balance:X-bi-7b): a rule write in this act's own
    # transaction, which nothing here reads.  Never asked of one of the card's
    # items: an answer asking for a new envelope called "Interest" must not
    # come to name the item the owner filed this one line under.
    if creation.card_item is None:
        name_the_filed_definition(line, envelope, answers)

    recorded = CreatedPurchase(
        entry_id=entry.side.id,
        transaction_id=envelope.id,
        match_id=accepted.match_id,
        # One of the card's items is called what the owner calls the ITEM: a
        # row keeps the name it was placed under.
        envelope_label=(
            envelope.name if creation.card_item is None
            else envelope.template.name
        ),
        envelope_created=created,
        template_id=envelope.template_id,
        card_item=creation.card_item,
        # **From the ROW, not from a second copy of the arithmetic.**
        # :func:`_born_purchase` computed the figure from the line and
        # ``create_entry`` recorded it, so reading it back is the one place it is
        # stated -- and a receipt that recomputed it could report a figure the
        # database does not hold.
        amount=movement_figure_for(envelope, entry.amount),
        posts_on=line.posted_on,
        made_on=made_on,
        pay_period_id=period.period_id,
        # **The DIRECTION, stated where the line is in hand** (ruling
        # **bank_import:R-II**, plan step ``bank_import:X-gj-2b-3``).  Asked
        # through :func:`~._sign.is_inflow`, this package's one statement of
        # the bank's sign convention, so the receipt reads a fact this door
        # established rather than re-deriving a direction from the purchase's
        # own sign -- the rule ``_panel.AddAct`` states for the page.
        records_a_refund=is_inflow(line.amount),
        # **The MERCHANT, off the row this door holds locked** (plan step
        # ``bank_import:X-gx``, finding **BI-495**).  ``merchant_name`` is
        # ``None`` exactly when ``merchant_id`` is, so the pair is one fact;
        # the receipt's standing-rule offer reads it from here rather than
        # from the page's derivation, which hydrated the line before the lock.
        merchant=(
            None if line.merchant_id is None
            else FiledMerchant(
                merchant_id=line.merchant_id, name=line.merchant_name,
            )
        ),
    )
    log_event(
        _logger, logging.INFO, EVT_STATEMENT_LINE_RECORDED, BUSINESS,
        "A bank statement line was recorded as a purchase.",
        user_id=scope.owner_id,
        account_id=scope.account_id,
        line_id=line.id,
        entry_id=recorded.entry_id,
        transaction_id=recorded.transaction_id,
        match_id=recorded.match_id,
        envelope_created=created,
        card_item=(
            None if creation.card_item is None else creation.card_item.value
        ),
        amount=str(recorded.amount),
        posts_on=recorded.posts_on.isoformat(),
        made_on=recorded.made_on.isoformat(),
    )
    return recorded
