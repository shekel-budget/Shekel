"""What a SET of purchases adds up to, and the figures an envelope's cell draws.

``entry_service``'s arithmetic half: how much is on a card, the percent
complete, and the builder of what the grid's cell and the phone card draw.  What
is spent, left or over is :mod:`app.services.planned_and_spent`'s, and the list
of purchases :mod:`._lines`'.

**The in-period CHECK is no longer here**, and it left at pay-calendar plan
step C4-a-3 (ruling **R-PC31**).  It was ``check_purchase_date_in_period``,
which reached through ``transaction.pay_period`` to compare a purchase against
the STORED ``end_date`` plan step **C4-c** dropped; the rule is now
:meth:`app.services.pay_calendar.DerivedPeriod.covers`, on the value that
DERIVES the span, so the containment test this module ran and the one every
period search runs are one spelling rather than two that agreed by hand.

**Nothing here writes**, which is why it is the leaf: the write doors
(:mod:`._doors`) read the reductions from here and nothing here reads them, so
the arrow runs one way and neither half can grow a cycle through the other.

**The sum of ALL of a row's purchases is NOT here**: it is
:func:`app.services.money_moved.spent_on`, below the cash and loan tiers, because
the settlement record needs it and a module under both cannot import this one.

Architecture:
  - No Flask imports.
  - All monetary arithmetic uses Decimal.
"""

from collections.abc import Iterable
from decimal import Decimal

from app.models.transaction import Transaction
from app.services.money_moved import Share, movement_figure_for
from app.services.movement_account import OwnerAccounts, purchase_card
from app.services.plan_parts import PartKey, PlanPart
from app.services.planned_and_spent import PlannedAndSpent
from app.services.transfer_legs import cell_key, parent_of
from app.utils.money import percent_complete


#: What the two HAND-ENTRY doors call the two directions a purchase can have.
#: Values, not display text: the add and edit forms post one of these and
#: :func:`purchase_amount` is what turns the pair into a stored figure.
CHARGE = "charge"
REFUND = "refund"


def purchase_amount(magnitude: Decimal, *, records_a_refund: bool) -> Decimal:
    """Return the figure a purchase STORES, from a magnitude and a direction.

    **The one composition of a purchase's sign from what a human stated**
    (developer ruling **bank_import:R-IK**, 2026-09-01, plan step
    ``bank_import:X-gj-2b-3``).  Ruling
    **bank_import:R-II** made a merchant credit a NEGATIVE purchase and moved
    positivity off the table onto the hand-entry door -- and the branch that
    did it then deleted the bound from the EDIT door too, because that form
    resubmits its amount box even when the owner only changed a date, so a
    stored refund could not be re-described while the box refused a negative.

    That left a typed ``-45.00`` booking a refund in silence: the projection
    moved by twice the figure, nothing on any screen said a refund had been
    recorded, and the identical keystroke on the ADD form was a 422.  **The
    remedy is that neither form can express a sign at all**: both bound the
    amount at ``>= 0.01`` and both carry a Charge/Refund control, and this is
    where the two become a figure.  A minus is not refused, it is
    unrepresentable -- which is what makes the bound structural rather than a
    fence somebody has to keep.

    **The bank-import door does NOT come through here**, and that is not an
    omission: a bank line arrives already signed, so
    ``statement_match._create._born_purchase`` converts it with
    ``-line.amount`` -- one expression, total over both directions.  Two
    different inputs, two conversions, each stated once.

    Args:
        magnitude: What the purchase cost, as a POSITIVE figure.  The schemas
            bound it at ``>= 0.01``; this asserts nothing and would happily
            negate a negative, because the bound belongs on the door that has
            an HTTP status to answer with.
        records_a_refund: Whether the owner said this money came BACK.

    Returns:
        The stored figure: *magnitude* negated for a refund, unchanged for a
        charge.
    """
    return -magnitude if records_a_refund else magnitude


def already_paid(row: Transaction) -> "Decimal | None":
    """Return what *row*'s payments come to, or ``None`` where it holds none.

    An envelope closed at a single amount holds one, and a purchase added to it counts on
    top of that amount (step#6239), so its list says the figure above the add form.
    """
    payments = row.payments
    return sum((share.moved for share in payments), Decimal("0.00")) if payments else None


def spent_on_a_card(recorded: Iterable[Share], owner: OwnerAccounts) -> Decimal:
    """Return how much of one envelope's spending is ON A CARD, for the cell's "on CC".

    **On a card is one rule** (task#3143,
    :func:`~app.services.movement_account.purchase_card`): a card other than the one
    its row lives on, which is where the CC tick files a purchase.  A ``$120.00`` tick
    in an ``$800.00`` envelope is ``120.00`` here, and the list marks that purchase.

    Args:
        recorded: What was recorded for the row, a payment beside its purchases among
            them (step#6239).
        owner: The row OWNER's accounts.

    Returns:
        Their sum in the row's own direction, ``Decimal("0")`` where none is on a card.
    """
    return sum(
        (
            movement_figure_for(share.plan, share.amount) for share in recorded
            if purchase_card(share.plan, owner.by_id[share.side.account_id]) is not None
        ),
        Decimal("0"),
    )


def build_entry_sums_dict(
    parts: Iterable[PlanPart],
    money: dict[int | tuple[int, int], PlannedAndSpent],
    owner: OwnerAccounts,
) -> dict[PartKey, dict]:
    """Build a {part.key: sums_dict} mapping for the parts that say how much is used.

    Used by grid routes and HTMX cell-render endpoints to pre-compute
    entry aggregates for the cell template.  A part is in it that holds
    purchases, or that is unpaid and holds a payment (step#6239: a bill paid
    $70.00 of $120.00), and the money set aside for one-time expenses is in it
    whether or not anything has used it (step#6129): it is drawn in words of
    its own, and what comes out of it is no purchase of its.

    **What was bought in the part's own paycheck** (step#6533,
    :class:`~app.services.plan_parts.PlanPart`), which is every purchase of the
    row while a row's money counts in one paycheck.

    **Over the row's PURCHASES, never its whole family** (plan step
    ``balance:X-bi-3e-2``, ruling **R-BAL68**): the payment the status seam
    writes at a manual-branch close is recorded for the row
    too, and it is not something the owner spent.  Read over both,
    a settled envelope closed at the door with no purchases showed its own
    close as one purchase (8 such rows on production, `$794.79`), and a
    reverted one would show the withdrawn close under a Projected row.

    The dict carries ``left``, ``over`` and ``over_budget`` so the grid cell
    template renders without inline Jinja arithmetic (E-16 / MED-04).  They and
    ``total`` are read off one
    :class:`~app.services.planned_and_spent.PlannedAndSpent` (step#6232), the
    value the forecast and the dashboard's bill row read, so the cell cannot
    say one thing is left while the balance holds back another.

    **The figures arrive as an ARGUMENT** (plan step X-au-c2b).  The base was read here
    as ``txn.estimated_amount``, the COLUMN -- and under the amount model a
    derived row stores none, so that read would meet a ``None`` in a
    subtraction on a live screen at the first per-kind cutover.  The caller
    resolves its whole row set ONCE through
    :func:`~app.services.cash_ledger.money_by_key` and hands the map down, so
    the cell's numerator, its denominator and the balance row beside it are one
    figure rather than three reads that agree by luck.

    No write and no database access: a part holds what was recorded.

    Args:
        parts: What a screen draws, transfer sides included: a side holds no
            purchase, so it is in no answer.
        money: ``{cell_key: PlannedAndSpent}`` covering every plan in
            *parts*, from the caller's one
            :func:`~app.services.cash_ledger.money_by_key` call.  Indexed with
            ``[]``: a row missing from it is a caller that priced a different
            set, and a default here would be a fabricated budget.
        owner: The rows' OWNER's accounts, whoever is looking (ruling
            **R-CC11**), which say what is on a card.

    Returns:
        dict mapping each part's key to {"credit": Decimal, "total": Decimal,
        "used": Decimal, "is_used": bool, "count": int, "payments": int,
        "budget": Decimal, "left": Decimal, "over": Decimal,
        "over_budget": bool, "pct": Decimal, "set_aside": bool}, the
        ``credit`` what of ``total`` is on a card, which the cell's title and the
        phone card's label say is "on CC" (:func:`spent_on_a_card`,
        task#3143).  ``total`` is its own purchases and any payment beside them, the
        amount an envelope was closed at (step#6239), ``used`` that and what
        one-time expenses took from it, and ``is_used`` whether there is any of
        either; ``set_aside`` says it is the money they come out of.  ``count``
        is how many purchases it holds and ``payments`` how many payments.
        Empty dict if no part is in it.  ``pct`` is the used-to-estimate ratio clamped
        to [0, 100] via :func:`pct_complete`; it drives the mobile
        progress-bar's ``data-progress-pct`` attribute on the unified
        ``render_row_card`` macro per mobile-first v3 plan Commit 13.
    """
    result: dict[PartKey, dict] = {}
    for part in parts:
        purchases = part.purchases
        set_aside = parent_of(part.item).takes_one_time_expenses
        if purchases or set_aside or (part.recorded and part.settled is None):
            here = part.against(money[cell_key(part.item)])
            result[part.key] = {
                "credit": spent_on_a_card(part.recorded, owner),
                "total": here.spent,
                "used": here.used,
                "is_used": bool(part.recorded) or here.taken != 0,
                "count": len(purchases),
                "payments": len(part.recorded) - len(purchases),
                "budget": here.planned,
                "left": here.left,
                "over": here.over,
                "over_budget": here.over > 0,
                "pct": pct_complete(here.used, here.planned),
                "set_aside": set_aside,
            }
    return result


def pct_complete(total: Decimal, target: Decimal) -> Decimal:
    """Compute percent complete, clamped to [0, 100].

    Feeds the entry-tracking progress-bar widths on the companion
    transaction card (and any other surface that needs an entry
    aggregate as a percentage of its declared budget base).  Returns a
    Decimal so money math never crosses the Decimal/float boundary at
    the route layer (MED-04 / E-16): the companion route used to
    ``float(total / estimated * Decimal("100"))`` inline, which violated
    the "money math is service-layer Decimal, not route-layer float"
    standard.  Thin domain-named wrapper over
    :func:`app.utils.money.percent_complete` -- the single numeric
    contract the dashboard and companion progress surfaces both share.

    The two-decimal-place result is safe to render as-is in CSS width
    values: ``data-progress-pct="55.50"`` is parsed by
    ``app/static/js/progress_bar.js`` via ``parseFloat`` before being
    applied as an inline width, and CSS itself accepts the decimal
    notation in ``%`` values.

    Args:
        total: Sum of entries against the budgeted line.  **It can be
            NEGATIVE since ruling bank_import:R-II** -- an envelope whose
            refunds exceeded its purchases -- which makes
            :func:`~app.utils.money.percent_complete`'s negative-ratio arm
            reachable where it was not.  ``0`` is the right answer and the
            arm was censused and kept at plan step ``bank_import:X-gj-2b-3``:
            this drives a progress BAR's width, a bar cannot be negative, and
            the figure it sits beside is rendered unclamped.
        target: Budgeted estimated amount.  If <= 0 the function
            returns ``Decimal("0")`` rather than dividing by zero or
            producing a misleading negative percentage.

    Returns:
        Decimal in [0, 100] quantised to two decimal places when the
        guard does not fire; ``Decimal("0")`` when ``target <= 0``.
    """
    return percent_complete(total, target)
