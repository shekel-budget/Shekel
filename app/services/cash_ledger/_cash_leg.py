"""What one row MOVES through its cash account, as against what it is worth.

The confirmed-cash-effect family, extracted from :mod:`._amounts` at plan step
``bank_import:X-f6a-2`` when a second consumer arrived and pushed that module
past its 1,000-line ceiling.  **The cut is a subject rather than a size**: its
neighbour answers *what is this row worth* -- a valuation composing an amount
with an entered actual, an excluded status, a soft delete and an envelope's
purchases -- and these answer the narrower question *how much of it actually
crosses this bank account*.

**What money that MOVED is worth is not here**: it is
:func:`app.services.money_moved.movement_cash_leg` since step#6231, below the
loan packages, which need it and which this package imports.  The direction rule
is that package's too (:func:`app.services.money_moved.signed_by_type`), read here
for what a planned row would move.

**A SETTLED ROW's own leg has NO reader since plan step ``balance:X-bi-4a``**
(rulings **R-BAL77**, **R-BAL80**, **R-BAL81**).  The cash walk and the
ledger read a settled row's money as its MOVEMENTS and nothing else,
and the statement matcher prices a settled row at what its covering movement
moves (``status_seam.covered_cash_leg``, ruling **R-BAL81**).  Through
``X-bi-3e`` all of them read the row's leg, one rule in one expression --
``gross - Sigma(card entries) - Sigma(already-dated purchases)``, signed by
type -- which was zero for every covered bill and paycheck by ruling
**R-FM**'s identity and, for a ``purchases``-basis envelope, its un-dated
purchases booked on the close day; the matcher kept that spelling
(``settled_cash_leg``) for one step longer, offering an envelope ROW priced
at its un-dated purchases beside the purchases themselves, and accepting the
row dated a day the fold no longer read.  Those purchases are movements in
flight now, the row books nothing, and the function is deleted.  What
remains of the row-leg family here is :func:`cash_leg_of` -- the matcher's
pricing of a PROJECTED row that holds no purchases, what the bank would see
if the row it names settled -- and :func:`off_statement_sum` with its two
terms, the reconcile panel's cash figure beside the booked one and the
matcher's corrected figure for a line, all ``bank_import``'s questions.

**The subtracted terms are why the row-leg family existed at all.**  A
purchase carrying a recorded bank posting day is already a cash movement of
its own on its own day (ruling **R-FM**, plan step ``balance:X-f3b``) -- so
an envelope's close booked only the remainder, or the same dollars left the
account twice.  That was measured: entry 89 (`$12.79`, taken by the bank on
2026-08-12) was being taken a second time by its envelope's 08-13 close,
reading the whole of that day `$12.79` low (finding **N-274**).  The other
term arrived with the first door that files a purchase on another account
than its row's (plan step ``credit_card:CC-5-2``): a card swipe in a
checking envelope is a movement on the CARD, and checking's statement never
shows it.  A third, the old CC flag's (a card purchase on checking that left
later through its own CC Payback row), went with the flag's last line at
step#1034, which put each such purchase on the card (ruling#5552,
finding#2975).

**Where ``gross`` comes from is the CALLER'S, and it must be.**  A projected
row is worth what settling it would book, which is
``transaction_service.settle_amounts_by_key``'s answer for its parent -- the
row, or a transfer leg's transfer (**ruling#1983**).  Asking this
module to resolve it would put the settle verbs' own composition in a second
place, and it cannot import it without a cycle.

Services-boundary discipline: pure per-row reads.  No query, no clock, no Flask
import, no write.
"""

from __future__ import annotations

from decimal import Decimal

from app.models.transaction import Transaction
from app.services.money_moved import (
    Share,
    movement_figure_for,
    share_of,
    signed_by_type,
)
from app.utils.balance_predicates import is_balance_contributing


def posted_purchase_sum(txn: Transaction) -> Decimal:
    """Return the sum of a transaction's purchases that have ALREADY posted.

    The ``Sigma(posted debit purchases)`` term ruling **R-FM** adds to the
    confirmed cash effect (plan step X-f3b).  A purchase carrying a recorded
    bank posting day books its OWN cash leg on its OWN day
    (:func:`app.services.money_moved.moved_on`), so a row's leg priced beside it
    must leave it out or the same dollars are counted twice.

    A plain transaction has no entries, so this is ``Decimal("0")`` and the
    effect collapses to ``effective_amount``.

    **PUBLIC for the reconcile panel** (finding **N-226**, plan step X-f2-c3):
    it prints what the STATEMENT will show for a tick beside what the tick
    BOOKS, and those differ by exactly :func:`off_statement_sum`'s two terms.
    It takes this one rather than asking whether a purchase has a bank day a
    second time, so a change to what "already posted" means cannot leave the
    panel saying the old thing.

    **It reads the row's PURCHASES, not its family, and through plan step
    ``balance:X-bi-4a``'s first cut it did not** (ruling **R-BAL68**: a
    reader that means the purchases asks for them; the seam's covering
    movement is not one).  Over ``entries`` this summed a settled bill's own
    covering movement -- dated, debit, and exactly the row's figure -- as a
    purchase that had posted.  Through ``X-bi-3e`` that was load-bearing:
    ``settled_cash_leg`` subtracted it from the recorded figure, which is how
    a covered bill's own leg read zero (ruling **R-FM**'s identity) and the
    reason R-BAL68's re-point passed this module by.  With that leg deleted
    (ruling **R-BAL81**) the term had one reader left that could meet a
    settled row -- the matcher's corrected figure for a near-miss line,
    ``_landing.corrected_figure`` = ``|bank| + off_statement_sum`` -- and
    there it doubled: a `$178.32` bill covered on 01-09, matched to the
    bank's `-178.29`, booked `356.61` onto its own movement and the accept
    door's post-apply check refused the act as one that moved its own row
    (finding **BAL-523**; measured 2026-09-18 on production's own release
    through the settle door, and confirmed by the developer on the reconcile
    screen the same evening).  That reader's term is deleted with the fix;
    this sum reads the purchases for the one reader it has left.

    **And on the ROW's account** (plan step ``credit_card:CC-5-2``).  A
    purchase whose money moved through another account is
    :func:`elsewhere_purchase_sum`'s whatever its posting day says: dated or
    not, its cash never crossed this account, and counting a posted card
    swipe here as well would take it out of the reconcile panel's cash figure
    twice.  The two terms of :func:`off_statement_sum` partition the row's
    purchases by construction -- the account, then the day -- so no purchase
    is in both.

    Args:
        txn: The transaction whose posted purchases to sum.

    Returns:
        What the transaction's purchases on its own account that the bank has
        taken come to, as a ``Decimal`` (``Decimal("0")`` when there are none).
    """
    return _come_to(txn, [
        share for share in _bought_for(txn)
        if not _moves_elsewhere(txn, share) and share.side.bank_day is not None
    ])


def elsewhere_purchase_sum(txn: Transaction) -> Decimal:
    """Return the sum of a transaction's purchases whose money moved ELSEWHERE.

    The account-keyed term (plan step ``credit_card:CC-5-2``, rulings
    **R-CC15** and **R-BAL75**): a purchase naming an account other than its
    row's -- a card swipe recorded in a checking envelope -- is a movement on
    THAT account.  Its row's statement never shows it, so the reconcile
    panel's cash figure leaves it out.  The old CC flag was a second spelling
    of this fact, for lines that carried it with no account of their own,
    until step#1034 put each on the card (ruling#5552) and deleted the flag's
    term (finding#2975).

    **It reads the row's PURCHASES, not its family** (ruling **R-BAL68**), as
    its sibling does.  The seam writes a covering movement on the TENDER
    since ``CC-5-3`` (the row's own account unless the owner named another,
    ruling **R-CC15**), which is never a purchase, and no reconcile offer
    holds a settled row with a covering movement anyway.

    Args:
        txn: The transaction whose purchases to sum.

    Returns:
        What the transaction's purchases on any account but its own come to, as
        a ``Decimal`` (``Decimal("0")`` when there are none).
    """
    return _come_to(txn, [
        share for share in _bought_for(txn) if _moves_elsewhere(txn, share)
    ])


def _bought_for(txn: Transaction) -> list[Share]:
    """Return the purchases recorded against *txn* as money that moved."""
    return [share_of(entry) for entry in txn.purchases]


def _come_to(txn: Transaction, shares: list[Share]) -> Decimal:
    """Return what *shares* of *txn* come to as its budget counts them: a purchase adds."""
    return sum(
        (movement_figure_for(txn, share.amount) for share in shares), Decimal("0"),
    )


def _moves_elsewhere(txn: Transaction, share: Share) -> bool:
    """Return whether *share*'s money is NOT on its row's account.

    The ONE predicate :func:`off_statement_sum`'s two terms partition on: an
    account of the purchase's own that differs from the row's (plan step
    ``credit_card:CC-5-2``).  :func:`elsewhere_purchase_sum` sums the
    purchases it holds for and :func:`posted_purchase_sum` reads its
    complement, so the second term is exactly the rest.  The old CC flag was
    its other arm until step#1034 (finding#2975).
    """
    return share.side.account_id != txn.account_id


def off_statement_sum(txn) -> Decimal:
    """Return what *txn* BOOKS but does not move through its cash account.

    The two terms a row can carry that never reach this account's
    statement, stated once for the reconcile panel's cash figure beside the
    booked one (``reconcile_service._transactions``), its one reader since
    the matcher's corrected figure dropped it (finding **BAL-523**; the
    row-leg family read it through ``X-bi-3e``):

    * a purchase whose money moved through ANOTHER account than the row's
      (plan step ``credit_card:CC-5-2``, ruling **R-CC15**) -- a card swipe
      recorded in a checking envelope, which the card's statement shows and
      checking's never will;
    * a purchase on this account whose bank posting day is already recorded,
      whose cash left on its own day and is a movement of its own in the
      ledger (ruling **R-FM**, plan step ``balance:X-f3b``).

    **The two PARTITION the row's purchases** (:func:`_moves_elsewhere`):
    the account, else the day -- so a posted card swipe is counted once, by
    the account term, and the sum cannot double a purchase whatever
    combination a row holds.

    Both are read over the row's PURCHASES (ruling **R-BAL68**), so a
    settled row's covering movement is in none; and no row the statement
    matcher prices holds a purchase (ruling **R-BAL78** makes a stated figure
    beside purchases unrepresentable, and a row settling from its purchases
    is worth ``0`` to the offer under ruling **R-BAL81**), so for the
    matcher's corrected figure this is ``0.00`` by construction.  The
    reconcile panel, which offers a Projected envelope holding purchases, is
    the reader it is not zero for.

    Args:
        txn: The row, with ``entries`` loaded.

    Returns:
        Their sum, ``0.00`` for the ordinary row that carries neither.
    """
    return elsewhere_purchase_sum(txn) + posted_purchase_sum(txn)


def cash_leg_of(txn, gross: Decimal) -> Decimal:
    """Return the signed cash a PROJECTED *txn* would move settling at *gross*.

    The one sign rule for a ROW -- *gross, signed by the transaction TYPE*
    (``+`` income, ``-`` expense) -- behind the contributing gate: a Cancelled
    or soft-deleted row will settle at nothing, so it is worth ``0.00``
    whatever *gross* says.  That is a question about a PLAN, and
    :func:`app.services.money_moved.movement_cash_leg`, which values money that
    has moved, does not ask it.  Its one caller is the statement
    matcher (``statement_match._settle_price.settle_prices``, plan step
    ``bank_import:X-f6a-2``),
    which must compare a bank line against what the app would move if the
    Projected row it names settled -- and which asks this ONLY of a row that
    does not settle from its purchases (``transaction_service.
    settles_from_entries``, the verb's own predicate): such a row's purchases
    are the candidates and the row is worth ``0`` to the offer (ruling
    **R-BAL81**).  A row that reaches here therefore holds no purchase, so
    the two off-statement terms :func:`off_statement_sum` states are ``0``
    for it by construction; this subtracted them anyway through ``X-bi-4a``'s
    first cut, a term no caller could observe, and was
    ``settled_cash_leg`` with its first term supplied until that function
    lost its last reader.

    Args:
        txn: The row being valued.
        gross: What the row would book.

    Returns:
        The signed cash effect, ``0.00`` for a non-contributing row.
    """
    if not is_balance_contributing(txn):
        return Decimal("0.00")
    return signed_by_type(txn, gross)
