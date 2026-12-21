"""What a movement books: its two legs, and on which lines.

**The movement rule, stated once for the worked-out read** (plan task
plan#2526).  Every dated movement -- a purchase
the bank was seen to take, a bill's or a paycheck's covering movement, a
transfer side's record -- books ONE balanced pair: its cash leg on the
account its money moved through, and its counter leg on its PARENT's category
line (in the parent's class) or, for a transfer leg, on the owner's Transfers
in transit (rulings **R-FM**, **R-BAL35**, **R-BAL45**, **R-BAL101**).
:func:`purchase_target` is that rule, keyed by :class:`~._chart.ChartKey`,
its two targets :func:`booked_legs`, and :func:`is_transfer_leg` the shape test
its counter leg turns on.  A plan item a card counts from its own date books
through the same targets (task plan#4583), so it books where its movement will.

**Whether a movement books at all is not asked here** (finding plan#3294).
The read's loader hands over the DATED ones, a card purchase never among them
(:func:`app.services.cash_ledger.owner_cash_records`), and
:func:`~app.services.cash_ledger.movement_cash_leg` prices one whose parent
contributes to no balance at ``0.00``, which the read drops.  A function here,
``purchase_posts``, asked both again until plan task plan#4780 deleted it.

The rule lived in the stored ledger's writer's leaves (``_posting_purchases``
and ``_posting_write``) until plan task plan#2526 moved it here, so the read
summed the very legs the writer posted, and the rule outlived the writer when
plan task plan#3133 deleted it with what was the store's own: resolving each
key to a stored row, reading what it had posted, emitting the difference.

Reads the movement's account by its column (an identity-map hit for every
caller today) and writes nothing.
"""

from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.services.cash_ledger import movement_cash_leg
from app.services.transfer_legs import PlanItem, TransferLeg

from ._chart import (
    ChartKey,
    category_key,
    ledger_class_of,
    linked_key,
    transit_key,
)


def is_transfer_leg(parent) -> bool:
    """Return whether *parent* is one leg of a transfer.

    The ONE spelling of the ledger's shape dispatch (plan step
    ``balance:X-bi-6-3``, ruling **R-BAL101**): a transfer's movement books
    against the owner's transit account, and any other against its parent's
    category.

    **It asks what the parent IS, not a shadow's column** (leaf
    ``X-bi-6-4a``, ruling **R-BAL106**): every door handed the stored
    ledger's writer the parent
    :func:`app.services.transfer_legs.movement_parent` resolved, a plan row
    or a :class:`~app.services.transfer_legs.TransferLeg`, so no door of that
    writer reached a movement's parent through ``transaction.transfer_id``.
    One reader of the column remained beside it: the deploy resync's row
    selector kept shadow rows out of its ROW arm
    (the fold's ``_movements_of`` twin) until plan step ``X-bi-6-5`` deleted
    that exclusion and then the column.
    The loan ledger's stale-movement probe (``loan_posting_service._sync``)
    was a second until leaf ``X-bi-6-4b``, which gave it
    :func:`~app.services.transfer_legs.movement_parent`, and spelled that
    function's shadow chain as its own loader options until leaf
    ``X-bi-6-4d-1`` (ledger row **BAL-579**).  Through ``X-bi-6-3`` this was
    ``txn.transfer_id is not None`` over the shadow row itself.

    Args:
        parent: A movement's parent: a plan row or a transfer leg.

    Returns:
        ``True`` for a transfer leg.
    """
    return isinstance(parent, TransferLeg)


def purchase_target(entry, parent: PlanItem) -> dict[ChartKey, Decimal]:
    """Return a dated movement's two legs, debit-positive, by chart key.

    The ONE ledger target a row's family has (plan step
    ``balance:X-bi-4a``, ruling **R-BAL80**: a plan row books nothing of its
    own, so the row-level ``_settled_target`` this was the analog of is
    gone): ``{cash: leg, counter: -leg}``, summing to zero by construction,
    where
    ``leg`` is :func:`app.services.cash_ledger.movement_cash_leg` -- the
    movement's whole figure in its PARENT's direction (ruling **R-BAL35**).

    **Keyed by chart key, and it touches no stored chart row** (ruling
    plan#2518, plan task plan#2524): the cash leg names the movement's
    account's own line (:func:`~._chart.linked_key`), the
    counter leg the parent's category line or the owner's transit bucket.  It
    found the cash row and got or created the counter row as it went until
    that task; the stored ledger's writer resolved the keys at its emit step
    after it (``_posting_write.resolve_chart_targets``, until plan task
    plan#3133 deleted it), so the worked-out ledger reads this very rule and
    creates nothing.  It was the
    writer's private ``_posting_purchases._purchase_target`` until plan task
    plan#2526 moved it here, beside the read that sums it.
    A purchase against an envelope books ``{cash: -amount, category:
    +amount}`` exactly as it did; a paycheck's covering movement books
    ``{cash: +amount, category: -amount}`` into an INCOME-class counter
    account.  The direction was spelled here as ``-amount`` until that step,
    so an income parent could not be covered before it.

    **The counter leg is dispatched by the PARENT's shape, and that is the
    whole of what a transfer adds** (plan step ``balance:X-bi-6-3``, rulings
    **R-BAL45** and **R-BAL101**).  A transfer LEG's covering movement
    books its cash leg on the movement's account -- ``-figure`` on the
    from-side, ``+figure`` on the to-side, the side the leg's (leaf
    ``X-bi-6-4a``; the shadow's type through ``X-bi-6-3``), through the same
    producer -- against the owner's Transfers-in-transit
    account rather than a category: a transfer between two of the owner's
    accounts is neither income nor expense, which is why the purchase source
    with its category counter was REJECTED for it at R-BAL45.  Worked on the
    production restore's transfer 53 (``$1,910.95`` Checking -> Mortgage,
    both movements 2026-04-01): ``{Checking -1,910.95, Transit +1,910.95}``
    and ``{Mortgage +1,910.95, Transit -1,910.95}``, the transit account
    netting to zero once both sides have cleared and each side free to post
    on its own bank day when the days part (the mirror ``X-bi-6-4`` deletes).

    **There is no sign branch HERE, and that is what makes a REFUND work**
    (ruling **bank_import:R-II**).  The rule is arithmetic rather than a case
    analysis over the figure, so a NEGATIVE purchase passes through it
    correctly: at ``-28.29`` under an expense it emits ``{cash: +28.29,
    category: -28.29}``, money coming back and a contra-expense, which is
    exactly what a merchant credit is.  Measured end-to-end on a production
    clone before the constraint moved, against a ``+28.29`` control that
    produced the mirror image.

    **The counter leg is the PARENT's own category, in the parent's class**
    (ruling **R-FM**, developer 2026-08-15; the class since X-bi-3b by
    :func:`~._chart.ledger_class_of`).  A movement carries
    no category of its own, and the money it records is its parent's: booking
    it there recognises the expense or income in the right category on the
    day it happens.  Through ``X-bi-3e`` the parent's close then booked the
    remainder to the SAME account, so the two summed to the row's whole
    figure; since plan step ``balance:X-bi-4a`` the close books nothing, and
    a purchase not yet dated is in flight until it is (ruling **R-BAL77**).
    Rejected: booking it to Uncategorized until the close, which shows an
    open envelope's real spend as uncategorised on the income statement and
    makes every close write a reclassification pair.

    A re-category of the parent is therefore a re-category of its purchases:
    each purchase's counter leg is worked out from the parent's category as
    it stands, so its lines move with the parent and nothing is reversed.
    The stored ledger's sync read the OLD legs back and reversed them until
    plan task plan#3097 deleted the transaction doors' syncs.

    Args:
        entry: The purchase.  Its ``account_id`` is the account its money
            moved THROUGH -- its own, and free to differ from its parent's
            since plan step ``credit_card:CC-5-1`` (ruling **R-BAL75**: the
            ledger and the fold both read the movement's) --
            so the cash account is read straight off it: by the COLUMN,
            never the ``account`` relationship, because the seam re-points a
            covering movement by its column alone
            (``status_seam._covering``), and a relationship loaded before
            that would still name the old account.  The account is almost
            always in the session already (a plan row and a transfer each
            hold theirs, joined), so the read is an identity-map hit.
        parent: Its parent -- a plan row, or a transfer leg -- taken as an
            ARGUMENT rather than resolved here, so the caller that already
            holds it -- every caller does, through
            :func:`app.services.transfer_legs.movement_parent` -- pays no lazy
            load, and so every movement of one family is provably booked to
            one category.  Its ``user_id`` is the counter account's owner,
            the ONE home ``pay_calendar:C13-b`` gave a row's owner (a leg's is
            its transfer's), which the stored ledger's writer read when it
            resolved the keys (``_posting_write.emit_typed_source_deltas``,
            until plan task plan#3133 deleted it).

    Returns:
        ``{cash key: leg, counter key: -leg}``.
    """
    return booked_legs(
        db.session.get(Account, entry.account_id), parent,
        movement_cash_leg(parent, entry),
    )


def booked_legs(
    account: Account, parent: PlanItem, leg: Decimal,
) -> dict[ChartKey, Decimal]:
    """Return the two legs money moving through *account* under *parent* books.

    **The movement rule's targets, stated once for money recorded and money a
    card counts from its date** (task plan#4583, ruling plan#4578): ``leg`` on
    the account's own line (:func:`~._chart.linked_key`), and ``-leg`` on the
    counter *parent* names -- its category line in its class, or for a transfer
    leg the owner's Transfers in transit (:func:`is_transfer_leg`).  A dated
    movement books through it (:func:`purchase_target`), and so does each plan
    item a card counts from its own date (:func:`._worked_out._card_item_lines`),
    so a bill on the card books against the category its movement will once
    recorded, and a payment into the card against the transit line checking's
    leg settles.

    Args:
        account: The account the money moves through, whose line takes *leg*.
        parent: The plan row or transfer leg the money is booked under.
        leg: What it moves *account* by, debit-positive.

    Returns:
        ``{account's key: leg, counter key: -leg}``.
    """
    if is_transfer_leg(parent):
        counter = transit_key()
    else:
        counter = category_key(parent.category_id, ledger_class_of(parent))
    return {linked_key(account): leg, counter: -leg}
