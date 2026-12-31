"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_match/test_create.py``, moved verbatim by ``tools/split``.
"""

from app.extensions import db
from app.services import statement_match, transaction_service
from app.services.balance_at import BalanceContext
from app.services.statement_match import AddPass, PurchaseCreation
from app.services.statement_match import _create
from tests._filed_lines import answered
from tests._ledger_rows import a_purchase, a_transaction
from tests._review_pass import a_scope


def _closed_from_purchases(seed_user, *, name="Groceries", amount="500.00",
                           purchase="120.00", period=None):
    """Return an envelope CLOSED at the sum of its own purchases.

    The state 29 of the developer's 37 closed envelopes are in, and the only
    settled state a new purchase may be added to: a ``purchases`` settlement
    stores no figure, so the row's cost IS its entries and a new one raises it
    by exactly its own amount.

    Args:
        seed_user: The seeded user bundle.
        name: The envelope's name.
        amount: Its budget.
        purchase: The one purchase it closes at.
        period: The pay period to file it under.

    Returns:
        The settled :class:`~app.models.transaction.Transaction`.
    """
    envelope = a_transaction(
        seed_user, name=name, amount=amount, is_envelope=True, period=period,
    )
    a_purchase(seed_user, envelope, amount=purchase, description="Walmart")
    transaction_service.settle_from_entries(envelope)
    db.session.flush()
    return envelope


def _offerable(seed_user):
    """Return the destinations the screen may offer RIGHT NOW.

    Two producers rather than one since plan step **X-f6a-3c-2**, and the split
    is the point:
    :func:`~app.services.statement_match.destinations_for` answers what the
    account COULD offer, which does not change while a review pass runs, and
    :func:`~app.services.statement_match.current_destinations` re-asks each
    row as it stands now, which is exactly what the pass changes.  A screen
    and a write door both narrow the first by the second -- which is what stops
    a shared, once-derived offer set handing a pass's fourth item an envelope
    its third has just settled.

    Args:
        seed_user: The seeded user bundle.

    Returns:
        The offerable :class:`~app.services.statement_match.PurchaseDestination`
        values.
    """
    return statement_match.current_destinations(
        statement_match.destinations_for(
            (seed_user["account"].id,),
            BalanceContext.build(seed_user["user"].id),
        ),
    )


def _record(seed_user, line, minted=None, filed_at_import=False, **destination):
    """Record *line* as a purchase, into whichever destination is named.

    Args:
        seed_user: The seeded user bundle.
        line: The recorded bank line to record.
        minted: What this REQUEST has already created.  ``None`` gives each
            call its OWN empty registry, which is the HAND path -- one line,
            one request -- and is what every case in this package means unless
            it says
            otherwise.  A case about a SWEEP passes one registry to several
            calls, because that is what one press is.
        filed_at_import: Which consent this act had (ruling **R-GT**).
            **Defaulted here and NOT on the pass the door takes**
            (:class:`~app.services.statement_match.AddPass`), which has no
            default, so no writer can claim consent by omission, and a HELPER
            that spelled it at 40 call sites would say nothing at any of them.
            Every case in this package is the review screen's own destination
            select unless it says otherwise, which is ``False``.
        **destination: The ``PurchaseCreation`` destination fields.

    Returns:
        The :class:`~app.services.statement_match.CreatedPurchase`.
    """
    # DERIVED HERE, so every call sees the rows and the answers this test has
    # staged: a helper handing the door an empty ``CreationBars`` would make
    # every case in this package blind to ruling R-GJ's refusal.
    scope = a_scope(seed_user)
    (creation,) = answered(
        scope, PurchaseCreation(line_id=line.id, **destination),
    )
    return statement_match.create_purchase_from_line(
        creation,
        AddPass.after_the_matches(scope, filed_at_import=filed_at_import),
        minted if minted is not None else _create.MintedEnvelopes.none_yet(),
    )
