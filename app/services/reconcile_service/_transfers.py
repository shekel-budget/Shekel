"""
Shekel Budget App -- The TRANSFER arm of the outstanding set

The last of the package's three arms (see :mod:`app.services.reconcile_service`
for what an arm is): a TRANSFER's leg on the account whose balance was
asserted.  Money moving between two of the owner's own accounts still leaves
one of them, so a checking statement shows it exactly as it shows a bill -- and
until plan step X-f2-c3 the panel could not settle one.  **Replayed through
this producer over all 53 of production's Checking assertion DAYS** -- on a
throwaway clone, with each day's transfer shadows restored to the status they
held then -- **8 days would have carried an offer, 8 rows worth `$5,442.89`**:
six `$500.00` savings sweeps, one `$1,910.95` Mortgage payment and one
`$531.94` Van Loan payment, every one of them an expense leg.  That reproduces
ruling **R-FA**'s own OF-WHICH figure to the cent.

**53 DAYS, not 57**: the account carries 57 assertion ROWS over 53 distinct
days, and X-f2-c's own text records that confusing the two is how a figure in
this arc went wrong before.  At the then-LATEST assertion (2026-08-06) this arm
offered NOTHING, because every projected shadow started 2026-08-13 -- so the
panel was unchanged on production when plan step X-f2-c3 shipped.

**It offers the LEG, off ``budget.transfers``, since leaf
``balance:X-bi-6-4c-2``** (the one-place rule leaves ``X-bi-6-4a`` / ``6-4b``
followed: a reader reached a shadow only through a leg-shaped call in
``transfer_legs`` or ``transfer_service``, until ``X-bi-6-4d-2`` deleted the
shadows): a
:class:`~app.services.transfer_legs.TransferLeg` from
``transfer_legs.offerable_transfer_legs``, keyed by
``transfer_legs.cell_key`` -- ``(transfer id, account id)``, ruling
**R-BAL87** -- priced at its transfer's answer from
``transaction_service.settle_amounts_by_key`` (**ruling#1983**: a leg
is offered at its parent's answer) and cleared
through the leg-shaped door ``transfer_service.record_leg_clearing``, and
ticked under its own form fields (ruling **R-BAL145**, :class:`~._offers.TickForm`).
Until then it offered the transfer's SHADOW row on this account, keyed by the
shadow's id in one map with the transaction arm's rows, which only the
table's partition on ``transfer_id`` kept from colliding.  So this arm reached
no shadow itself; the two doors did, through the interval, until plan step
``balance:X-bi-6-4d-2`` re-bodied them onto the transfer and its sides' records
and ``X-bi-6-4d-2`` deleted the shadows.  **What can move on screen**, all of it
declared: a transfer's block is headed by its leg's label, composed from the
endpoints' CURRENT names, where it printed the shadow's stored copy (leaf
``X-bi-6-1``'s same change on the grid) -- 0 of 354 shadows disagreed on the
2026-09-24 production dump; two same-day transfer blocks order by transfer id
where they ordered by shadow id (``_assemble._block_order``); a transfer whose
shadow pair is broken was warned about rather than offered (ruling
**R-BAL148**) until plan step ``balance:X-bi-6-4d-2`` priced a leg off its
transfer alone and ruling **R-BAL235** offered it like any other; and a
shadow drifted from its parent was offered by the parent's state
(``transfer_legs.offerable_transfer_legs``) until ``X-bi-6-4d-2`` deleted the
shadows.

**Its settle is ``transfer_service.settle_transfer``, and that is the whole
reason it is a separate arm** (ruling **R-FA**).  A transfer is ONE row since
plan step ``balance:X-bi-6-4d-2`` (ruling **R-BAL166**; it was a parent and two
shadows until then), its status is the transfer's, and every write of it goes
through ``transfer_service`` (``CLAUDE.md``, Architecture).  Ticking one here
therefore settles the leg on the OTHER account too, which is a fact about the
act rather than about any row and is why the panel prints it once under the
section heading (:attr:`~app.services.reconcile_service.OfferKind.section_note`).

**Nothing here decides what a tick BOOKS, which status the rows take, or
whether a submitted figure is a CORRECTION.**  All three are the transfer
service's.  What a tick will book is the leg's transfer's answer from
``transaction_service.settle_amounts_by_key``, the one composition the
transfer's settle books through
(**ruling#1983**), so the panel can render it; whether a figure was a
human's is the VERB's own answer, returned by the settle rather than
asked of a predicate beforehand.  The loan-payment FREEZE the step
specification names is inside both: an auto-derived loan payment books its live
payment-date figure rather than the creation-time escrow its estimate carries,
and because the panel's figure and the booked figure come from one expression
they cannot drift.

**Its bound and writer are :mod:`._rows`'**, shared with the transaction arm;
its scope is the leg loader's.  What stays here is which legs are this arm's,
what one is worth, and what a tick means.

Architecture (``CLAUDE.md``):
  - No Flask imports.  Plain data in, frozen dataclasses out.
  - All monetary arithmetic uses :class:`~decimal.Decimal`.
  - The writer mutates and does NOT commit -- the caller owns the session
    boundary.
"""

from collections.abc import Mapping
from dataclasses import replace
from functools import partial

from app.exceptions import PageOutOfDate
from app.services import (
    money_writer,
    transaction_service,
    transfer_legs,
    transfer_service,
)
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import AmountBasis, account_opening_fact
from app.services.nothing_to_pay import has_nothing_to_pay
from app.services.reconcile_service import _rows
from app.services.reconcile_service._offers import (
    NotInIt,
    OfferKind,
    OutstandingGroup,
    OutstandingTransaction,
)
from app.services.stated_figure import StatedFigure
from app.services.transfer_legs import TransferLeg
from app.services.transfer_service import (
    AnswerRefused,
    BalanceAnswer,
    BalanceQuestion,
    SideDay,
)
from app.utils.log_events import EVT_TRANSFERS_RECONCILED

#: What a save ticking a payment its owner has said is not in this balance is told.
_SAID_NOT_IN_IT = (
    "Nothing was saved: this page was out of date. You have since said that a payment "
    "you ticked is not in this balance."
)

#: How the refusal of a tick that lacks an answer ends: a save records every tick or none.
_NOTHING_SAVED = "Nothing was saved."

#: What a save ticking a payment the card's page asks about is told (step#7183).
_ASKED_ABOUT = (
    "Nothing was saved. This card's balance is lower than your records come to, and a "
    "payment you ticked could be why. Leave that payment unticked: the card's page asks "
    "about it, and how much you sent."
)


def _settle_one(
    leg: TransferLeg,
    submitted: StatedFigure | None,
    statement: _rows.Statement,
    answers: Mapping[int, transfer_service.BalanceAnswer] | None = None,
    openings: Mapping[int, tuple[BalanceAnswer, ...]] | None = None,
) -> bool:
    """Settle one leg's transfer through the service; say if a human's figure won.

    This arm's settle, named by :data:`ARM`.
    **Both legs move in this one call**: a transfer is one row whose status
    is the transfer's (plan step ``balance:X-bi-6-4d-2``, ruling
    **R-BAL166**), so the structure holds that rather than this function
    remembering it, and it is why a tick here settles the matching leg on the
    other account (the section note says so on the panel).

    The submitted figure and the leg's day are handed straight through:
    what a tick BOOKS, whether the figure is written at all, and which status
    the transfer takes are the transfer service's rules and are not restated
    here.

    **A tick on a ``$0.00`` figure is refused** either way it is posted: a
    typed one before this runs (ruling **R-CC125**), and one a leg's own price
    resolved to, ticked with its box CLEARED, by ruling **R-BAL230**, which
    refuses a stated day on a ``$0.00`` close
    (``transfer_service._status.reject_stated_day_on_a_zero_close``).

    Args:
        leg: The leg on this account, its transfer still Projected.
        submitted: The figure the panel's amount box posted, or ``None``.
        statement: The statement being reconciled; THIS leg records the money
            as having moved on :meth:`~._rows.Statement.settle_day_of` the leg.
            On a card that is the payment's own date, ``entered``, where the
            card's books hold it (**ruling#3046**; a worked-out payment's
            is the day its fold dates it): $200 dated Jan 5 and ticked on the
            Jan 20 true-up is dated Jan 5, and the card owes what it owed
            before the tick.  Elsewhere it is the statement's
            day on the ``asserted`` basis -- the owner asserted a BALANCE for
            that day, so the day bounds the movement from above rather than
            naming it (plan step **X-az**).  The leg on the other account
            borrows it, or on a card keeps the payment's own date
            (**ruling#4906**), unless it holds evidence of its own (ruling
            **R-BAL142**; it was stated for both legs until plan step
            ``balance:X-bi-6-4c-3``, like the link below never was), so a
            payment into a card is dated by its own date on checking too, and
            the settle refuses it, naming the day, where checking's books
            already hold that date (:meth:`~._rows.Statement.settle_day_of`).
            It recorded the statement's day on both accounts until task#3041,
            which put the card owing $200 more Jan 5-19 once ticked.
        answers: As :func:`arm_hearing`.  An answer is stored before the settle,
            which dates the card's side by it.  Whether one was OWED is asked after:
            only the verb says whether the figure it booked was a person's.  **A tick
            on the card's own list is itself a Yes**: its balance showed the payment.
        openings: As :func:`arm_hearing`.

    Raises:
        AnswerRefused: Nobody said whether the card's last typed balance includes a
            payment it could hold, where the page must ask
            (:attr:`~app.services.transfer_service.BalanceQuestion.decides`) or a person
            typed an amount here (**ruling#5127**, **ruling#6698**), or a Yes says no
            amount where it must (``transfer_service.amount_sent``).
        ValidationError: Nobody said whether the balance one of its accounts was opened with
            had the money, which this list's day cannot say (step#7251).
        PageOutOfDate: The answer is about another balance, or a payment ticked on the
            card's own list is one its page asks about: a tick says no amount.

    Returns:
        Whether the verb booked *submitted* as a human's correction -- the
        verb's OWN answer about what it just did, which is finding **N-231**'s
        rule (a count read off the column afterwards cannot tell a human's
        figure from a machine's).  Taking it from the act rather than from a
        predicate asked beforehand is also what stops the loan freeze being
        resolved twice for one tick.
    """
    # A pass of its own: the ticks before this one can have changed what is asked.
    ctx = BalanceContext.build(statement.owner_id)
    question = transfer_service.balance_question(leg.transfer, ctx)
    opening_answers = transfer_service.hear_what_was_left(
        transfer_service.openings_left_to_ask(leg.transfer),
        (openings or {}).get(leg.transfer.id, ()),
        ends=f"{_NOTHING_SAVED} {money_writer.which_payment(leg.transfer)}",
    )
    is_dated_here = _is_dated_here(leg, statement, opening_answers)
    answer = (answers or {}).get(leg.transfer.id)
    if leg.is_income and question is not None:
        if question.drop is not None:
            raise PageOutOfDate(_ASKED_ABOUT)
        answer = question.answer(already_in=True)
    if answer is not None:
        submitted = _what_it_books(leg, submitted, question, answer, ctx)
        transfer_service.record_balance_answer(leg.transfer, question, answer)
    unanswered = (
        answers is not None and answer is None
        and question is not None and question.already_in is None
    )
    corrected = transfer_service.settle_transfer(
        leg.transfer.id, statement.owner_id,
        submitted=submitted,
        side_days=tuple(
            shown for shown in _days_of(leg, statement, question, answer)
            if is_dated_here or shown.account_id != leg.account_id
        ),
        opening_answers=opening_answers,
    )
    if unanswered and (corrected or question.decides):
        raise AnswerRefused(question.unanswered)
    # WHICH statement showed THIS LEG (ruling **R-FL**), through the transfer
    # service, the one door onto a side's payment record (``CLAUDE.md``'s
    # transfer invariant 4).  Only this leg takes it, even though the settle
    # above moved both: the other leg is on another account, whose own
    # statement nobody read in this act.  ``money_writer.in_balance``
    # carries why that asymmetry is correct.
    if is_dated_here:
        transfer_service.record_leg_clearing(leg, statement.anchor.anchor_id)
    # And the balance of the CARD's he says had it, where the tick is on the paying
    # account's list: his own word about the other side, not this statement's.
    transfer_service.record_answer(leg.transfer, answer)
    return corrected


def _is_dated_here(
    leg: TransferLeg, statement: _rows.Statement, said: "tuple[BalanceAnswer, ...]",
) -> bool:
    """Return whether a tick on *leg* gives it this list's day, and its balance.

    **Not where he says the balance this account was opened with had the money** (step#7251):
    that is the balance it was in, and an earlier one than this.  **Nor on the list of that
    very balance**, whatever he says: Yes says it was in it, and No that it came after, so the
    list's day is not when it moved, and nothing may be dated on it.

    Args:
        leg: The leg.
        statement: The statement being reconciled.
        said: What he said of what the transfer's accounts were opened with.
    """
    opened_with = account_opening_fact(leg.account_id).balance_id
    return not any(
        answer.balance_id == opened_with
        and (answer.already_in or opened_with == statement.anchor.anchor_id)
        for answer in said
    )


def _what_it_books(
    leg: TransferLeg, submitted: StatedFigure | None,
    question: BalanceQuestion | None, answer: BalanceAnswer, ctx: BalanceContext,
) -> StatedFigure | None:
    """Return the figure a tick states: how much he says he sent, where a Yes asks it.

    Args:
        leg: The leg ticked.
        submitted: What the row's own amount box holds, filled in with what the payment
            asks now, or ``None``.
        question: What the payment raises, or ``None``.
        answer: What the owner said.
        ctx: The read pass *question* was asked in.

    Returns:
        The figure said under the Yes, else *submitted*.

    Raises:
        AnswerRefused: As ``transfer_service.amount_sent``.
    """
    typed = None
    if submitted is not None and question is not None and question.drop is not None:
        asks = transaction_service.settle_amounts_by_key([leg], ctx.amounts())
        if submitted.amount != asks[leg.cell_key]:
            typed = submitted.amount
    return transfer_service.amount_sent(question, answer, typed) or submitted


def _days_of(
    leg: TransferLeg,
    statement: _rows.Statement,
    question: BalanceQuestion | None,
    answer: BalanceAnswer | None,
) -> "tuple[SideDay, ...]":
    """Return the days a tick on *leg* states: its own account's, and rarely the card's.

    **On the card's own list** the payment's own date, and never before a balance he
    said it was not in (``transfer_service.day_after_its_balance``).  Elsewhere the
    statement's, and the card's beside it where a Yes needs one
    (``transfer_service.days_a_statement_shows``, which a matched bank line reads too).

    Args:
        leg: The leg ticked.
        statement: The statement being reconciled.
        question: What the payment raises, or ``None``.
        answer: What the owner said, or ``None``.

    Returns:
        The stated days.
    """
    day = statement.settle_day_of(leg)
    if leg.is_income:
        day = transfer_service.day_after_its_balance(leg.transfer, day)
    return transfer_service.days_a_statement_shows(
        leg.transfer, SideDay(leg.account_id, day), question, answer,
    )


def _load(
    statement: _rows.Statement, transfer_ids: "set[int] | None",
) -> "dict[int, TransferLeg]":
    """Return the legs a tick may settle, ``{transfer id: leg}``, for :data:`ARM`'s ``load``.

    Those in scope (:func:`_in_scope`) but the ones their owner said are not in this
    balance: a tick says it is, so one from a page drawn before he
    said so is refused rather than taken as his changing his mind.

    Args:
        statement: The statement being reconciled.
        transfer_ids: The writer's narrowing, or ``None`` for the reader.

    Raises:
        PageOutOfDate: One of *transfer_ids* is such a payment.
    """
    legs = _in_scope(statement, transfer_ids)
    offered = {
        leg.transfer.id: leg for leg in legs if not _is_said_not_in(statement, leg)
    }
    if transfer_ids is not None and len(offered) < len(legs):
        raise PageOutOfDate(_SAID_NOT_IN_IT)
    return offered


def _is_said_not_in(statement: _rows.Statement, leg: TransferLeg) -> bool:
    """Return whether the owner said this balance does not hold *leg*'s payment.

    Of a card's balance, or of the one an account was opened with (step#7251).
    """
    return leg.after_balance_id == statement.anchor.anchor_id


def _in_scope(
    statement: _rows.Statement, transfer_ids: "set[int] | None",
) -> "list[TransferLeg]":
    """Return every unpaid leg on this account the statement's day has reached.

    The owner's live, still-Projected transfers with a leg on this account in
    a period that could hold one
    (``transfer_legs.offerable_transfer_legs``, over
    :attr:`~._rows.Statement.offerable_period_ids` -- the scope the
    transaction arm's rows take), narrowed by the shared landing-day bound
    over each leg (:func:`~._rows.lands_on_or_before`: a leg is filed by its
    parent, and on a card is dated by its own date, ruling#3046).  Ordered by
    landing day, then transfer id.

    **The owner and the parent's soft-delete are the LOADER's clauses**, where
    they were a semi-join this arm added over its shadows: a leg whose parent
    has gone is not money this account owes, and offering one would send
    ``settle_transfer`` looking for a row it treats as absent -- a
    ``NotFoundError`` this route has no handler for, i.e. a 500 on a money
    door.

    What pricing a leg reads is the settle composition's to
    load (``transaction_service.settle_amounts_by_key``, step#4093,
    ruling#4121): the reader's one set ask loads it for every offered
    leg, and each settle the writer runs loads its own transfer's.  This
    loader applied the transfer pricing options until that step.  **The
    writer's narrowing also loads every ticked leg's
    records**, both sides of every transfer in ONE statement
    (``transfer_legs.preload_side_records``, **ruling#2136**): each
    settle reads its pair's (``transfer_legs.transfer_sides``, behind
    ``settle_transfer``), which then finds both lists loaded, where each
    settle fetched its own pair, one statement per ticked transfer.  The
    reader reads no record, so it fetches none.

    Args:
        statement: The statement being reconciled.
        transfer_ids: The writer's narrowing, or ``None`` for the reader.

    Returns:
        The legs.  One per transfer: a transfer's two endpoints differ
        (``ck_transfers_different_accounts``), so at most one of its legs is on
        this account.
    """
    legs = [
        leg for leg in transfer_legs.offerable_transfer_legs(
            statement.account_id,
            statement.owner_id,
            statement.scenario_id,
            statement.offerable_period_ids,
            transfer_ids=transfer_ids,
        )
        if _rows.lands_on_or_before(statement, leg)
    ]
    legs.sort(key=lambda leg: (
        _rows.attributed_on(statement, leg), leg.transfer.id,
    ))
    if transfer_ids is not None:
        transfer_legs.preload_side_records(leg.transfer for leg in legs)
    return legs


#: What this arm IS (:class:`app.services.reconcile_service._rows.Arm`): what it
#: loads, how a leg settles, and what it calls the act in the log.  A module
#: constant since leaf ``balance:X-bi-6-4c-2``: it was built per call while its
#: membership was a semi-join over ``budget.transfers`` needing the owner, and
#: its loader reads the owner off the statement now.
ARM = _rows.Arm(
    load=_load,
    settle=_settle_one,
    event=EVT_TRANSFERS_RECONCILED,
)


def arm_hearing(
    answers: Mapping[int, transfer_service.BalanceAnswer] | None,
    openings: Mapping[int, tuple[BalanceAnswer, ...]] | None = None,
) -> _rows.Arm:
    """Return :data:`ARM` for one save, its settles hearing what the owner answered.

    Args:
        answers: ``{transfer id: answer}``, or ``None`` for a door that asks nobody
            (:func:`~._assemble.record_reconciliation`).
        openings: ``{transfer id: answers}``, whether the balance each of its accounts was
            opened with had the money.  A tick that needs one and has none is
            refused whichever door it came by.

    Returns:
        The arm.
    """
    return replace(
        ARM, settle=partial(_settle_one, answers=answers, openings=openings),
    )


def outstanding_transfers(
    statement: _rows.Statement, ctx: BalanceContext, *, payments_in: bool = True,
) -> "list[OutstandingGroup]":
    """Return this arm's offers, one childless block per leg.

    The transfers this account is still holding forward on the day the balance
    was asserted -- a savings sweep the statement shows leaving, a loan payment
    it shows going out, or money arriving from another account.  Ticking one
    records that the bank moved it by that day, or on its own date for a
    payment into a card (:func:`_settle_one`, ruling#3046;
    :func:`app.services.reconcile_service._rows.record_settled`).

    **It returns BLOCKS, not a map for the assembler to key**, since leaf
    ``balance:X-bi-6-4c-2``.  A leg holds no purchase, so its block is always
    childless, and its heading is its OWN -- the leg's label and its transfer's
    period -- so there is nothing to union and no parent to look up: the
    assembler's row-keyed map and its heading query are the transaction and
    purchase arms', and a leg's key (a pair) never enters them.  Until then this
    arm returned ``{shadow id: offer}`` into that map, where only the table's
    partition on ``transfer_id`` kept a shadow id from overwriting a bill's.

    **Every offer is CORRECTABLE, and that follows from ruling R-FF rather than
    being a choice made here.**  A tick is correctable exactly when the settle
    verb takes its MANUAL branch, and a transfer has no other branch to take: a
    leg is never purchase-tracked
    (:attr:`~app.services.transfer_legs.TransferLeg.tracks_purchases`) and
    there are no purchases for a figure to be derived from (measured on
    production 2026-09-15: 342 shadows, 0 entries; since plan step
    ``balance:X-bi-3c`` a SETTLED leg holds the seam's covering movement, which
    is the settle's own record and never a purchase to derive from).  The box
    is PREFILLED with what the tick would book, so an untouched tick is an echo
    and writes nothing -- ``transfer_service.settle_transfer`` tells the two
    apart as it settles, and says which it was in its return value.

    **The tally follows the LEG and the section follows the ACT.**
    ``is_income`` puts the from-side among the payments and the to-side among
    the deposits, or on a card among the payments that pay it (ruling#6568,
    :class:`~._offers.SettleNoun`), because that is what a statement shows; ``kind`` is
    ``TRANSFER`` for both, because a transfer is one act and reads as one
    section (ruling **R-FC**).

    Reads only (no writes, no commit).

    Args:
        statement: The :class:`~._rows.Statement` being reconciled -- whose
            calendar, which account, which assertion.  **Built ONCE by
            :func:`~._assemble.outstanding_set` and threaded**; see
            :func:`~._transactions.outstanding_transactions` for why one value
            rather than three arguments, which is pay-calendar plan step
            C4-a-2's doing.
        ctx: The PANEL's read pass, threaded by :func:`~._assemble.outstanding_set`: its
            one :class:`~app.services.cash_ledger.AmountBasis` prices every leg (plan
            step X-au-j, finding **N-295**: each offered leg built its own, and so paid
            the scenario-wide loan-config join, plus a full loan resolve for every
            derive-mode payment), and its one fold of a card says what each asks.
        payments_in: As :func:`~._assemble.outstanding_set`.

    **Every leg worth something is offered** (ruling **R-BAL235**, developer
    2026-10-08, "Offer and settle it", retiring **R-BAL148**'s warning): a leg
    is priced off its transfer (``transaction_service.settle_amounts_by_key``
    values a leg as ``transfer_legs.parent_of(leg)``, **ruling#1983**),
    never its twin rows, so a transfer whose twin was
    deleted behind the app's back is priced and ticked like any other.  The
    warning the panel printed for one went with the refusal it caught (plan
    step ``balance:X-bi-6-4d-2``).

    **A payment into this card that its page asks about is not offered here** (step#7183):
    the balance typed is lower than the records come to and this payment could be why.  A
    tick would mark it Paid at what it asks since that balance, $250.00 where $600.00 was
    sent, and the page's question says how much.

    **A leg with nothing to pay is not offered** (task#2859, ruling#7018,
    :func:`~app.services.nothing_to_pay.has_nothing_to_pay`): a card's
    worked-out payment with nothing owed, or the last installment of a loan's
    term when what comes before it clears the loan
    (:func:`~app.services.loan_ledger.closing_cash`).  It has no money for a
    bank to have taken: its tick would be refused, whole save and all (ruling
    **R-CC125**), and it alone would hold the true-up's prompt open.

    Returns:
        One :class:`~._offers.OutstandingGroup` per offered leg, in
        landing-day order, each keyed by its leg's ``(transfer id, account
        id)``; empty for an account holding no overdue transfer.
    """
    legs = [
        leg for leg in ARM.load(statement, None).values()
        if payments_in or not leg.is_income
    ]
    # Every offered leg priced as ONE set (step#4093,
    # ruling#4123: callers price a set), which loads what pricing the legs'
    # transfers reads before it prices.
    booked = transaction_service.settle_amounts_by_key(legs, ctx.amounts())
    groups = []
    for leg in legs:
        amount = booked[leg.cell_key]
        if has_nothing_to_pay(leg, amount):
            continue
        question = transfer_service.balance_question(leg.transfer, ctx)
        if leg.is_income and question is not None and question.drop is not None:
            continue
        offer = OutstandingTransaction(
            key=leg.cell_key,
            attributed_on=_rows.attributed_on(statement, leg),
            amount=amount,
            # Always the whole figure: a leg can hold no PURCHASE, so there
            # is no card half for the statement to disagree with (N-226).
            cash_amount=None,
            is_correctable=True,
            is_income=leg.is_income,
            kind=OfferKind.TRANSFER,
            # Not on the card's own list, where the tick is itself the answer.
            balance_question=None if leg.is_income else question,
            opening_questions=transfer_service.openings_left_to_ask(leg.transfer),
        )
        groups.append(OutstandingGroup(
            key=leg.cell_key,
            name=leg.name,
            period=_rows.filed_period(statement, leg.transfer),
            purchases=(),
            settle=offer,
            # Resolved by the assembler once the order is known.
            section=None,
        ))
    return groups


def said_not_in_it(
    statement: _rows.Statement, basis: "AmountBasis",
) -> "tuple[NotInIt, ...]":
    """Return the unpaid payments into this card its owner said are not in this balance.

    What the card's list leaves out, for it to say so (**ruling#6697**).  Beside the
    offers and never among them: the statement has nothing of theirs to settle.

    Args:
        statement: The statement being reconciled.
        basis: As :func:`outstanding_transfers`.

    Returns:
        One :class:`~._offers.NotInIt` a payment, oldest first; none off a card, and
        none for one with nothing to pay, which :func:`outstanding_transfers` offers
        none of.
    """
    if statement.card_books_open_on is None:
        return ()
    legs = [
        leg for leg in _in_scope(statement, None) if _is_said_not_in(statement, leg)
    ]
    booked = transaction_service.settle_amounts_by_key(legs, basis)
    return tuple(
        NotInIt(
            amount=booked[leg.cell_key],
            paid_from=leg.transfer.from_account.name,
            dated=transfer_service.dated_from(leg.transfer),
        )
        for leg in legs
        if not has_nothing_to_pay(leg, booked[leg.cell_key])
    )
