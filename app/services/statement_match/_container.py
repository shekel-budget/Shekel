"""WHICH budget line holds a purchase a bank line became, and when it CLOSES.

Split out of :mod:`._create` at plan step ``bank_import:X-ge``, when that
module passed this project's 1,000-line bound.  **The seam is a SUBJECT and not
a line count** -- the same cut :mod:`._rules` / :mod:`._stating` was made on,
and :mod:`._creations` before it.  :mod:`._create` answers *what is this bank
line, as a purchase*: which line may be recorded, which days it carries, what
the act brought into existence.  Everything here answers the other question the
door has to settle before it can write anything: **which budget line CONTAINS
it**, and what closing that container means.

Two subjects, two reasons to change.  The container's rules move when the
budget's shape does -- ruling **R-FX**'s settled-row clause, finding
**N-327**'s one-envelope-per-answer-per-period registry, ruling **R-ED**'s
"the seam owns the day" -- and the purchase's move when the bank's record does.
Nothing changed on the way across.

**The offer set is the SCREEN's, and that is the property everything here
rests on.**  A destination this module will accept is one
:func:`~._destinations.destinations_for` returns, narrowed to the rows that
still take a purchase as the acting pass has left them
(:func:`~._destinations.current_destinations`) -- so a row the screen may not
offer cannot be reached by crafting a request, and a row it does offer cannot
be refused a tier deeper.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, no
Flask import, no clock read.  It MUTATES and does NOT commit -- the route owns
the unit of work.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import (
    transaction_service,
)
from app.services.card_item_row import item_row_for
from app.services.definition_accounts import accounts_of
from app.services.item_of_a_name import item_named
from app.services.money_moved import Share
from app.services.one_off import (
    OneOffToPlace,
    RowToPlace,
    item_for,
    place_row_of,
    refusal_to_add_to,
)
from app.services.one_time_answer import COMES_OUT
from app.services.pay_calendar import DerivedPeriod
from app.services.scenario_resolver import require_baseline_scenario
from app.services.settle_day import SettleDay

from ._aiming import two_of_one_name
from ._closing_day import close_on_the_latest_day, follows_its_purchases
from ._creations import (
    CreatedPurchase,
    NewEnvelope,
    PurchaseCreation,
    envelope_answer_key,
)
from ._destinations import current_destinations
from ._offerable import holds_a_row_in
from ._scope import ReviewScope


#: What a created envelope BUDGETS.  Zero, because nothing budgeted it: the
#: line is spending the plan did not anticipate, and inventing a budget equal to
#: the spend would make every unplanned purchase look planned.  A projected
#: envelope holds back ``max(estimated - posted - credit, unposted)``, so with a
#: purchase that already carries its posting day the reservation is ``0.00`` and
#: the purchase books its own cash -- the row states what happened and reserves
#: nothing.
_NO_BUDGET = Decimal("0.00")


@dataclass
class MintedEnvelopes:
    """What ONE request has already minted or placed, so a press converges.

    Plan step ``bank_import:X-f6a-4``, finding **N-327**, developer ruling
    2026-08-20.  A merchant rule answering *a new envelope called X* used to
    mint one PER LINE: measured on the developer's own statement, a ``Lowe's``
    answer places 4 lines over 3 pay periods, so one press made 4 envelopes,
    two of them in the SAME period.  No figure was wrong -- each closes at its
    own purchases -- and what fragmented was the budget.

    **Keyed on the DEFINITION since leaf 7b-3 of ``balance:X-bi-7b``**
    (ruling **R-BAL24**, finding **N-328**).  A new envelope he has none like
    mints ONE rule-less definition the first time a press asks for it --
    ``by_answer`` remembers which, per ``(name, category_id)`` -- and every
    later line that asks for it, or for a definition by name, is a ROW of that
    definition in the line's own paycheck: ``by_row`` remembers the row placed
    per ``(template_id, pay_period_id)``, so two lines in one paycheck share a
    row and two paychecks get one row each.  It was keyed on
    ``(name, category_id, pay_period_id)`` -> row, which converged within a
    press by a string compare and across statements by nothing.

    **Scoped to ONE REQUEST, and that scope is the design rather than a
    limitation.**  Between requests the books are the memory: an envelope of
    that name and category he has by then is found in them
    (:mod:`._aiming`), whether or not a merchant's answer names it yet.  Only
    the within-one-press half needs a write-side registry at all, because a
    press reads the books once, before the definition it is about to mint is
    in them.

    **A refused item leaves nothing here, and the CALLER is what makes that
    true.**  :func:`~._batch.apply_reviewed` remembers after the act that made
    it has RETURNED, so a creation rolled back inside its own SAVEPOINT
    (ruling **R-FZ**) leaves no entry pointing at a row that no longer exists.
    A first implementation remembered inside the create door, one line above
    the refusal that kills the item -- and the very next line of the sweep
    then looked up an id the rollback had taken, and died on ``NoneType``.
    The registry cannot be written where the write is not yet known to have
    survived.

    Attributes:
        by_answer: ``{(name, category_id): template_id}`` -- the definition
            each new envelope this request asked for was filed under.
        by_row: ``{(template_id, pay_period_id): transaction_id}`` -- the row
            this request minted or placed for each definition per paycheck.
    """

    by_answer: "dict[tuple[str, int], int]"
    by_row: "dict[tuple[int, int], int]"

    @classmethod
    def none_yet(cls) -> "MintedEnvelopes":
        """Return the empty registry one request starts with."""
        return cls(by_answer={}, by_row={})

    def definition_for(self, new_envelope: NewEnvelope) -> "int | None":
        """Return the definition this request already filed that answer in.

        Args:
            new_envelope: The answer the owner stated.

        Returns:
            The ``template_id``, or ``None`` when this request has asked for
            none like it.
        """
        return self.by_answer.get(envelope_answer_key(new_envelope))

    def row_for(self, template_id: int, pay_period_id: int) -> "int | None":
        """Return the row this request already holds for that definition there.

        Args:
            template_id: The definition.
            pay_period_id: The period the purchase is budgeted in.

        Returns:
            The transaction id, or ``None`` when this request placed none.
        """
        return self.by_row.get((template_id, pay_period_id))

    def remember(
        self, creation: PurchaseCreation, created: "CreatedPurchase",
    ) -> None:
        """Record what this request minted or placed for *creation*.

        **Called by the BATCH after the act RETURNED**, never by the door that
        creates -- see the class docstring for what a first version cost.

        **An envelope he had before the request is remembered by no name**
        (step#7759): a later line that asks for one of its name and category
        finds it in the books, as it would in a request of its own
        (:func:`~._aiming.aimed`).

        Args:
            creation: The act the caller submitted, which it still holds --
                its new-envelope answer keys ``by_answer``.  Taken as an
                argument rather than carried out through *created*, because a
                value threaded through a return only so its own caller can
                read it back is a round trip.
            created: What the act did: the envelope, its definition and its
                period.
        """
        if creation.new_envelope is not None:
            self.by_answer[
                envelope_answer_key(creation.new_envelope)
            ] = created.template_id
        self.by_row[
            (created.template_id, created.pay_period_id)
        ] = created.transaction_id


def reject_ambiguous_destination(creation: PurchaseCreation) -> None:
    """Refuse a submission naming two destinations or none.

    The arms are exclusive by construction: a purchase has exactly one parent,
    so "put it in this envelope", "make an envelope for it", "place a row of
    this definition for it" and "it is this card's interest" cannot two of
    them be the answer.  Stated as a refusal rather than a precedence rule -- a
    door that silently preferred one arm would record something the owner did
    not ask for.  The third arm is leaf 7b-3 of ``balance:X-bi-7b``'s (ruling
    **R-BAL24**) and the fourth step#1247's (ruling#6720).

    Args:
        creation: What the owner submitted.

    Raises:
        ValidationError: When more than one arm or none is named.
    """
    named = sum((
        creation.transaction_id is not None,
        creation.new_envelope is not None,
        creation.template_id is not None,
        creation.card_item is not None,
    ))
    if named != 1:
        raise ValidationError(
            "Choose exactly one place for this purchase: an envelope you "
            "already have, a new one, a one-off envelope to place here, or "
            "a card's own interest or fees.  Nothing was changed."
        )


def reject_incomplete_new_envelope(creation: PurchaseCreation) -> None:
    """Refuse a NEW envelope stated by halves.

    A budget line needs a name AND a category: ``transactions.category_id`` is
    what every spending report groups by, and a row created without one would
    be invisible to the very analysis the purchase exists to feed.  The name is
    ``transactions.name``, which is NOT NULL.

    **It is the DOOR's refusal since plan step X-f6a-3c-2, not the schema's.**
    It was a ``@validates_schema`` rule on ``StatementPurchaseSchema``, which
    was right while one POST was one act: a nested schema error refuses the
    WHOLE payload, and once a POST carries a whole reviewed pass that means an
    owner who picked "a new envelope" on one line and left its category on the
    form's own default lost every other act they had ticked -- 124 proposals
    and 90 creations on the developer's own statement.  The ruled failure
    policy is that a refused item costs only itself, and a rule that can only
    refuse the whole submission cannot honour it.  Found by adversarial
    financial review 2026-08-19.

    It fires BEFORE :func:`_owned_category`, which would otherwise answer a
    missing category with "that category is not one of yours" -- a true
    sentence about the wrong problem.

    Args:
        creation: What the owner submitted.

    Raises:
        ValidationError: When the new-envelope arm is named without both of
            its own fields.
    """
    new = creation.new_envelope
    if new is None:
        return
    if new.name is None or new.category_id is None:
        raise ValidationError(
            "A new envelope needs both a name and a category.  Nothing was "
            "changed."
        )


def _existing_envelope(
    creation: PurchaseCreation,
    pay_period_id: int,
    scope: ReviewScope,
) -> Transaction:
    """Return the chosen envelope, refusing one the screen could not offer.

    **Resolved against the pass's own destination set rather than queried
    directly**, so the set this door may write into is exactly the set the
    screen may offer -- the same one-scope-for-reader-and-writer property
    :func:`~._resolve.resolve_rows` rests on.  An envelope belonging to another
    user, one on an account this statement's lines may not reach, a cancelled or
    archived row, or one closed at one amount is not a
    destination and cannot be reached by crafting a request.

    **What the pass has moved is asked of the rows as they stand NOW, not of
    the scope** (plan step ``bank_import:X-f6a-3c-2``;
    :func:`~._destinations.current_destinations`), and on the developer's own
    data that is 15 lines rather than a hypothetical: 4 envelopes are both
    named by a proposal and offered as a destination, so a pass that accepts
    the proposals first leaves 15 creatable lines aimed at an envelope a match
    has just settled at the bank's figure.  Asking here is what gives those
    15 the sentence about the envelope being gone rather than a refusal from
    a tier deeper.  **A match that merely NAMES the envelope refuses nothing
    since plan step ``credit_card:CC-5-4a-5``** (leaf 5c-2b, finding
    **CC-385**, ruling **R-CC141**), and none can name a Projected envelope's
    payment since step#6229: undoing the payment removes it, and with it the
    match.

    **The PERIOD is part of that set and a first version left it out**, so the
    screen offered the line's own period and the door accepted any of them --
    which let a crafted request file a swipe into a Groceries envelope
    eighteen months forward, or raise a closed past envelope's recorded cost in
    a period the line has nothing to do with.  It also made the two arms
    disagree with each other: :func:`_create_envelope` has always placed a new
    row by the day the purchase was MADE.  Found by adversarial security review
    2026-08-19.

    Args:
        creation: What the owner submitted.
        pay_period_id: The period holding the day the purchase was made, which
            is the only one whose envelopes the screen offers for this line.
        scope: The pass's derived offer set (:class:`~._scope.ReviewScope`).

    Returns:
        The envelope.

    Raises:
        ValidationError: When the id names nothing the screen could have
            offered for this line.
    """
    offered = {
        destination.transaction_id
        for destination in current_destinations(scope.destinations)
        if destination.period.period_id == pay_period_id
    }
    if creation.transaction_id not in offered:
        raise ValidationError(
            "That envelope is not one this purchase can go into -- it may "
            "have been deleted or cancelled, it may already be matched to a "
            "statement line, or it may have been closed at one amount.  "
            "Reload the page and pick another.  Nothing was changed."
        )
    return db.session.get(Transaction, creation.transaction_id)


def _owned_category(
    creation: PurchaseCreation, scope: ReviewScope,
) -> Category:
    """Return the category the new envelope will carry, refusing another's.

    The IDOR probe every create route in this project performs before a write:
    a foreign ``category_id`` satisfies the foreign key -- the row exists -- and
    would link another user's category onto this owner's budget line.

    Args:
        creation: What the owner submitted.
        scope: The pass, which is the ONE statement of whose categories may be
            reached.

    Returns:
        The category.

    Raises:
        ValidationError: When the id names no category of this owner's.
    """
    category = (
        db.session.query(Category)
        .filter(
            Category.id == creation.new_envelope.category_id,
            Category.user_id == scope.owner_id,
            # ARCHIVED categories are not selectable targets for a new row --
            # ``category_service.list_active_categories`` is what the picker
            # renders and it filters on this, so accepting one here would be
            # the offer-versus-accept drift this door exists to close.
            Category.is_active.is_(True),
        )
        .one_or_none()
    )
    if category is None:
        raise ValidationError(
            "That category is not one of yours.  Reload the page and pick "
            "another.  Nothing was changed."
        )
    return category


def _reject_before_the_envelopes_books(account_id: int, act: ActReads) -> None:
    """Refuse to put a new envelope on an account whose books open too late.

    The door's half of what the page says of a merchant's answer
    (:meth:`~._accounts.PassAccounts.envelope_refusal`, which holds the rule and the
    sentence).  Asked before the envelope is written: the settle verb refuses that day too,
    but only after it was.

    Args:
        account_id: The account the envelope is about to go on.
        act: The act's reads, for the pass and the line's day.

    Raises:
        ValidationError: When the line posted on or before the day that
            account's books open.
    """
    refusal = act.scope.accounts.envelope_refusal(account_id, act.posted_on)
    if refusal is not None:
        raise ValidationError(f"{refusal}  Nothing was changed.")


def _create_envelope(
    wanted: OneOffToPlace, period: DerivedPeriod, act: ActReads,
) -> Transaction:
    """Mint a new, empty envelope for this line's period, its owner having none of its name.

    **Through the two producers of a one-off** (``one_off.item_for`` and
    ``one_off.place_row_of``, plan step ``balance:X-bi-7b`` leaf 7b-3, ruling
    **R-BAL24**): a rule-less DEFINITION carrying the answer's name, category and what
    happens to money left over, and ONE row placed in the line's period, budgeting
    ``$0.00`` and due on that paycheck's start.  The definition is the container's identity
    (finding **N-328**), which the merchant's answer comes to name
    (:func:`~._naming.name_the_filed_definition`).

    **Born Projected, budgeting nothing**, which is the two facts a budget line
    created from a statement can honestly state.  Projected because
    ``status_seam.apply_status_change`` is the ONE door to a settled status and
    a row may not be born in one (plan step ``balance:X-aj2`` is where that
    becomes structural); nothing because the spending was unplanned, and a
    budget equal to the spend would make it look planned.

    **It is an ENVELOPE (its leftover money carries over), and that is the whole
    point of the arm.**  A plain row would be a budget line that is also its own single
    payment, so the next statement line for the same merchant would have
    nowhere to go; an envelope can hold that one too, and the row's cost stays
    the sum of what the bank actually showed.

    Args:
        wanted: The envelope (:func:`_envelope_asked_for`).
        period: The paycheck holding the day the purchase was made, as the
            pass derived it.
        act: The act's reads.

    Returns:
        The placed, flushed :class:`~app.models.transaction.Transaction`.

    Raises:
        ValidationError: When its account's books open after the line posted.
    """
    _reject_before_the_envelopes_books(wanted.account_id, act)
    return place_row_of(
        item_for(wanted, period.start_date),
        period,
        # Money the bank has already moved, which nobody planned (step#6129).
        RowToPlace(_NO_BUDGET, COMES_OUT),
        # **The BASELINE scenario, unconditionally.**  A what-if scenario is a
        # hypothesis about money that has not moved, and a bank statement is
        # the opposite of one: this row records something that already
        # happened.  Reading the scenario off whatever row the period happened
        # to hold would file a real movement under a hypothesis the first time
        # the what-if work lands, which is exactly the class of silent
        # misplacement ``_candidates`` declines to guess at.
        scenario_id=require_baseline_scenario(act.scope.owner_id).id,
    )


def _placeable_definition(
    creation: PurchaseCreation, placeable: "frozenset[int]",
) -> TransactionTemplate:
    """Return the rule-less definition a PLACE creation names, refusing any other.

    The same offer-versus-accept discipline :func:`_existing_envelope` keeps,
    resolved against the SAME set the screen offered from: the pass's
    :attr:`~._rules.RuleView.placeable`, which is
    :func:`~._offerable.offerable_template_rows` (the active envelope definitions
    on the accounts whose envelopes this statement's lines may go in, income excluded)
    narrowed to those with no rule.  A definition outside that set is refused
    here whatever the submission says -- a foreign one, a recurring one, one
    that is not an envelope, is archived, or is income's -- and the account
    scoping is the one read the view makes rather than a second query spelling
    its predicate (a first build re-spelled it and omitted the income clause;
    found by adversarial review).

    Args:
        creation: What the owner submitted, its ``template_id`` set.
        placeable: The pass's placeable definitions.

    Returns:
        The definition.

    Raises:
        ValidationError: When the id names no rule-less envelope definition
            the pass could offer.
    """
    if creation.template_id not in placeable:
        raise ValidationError(
            "That is not a one-off envelope this purchase can go into.  Reload "
            "the page and pick another.  Nothing was changed."
        )
    return db.session.get(TransactionTemplate, creation.template_id)


def _placed_or_held(
    definition: TransactionTemplate,
    period: DerivedPeriod,
    act: ActReads,
) -> "tuple[Transaction, bool]":
    """Return *definition*'s row for this period, placing one only if needed.

    **One press places one row per definition per pay period** (finding
    **N-327**'s rule, re-keyed on the definition at leaf 7b-3): a second line
    reaching the same definition in the same period records into the row the
    first line placed.  A row the definition ALREADY held here is not this
    function's to find -- :func:`~._aiming.aimed` names that row by its id
    before the door resolves anything, and :func:`_in_the_item` looks for one where a
    NAME was asked for -- so what arrives here is a definition
    with no offerable row in this paycheck.

    **Placed only where the paycheck holds NO row of the definition**
    (:func:`~._offerable.holds_a_row_in`, asked at the door as the placement asks it at
    the screen): a cancelled, match-claimed or fixed-figure-closed one takes no purchase,
    and may be this very money.  A stale page is the
    reachable case; the refusal is a designed 400 and costs one item.

    Args:
        definition: The rule-less definition a rule or a control named, or the item of a
            name asked for, which may repeat and may be archived.
        period: The paycheck the purchase is budgeted in.
        act: The act's reads: the pass, for the baseline scenario, and what
            this REQUEST has already placed.

    Returns:
        ``(row, created)`` -- the row, and whether this act placed it.

    Raises:
        ValidationError: When the definition is a bill in that paycheck, the
            paycheck already holds a row of it, or its account's books open after the
            line posted.
    """
    already = act.minted.row_for(definition.id, period.period_id)
    if already is not None:
        return db.session.get(Transaction, already), False
    if not definition.leftover_setting.is_envelope_on(period.start_date):
        raise ValidationError(
            f"{definition.name} takes no purchases in this pay period: its "
            f"money left over is unpaid until paid.  Reload the page and pick "
            f"another place.  Nothing was changed."
        )
    scenario_id = require_baseline_scenario(act.scope.owner_id).id
    if holds_a_row_in(definition.id, scenario_id, period.period_id):
        raise ValidationError(
            f"This paycheck already has {definition.name}, in a form that "
            f"cannot take a purchase, and this one may be in it already.  Pick "
            f"another place.  Nothing was changed."
        )
    _reject_before_the_envelopes_books(
        accounts_of(definition).on(period.start_date).account_id, act,
    )
    return place_row_of(
        definition, period, RowToPlace(_NO_BUDGET, COMES_OUT),
        scenario_id=scenario_id,
    ), True


def _beside_the_bill(
    definition: TransactionTemplate, period: DerivedPeriod, act: ActReads,
) -> Transaction:
    """Place the plan that one bank line is, in the row of a bill of its name (step#6532).

    **A bill holds no purchases, so each line under its name is a plan of its own**, planned at
    nothing and paid by the line (:func:`~._create.create_purchase_from_line` records the
    payment): a charge that is something extra, or money back.  The bill itself is not touched,
    and the two are one box of the grid (ruling#7985).  Two lines are two plans, in one press
    or in two.

    **A row of the item already in the paycheck refuses nothing here**, where an envelope's
    does (:func:`_placed_or_held`): whether the line could be a bill's own money is asked
    before this, by name (:mod:`._same_name`, :mod:`._already_held`).

    Args:
        definition: The item of the name asked for, a bill in this paycheck.
        period: The paycheck holding the day the purchase was made.
        act: The act's reads.

    Returns:
        The plan, unpaid.

    Raises:
        ValidationError: When its account's books open after the line posted.
    """
    _reject_before_the_envelopes_books(
        accounts_of(definition).on(period.start_date).account_id, act,
    )
    return place_row_of(
        definition, period, RowToPlace(_NO_BUDGET, COMES_OUT),
        scenario_id=require_baseline_scenario(act.scope.owner_id).id,
    )


def _in_the_item(
    definition: TransactionTemplate, period: DerivedPeriod, act: ActReads,
) -> "tuple[Transaction, bool]":
    """Return *definition*'s row for this period, its owner having asked for it by name.

    **Found by the item and not by what its row is called**, so *LOWE'S* goes in the open
    Lowe's envelope of this paycheck.  A bill's is a plan of its own (:func:`_beside_the_bill`).

    Args:
        definition: The item of the name asked for, repeating and archived ones too.
        period: The paycheck the purchase is budgeted in.
        act: The act's reads.

    Returns:
        ``(row, created)`` -- the row, and whether this act placed it.

    Raises:
        ValidationError: When the item takes no purchase of its owner's there, or this
            paycheck has several of its envelopes open to one.
    """
    refusal = refusal_to_add_to(
        definition, account_id=act.scope.accounts.new_envelope_id, day=period.start_date,
    )
    if refusal is not None:
        raise ValidationError(f"{refusal}  Nothing was changed.")
    if not definition.leftover_setting.is_envelope_on(period.start_date):
        return _beside_the_bill(definition, period, act), True
    here = [
        row.transaction_id for row in current_destinations(act.scope.destinations)
        if row.template_id == definition.id and row.period.period_id == period.period_id
    ]
    if len(here) > 1:
        raise two_of_one_name(len(here), definition.name)
    if here:
        return db.session.get(Transaction, here[0]), False
    return _placed_or_held(definition, period, act)


def _envelope_asked_for(
    creation: PurchaseCreation, category: Category, scope: ReviewScope,
) -> OneOffToPlace:
    """Return the new envelope *creation* asks for, as an item is found or made from it.

    Args:
        creation: What the owner submitted, for the envelope's name.
        category: The category the owner picked, already proved theirs.
        scope: The pass: the ONE statement of whose row this is (plan step
            ``pay_calendar:C13-a``), and of which account a new envelope goes on
            (:attr:`~._accounts.PassAccounts.new_envelope_id`): the statement's own, or for a
            card's statement the account that pays the card.
    """
    return OneOffToPlace(
        user_id=scope.owner_id,
        account_id=scope.accounts.new_envelope_id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name=creation.new_envelope.name,
        category_id=category.id,
        # What every envelope but two starts as (ruling#6448).
        leftover_answer_id=ref_cache.leftover_answer_id(
            LeftoverAnswerEnum.CARRIES_OVER,
        ),
    )


def _minted_or_new(
    creation: PurchaseCreation,
    category: Category,
    period: DerivedPeriod,
    act: ActReads,
) -> "tuple[Transaction, bool]":
    """Return the envelope this purchase goes in, minting a definition only if needed.

    **One name is one item** (ruling#6571, step#6532), so the one he has of this name is
    found in the books first, whatever it is: an envelope that repeats, one of another
    paycheck, one archived.  The page offers most of them by name before the press, and this
    has the last word.

    **One press mints one DEFINITION per answer, and one row of it per pay
    period** (finding **N-327**; re-keyed on the definition at leaf 7b-3 of
    ``balance:X-bi-7b``, ruling **R-BAL24**).  A second line reaching the
    same answer in the same period records into the row the first line
    made; one in another period gets a row of the SAME definition placed
    there, rather than a second definition beside it.

    **Recording into it is the act that already ships**, not a new one: it is
    exactly what :func:`_existing_envelope` does for an envelope the screen
    offered, including a settled one -- ruling **R-FX** admits a new purchase
    on a settled row when its recorded figure IS its purchases and the purchase
    states the day the bank took it, and both hold for a row this door created.
    Measured 2026-08-20 on a two-line sweep: the envelope's cash leg is
    ``0.00`` before and after the second purchase, because each purchase
    carries its own posting day and is its own cash movement.

    **It does NOT re-settle the envelope**: what day it closes on once the
    purchase is in it is :func:`close_container`'s, for every arm.

    Args:
        creation: What the owner submitted, for the envelope's name.
        category: The category they picked, already proved theirs.
        period: The paycheck holding the day the purchase was made.
        act: The act's reads: the pass, and what this REQUEST has already
            created.

    Returns:
        ``(envelope, created)`` -- the row, and whether this act made it.

    Raises:
        ValidationError: When the item of that name cannot take the purchase, or a new
            envelope's account opened its books after the line posted.
    """
    wanted = _envelope_asked_for(creation, category, act.scope)
    template_id = act.minted.definition_for(creation.new_envelope)
    # The definition this press already minted for the answer, else the books': its row
    # here, or one placed here -- which is why a second line of one answer in another
    # paycheck never mints a second definition.
    definition = (
        item_named(wanted.called) if template_id is None
        else db.session.get(TransactionTemplate, template_id)
    )
    if definition is not None:
        return _in_the_item(definition, period, act)
    return _create_envelope(wanted, period, act), True


def close_container(
    creation: PurchaseCreation,
    observed: SettleDay,
    envelope: Transaction,
    created: bool,
    purchase: Share,
) -> None:
    """Close the container on the day the bank took the money it now holds.

    Extracted from :func:`create_purchase_from_line` at plan step
    ``bank_import:X-ga``: one coherent act with one subject -- everything a
    container's CLOSE needs, and nothing the purchase needs.  Three cases:

    * **one this act CREATED closes on the day the bank took the money it
      holds.**  A row created to hold something that has already happened says
      so: left Projected it would read on the grid as an unpaid item for money
      already gone.  Carry-forward would settle it through this very verb, and
      doing it here dates the close on the day the bank posted, where
      carry-forward would date it whenever it next ran.  *A first version
      justified this by calling a Projected ``$0.00`` row "carry-forward bait
      that would roll a NEGATIVE leftover", which is measurably FALSE -- an
      unspent budget is floored at zero by its one producer
      (``planned_and_spent``)*;
    * **one a bank line made before closes on the LATEST day of what it now
      holds** (:mod:`._closing_day`), whether this press made it, an earlier
      one did or another statement's.  Until step#7759 only this press's own
      was followed: two lines answered one at a time, the bank's on 01-05 and
      then 01-09, left the envelope recording that it closed on **01-05 while
      holding `$45.00` the bank did not take until 01-09**.  An envelope the
      owner made keeps the day they closed it on, which is their record;
    * **the row of one of the card's own items keeps its close day too, an
      earlier line having placed it or not** (step#1247), as the row of its
      cash back does (:func:`~app.services.card_cash_back.place_redemption`):
      every entry under it carries its own posting day, and no day of the
      owner's is on it.

    Args:
        creation: What the owner submitted, which says which arm this is.
        observed: The bank line's own posting day, as a day a statement SHOWED
            (:func:`~._create.observed_day`).  **The DAY rather than the line**:
            this decision needs one fact about the bank line and nothing else,
            so taking the ORM row would be a container module reaching into
            what a purchase is.
        envelope: The container the purchase went in.
        created: Whether THIS act created it.
        purchase: The purchase, which the container holds already.
    """
    if created:
        transaction_service.settle_from_entries(envelope, settle_day=observed)
    elif creation.card_item is None and follows_its_purchases(envelope, purchase):
        close_on_the_latest_day(envelope)


@dataclass(frozen=True)
class ActReads:
    """What ONE create act resolves its destination against.

    Four facts the door already holds, bundled because the resolver is
    PUBLIC and its arms need all four (this project's remedy for a public
    function over the argument bound).  Each is derived once and threaded,
    which is the rule :class:`MintedEnvelopes` states for itself.

    Attributes:
        scope: The pass (:class:`~._scope.ReviewScope`).
        minted: What this REQUEST has already minted or placed.
        placeable: The rule-less definitions a PLACE creation may name
            (:attr:`~._rules.RuleView.placeable`).
        posted_on: The day the bank posted the line, which is the day an
            envelope put down for it closes on.
    """

    scope: ReviewScope
    minted: MintedEnvelopes
    placeable: "frozenset[int]"
    posted_on: date


def resolve_destination(
    creation: PurchaseCreation,
    period: DerivedPeriod,
    act: ActReads,
) -> "tuple[Transaction, bool]":
    """Return the budget line this purchase goes in, and whether we made it.

    The arms of ruling **R-FX**, resolved in one place: an envelope the owner
    picked from the set the screen offers, one this door creates for the
    line, a row of a rule-less definition PLACED in the line's period (leaf
    7b-3 of ``balance:X-bi-7b``, ruling **R-BAL24**), or the row of one of the
    card's own items (step#1247, ruling#6720).
    :func:`reject_ambiguous_destination` has already refused a submission
    naming two arms or none, so the branch below is a dispatch rather than a
    preference.

    Args:
        creation: What the owner submitted.
        period: The paycheck holding the day the purchase was made, as the
            pass derived it -- the DERIVED period rather than its id since
            leaf 7b-3, because the one-off producer places a row by the
            paycheck's start and re-resolving that from an id would be a
            second derivation in one request.
        act: What this act resolves against (:class:`ActReads`).

    Returns:
        ``(envelope, created)`` -- the row, and whether this act made it.

    Raises:
        ValidationError: When the named envelope is not one the screen could
            have offered, the named category is not this owner's, the named
            definition is not one the pass could offer to place, the
            paycheck already holds its row, the account the envelope would
            go on opened its books after the line posted, or one of a card's
            items is named on an account that is no credit card.
    """
    if creation.transaction_id is not None:
        return (
            _existing_envelope(creation, period.period_id, act.scope),
            False,
        )
    if creation.card_item is not None:
        # The item is the STATEMENT's own account's, whose books the door has
        # already held this line to.
        under = item_row_for(
            db.session.get(Account, act.scope.account_id), creation.card_item,
            period,
            scenario_id=require_baseline_scenario(act.scope.owner_id).id,
        )
        return under.row, under.placed
    if creation.template_id is not None:
        return _placed_or_held(
            _placeable_definition(creation, act.placeable), period, act,
        )
    return _minted_or_new(
        creation, _owned_category(creation, act.scope), period, act,
    )
