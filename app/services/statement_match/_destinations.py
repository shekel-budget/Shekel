"""What budget line a bank line could BECOME a purchase against.

**Split out of :mod:`._candidates` at plan step ``balance:X-bi-7b``**, when
that module crossed this project's 1,000-line bound (ruling **balance:R-IR**:
the session that breaks a module splits it).  The seam is the one its own
docstring already drew -- two questions about two acts.  :mod:`._candidates`
answers *what has this account recorded that a statement could be showing*
(:func:`~._candidates.candidates_for`), and this answers *what budget line
could a statement line BECOME a purchase against*
(:func:`destinations_for`), which is ruling **R-FS**'s third shape.  Nothing
changed on the way across except one field the step's first leaf added
(``PurchaseDestination.recurs``) and its third leaf re-keyed (ruling
**R-BAL24**; ``placed_on`` since step#5116).

**One scope, shared by the screen that offers and the door that writes**: a
row this does not return cannot be reached by crafting a request, and a row
it does return cannot be refused by the write door for being out of scope --
the property ``reconcile_service`` is built on.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import and_, or_
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import unpaid
from app.services.card_item import not_a_card_item
from app.services.money_moved import recorded_load
from app.utils.balance_predicates import settled_status_ids

from ._creations import PurchaseDestination, Standing

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Sequence

    from app.services.balance_at import BalanceContext


def destinations_for(
    account_ids: "Sequence[int]", ctx: "BalanceContext",
) -> "list[PurchaseDestination]":
    """Return every budget line a bank line could become a purchase against.

    **ONE scope, shared by the screen that offers a destination and the door
    that writes into it** (:func:`~._container._existing_envelope`), which is the
    property :func:`~._resolve.resolve_rows` rests on: a row this does not return
    cannot be reached by crafting a request, and a row it does return cannot be
    refused by the write door.  Every clause below is one of those doors'.

    **It lived beside :func:`~._candidates.candidates_for` because it is the
    same kind of answer about the other act** (plan step
    ``bank_import:X-f6a-3c-2``), and because a review pass derives both
    together and threads them: it was in ``_reads`` while that module was the
    only caller, and the write doors reached across for it.  It has its own
    module since plan step ``balance:X-bi-7b`` (the module docstring says
    why); the pass still derives the two together.

    Scope, and what each clause is:

    * on one of the accounts whose envelopes this statement's lines may go in
      (:attr:`~._accounts.PassAccounts.envelope_account_ids`, task#5051), and
      its pay period is one the OWNER'S CALENDAR holds.  It read *on THIS
      account, a statement is one bank's record of one account* until then,
      which is true of the MOVEMENT and not of the envelope: a card's swipe
      moves money on the card and comes out of an envelope on Checking, and
      ``create_entry`` admits it there (ruling#3227).  **That is what
      makes the span lookup below total** (pay-calendar plan step C4-a-4), and
      it is so by two ways in.  An unpaid row is one
      :func:`~app.services.balance_at.unpaid` placed on this pass's calendar,
      which refuses a row whose paycheck it has not got.  A paid row is asked
      for by the ids of
      :meth:`~app.services.pay_calendar.PayCalendar.saved_by_id`, the mapping
      the lookup indexes, so a payday another command saves in between is
      never asked about;
    * it is in the pass's budget, as everything the review offers is
      (a Decision on step#5219);
    * it TRACKS PURCHASES -- ``entry_service.create_entry`` refuses a parent
      that does not, and a purchase needs a container that can hold more than
      one;
    * it is not a TRANSFER and not INCOME -- both are ``create_entry``
      refusals: a transfer's legs are the transfer service's, and money coming
      in is not a purchase;
    * it is not a row of its card's CASH BACK item (step#1038), which is an
      envelope whose entries are the cash back the card redeemed: a line the
      statement calls cash back reaches it through the income door, by what
      the bank said and never by a pick, and no other line is one;
    * it is unpaid, which is the pass's one answer
      (:func:`~app.services.balance_at.unpaid`, step#5219), or paid; never
      deleted, and never Cancelled: ``create_entry`` refuses a purchase under a
      Cancelled plan, which expects no more spending;

    **It admits what the purchase doors admit**, a paid envelope closed at one amount among
    them (step#6239): each payment and purchase is money of its own, so a line filed there
    raises what the row cost by its own amount.  A clause left such a row out until then.

    **A SIXTH clause stood here until plan step balance:X-am** (ruling
    **balance:R-HA**): the row must not be ARCHIVED, because an archived row's
    purchases were history (finding **N-229**) and
    the match offers declined one.  The terminal
    ``Settled`` status is deleted, so both arms dropped the clause in one
    commit and still agree on what they offer.

    **It is read ONCE for a pass, since no act of a pass moves a row out of it**
    (step#6239).  A match pays an envelope, and a paid envelope takes a purchase as an
    unpaid one does; no act of a pass deletes a row, cancels one or makes an envelope a
    bill.  Until then a match closed an empty envelope at one amount, which took no
    purchase, so every reader asked each row again.

    **Whether a match NAMES the row is no clause** (finding **CC-385**, ruling
    **R-CC141**, developer 2026-10-04: *"The user should be allowed to add purchases
    from various sources to an envelope. The envelope is typically the sum of the
    purchases."*), which amends the ruling that had kept one (**bank_import:R-FY**, on
    finding **N-317**).

    **What a merchant's RULE may file into is narrower**: never an envelope holding a
    payment, whose amount may already include the line
    (:attr:`~._creations.Standing.holds_payment`).

    Args:
        account_ids: The accounts whose envelopes the statement's lines may go in.
        ctx: The review's read pass, as :func:`~._candidates.candidates_for` takes it:
            whose rows may be offered, in which budget, and the calendar each offered
            row's SPAN is derived from.

    Returns:
        One :class:`~._creations.PurchaseDestination` per offerable row, in no
        order: a line is offered its own paycheck's alone, and the chooser
        sorts the names it draws.
    """
    # The owner's SAVED paychecks, keyed the way a row names one: the span every
    # offered row is labelled by, and which paid rows are the owner's to offer.
    # An unpaid one was placed on this same calendar by ``unpaid``.
    spans = ctx.calendar().saved_by_id()
    still_unpaid = [
        side.item.saved_row.id
        for account_id in account_ids for side in unpaid(ctx).on(account_id)
        if not side.item.is_transfer
    ]
    rows = (
        db.session.query(Transaction)
        .options(
            # ``tracks_purchases`` below reads the definition's answer for
            # every template-generated row, so the template travels with the
            # scan: a predicate in the comprehension must not cost a query per row.
            # **``Transaction.pay_period`` is NOT loaded beside it** since
            # pay-calendar plan step C4-a-4: the relationship was here to read
            # the period's stored span, and the span now comes off ``spans``.
            joinedload(Transaction.template),
            # Whether each holds a payment is asked of every row, for the same reason.
            recorded_load(),
        )
        .filter(
            or_(Transaction.id.in_(still_unpaid), and_(
                Transaction.account_id.in_(account_ids),
                Transaction.scenario_id == ctx.scenario_id,
                Transaction.is_deleted.is_(False),
                Transaction.status_id.in_(settled_status_ids()),
                Transaction.pay_period_id.in_(spans.keys()),
            )),
            not_a_card_item(Transaction.template_id),
        )
        .all()
    )
    return [
        PurchaseDestination(
            transaction_id=txn.id,
            name=txn.name,
            category_id=txn.category_id,
            # Indexed rather than searched: every row above is in one of these
            # paychecks, a paid one by the filter and an unpaid one by ``unpaid``.
            period=spans[txn.pay_period_id],
            standing=Standing(
                is_settled=txn.status.is_settled,
                holds_payment=bool(txn.payments),
            ),
            # The row's identity ACROSS periods, which is what a merchant
            # rule names (plan step X-f6a-3d) -- for a placed row of a
            # rule-less definition as much as for a generated one since leaf
            # 7b-3 of balance:X-bi-7b (ruling R-BAL24) -- and the account of
            # such a placed row, which a new-envelope answer's first firing
            # converges on by name.  The rule rides on the template's joined
            # load above, so this costs no query per row.
            template_id=txn.template_id,
            placed_on=txn.account_id if txn.is_placed else None,
        )
        for txn in rows
        if txn.tracks_purchases and not txn.is_income
    ]
