"""the old Credit rows go on the card, and the CC Payback rows go

Revision ID: 3dc073ccf390
Revises: e11ecf940de6
Create Date: 2026-12-21
Review: Josh, 2026-12-21 (ruling#5552: the CC Payback rows are deleted and the
old Credit rows become the card's history; ruling#5573: the release converts
them, and refuses to install until the card exists)

**step#1034's first migration** (its task#5583), under **ruling#5552** (the
old Credit rows become the card's history: the CC Payback rows go, and the
real card payments take their place) and **ruling#5573** (the release that
ships it converts them, and refuses to install until the card exists)::

    budget.transactions          each row in status Credit  -> Paid, dated, its
                                                               payment on the card
                                 each such row deleted      -> Paid, dated, still
                                                               deleted, no payment
                                 each CC Payback row        -> DELETED
    budget.transaction_entries   +1 covering movement on the card per Credit row
                                 each purchase ticked CC    -> on the card, its flag
                                                               and payback link gone
                                 each CC Payback's movement -> DELETED

**What the old shape is.**  Before a card could be an account, "this went on
the card, and checking paid the card later" was stored as a row in status
Credit that moves no money plus a "Credit Card: Payback" row in a later
paycheck naming it (``transactions.credit_payback_for_id``), and as envelope
purchases carrying ``transaction_entries.is_credit``, repaid by one payback per
envelope (``credit_payback_id``).  step#1033 stores the same fact as the
movement's account: a Credit press settles the row Paid with its payment on the
card (``transaction_service._credit.mark_as_credit``), and a purchase ticked CC
is filed on the card (``entry_service._details.tick_edit``); the card's one
payment transfer pays it.  The payback was a stand-in for a card payment it
never matched.  This revision writes the old rows in the new shape and deletes
the paybacks; step#1034's later migrations record the real payments and drop
the old columns.

**By a TOTAL RULE and nothing else** (ruling **R-BAL40**'s shape, migration
``ad573b07bede``'s precedent): every value written is a function of stored
facts, and no row asks for a judgment.  Per row in status Credit its owner has
not deleted, priced by its one live CC Payback, what a Credit press writes::

    status_id              = Paid     (the settled status an expense takes;
                                       the old press refused income)
    settled_on             = its CREDIT DAY (below)
    settled_day_basis_id   = entered  (the press is the owner's word that the
                                       money went on the card,
                                       ``_card_day.credit_settle_day``)

    and ONE covering movement:
    account_id             = the owner's card
    owner_id, user_id      = the row's owner (the seam records on its behalf)
    amount                 = the payback's figure: what its payment moved where
                             it is settled, its plan where it is not
    figure_source_id       = that payment's own source where it is settled;
                             ``resolved`` where not, as the press priced it
    description            = the row's name
    purchased_on           = settled_on = the credit day, on ``entered``
    reconciled_by_id       = NULL     (no card statement has shown it)
    covers_settlement      = true, is_credit = false

**The CREDIT DAY is the Credit press's** (``transaction_service._card_day
.credit_day``), restated here because a migration imports nothing from
``app``: the row's own date, and the owner's today (America/New_York,
``app.utils.dates.DISPLAY_TIMEZONE``) while that has not come.  The old press
recorded no day at all, so the day the new press would give the row is the
total rule's answer.  The press reads a row with no date as its paycheck's
first day, and that arm is not restated because no row converted here is
undated: a row naming no definition is a CC Payback
(``ck_transactions_one_pricing_link``), a payback in status Credit is refused
below, and a row naming a definition carries its date
(``ck_transactions_template_row_needs_due_date``).

**The payback's figure is what the old shape said went on the card.**  It is a
copy of the row's price taken when Credit was pressed, and where the payback was
paid, the figure that payment recorded.  Measured on the production restore
below, every converted row's own plan price (its stored figure, or its
definition's amount on its date) equals it, and every paid payback of one
carries a ``resolved`` figure.

**A row in status Credit that its owner DELETED** goes to the same status, day
and basis, and holds no payment.  Deleting one occurrence of a recurring item
hides its row and keeps it (``transaction_service._delete``'s soft arm), so the
schedule does not put it back; the old door left it in status Credit and
deleted its payback.  A row pressed Credit today is Paid, and the same delete
takes its payment off the books, so Paid, dated and holding nothing is what
that door leaves.  Nothing goes on the card for it, so it asks for no card and
no payback, and it counts in no balance before or after.

Per purchase carrying the CC flag, what the CC tick writes when it moves a
purchase onto the card (``tick_edit``, its posting day voided by
``_details.settle_day_after_move``)::

    account_id             = the owner's card
    is_credit              = false
    credit_payback_id      = NULL
    settled_on, settled_day_basis_id, reconciled_by_id = NULL
                             (a day the envelope's account recorded is no fact
                             about the card's; the purchase is in flight on the
                             card from its own date until the card's
                             statement shows it)

Its envelope stays settled at the same figure: an envelope settled from its
purchases is worth their sum, whatever account each is on.

Per CC Payback row (every row naming ``credit_payback_for_id``, a soft-deleted
one included): deleted, every movement filed under it first, and with each the
statement link it carried.  A purchase still linked to one through
``credit_payback_id`` is cleared by that key's ``ON DELETE SET NULL``.

**Fail-closed, before any write.**  Each refusal names its rows and the repair:

* an owner of an old row holding not exactly one active credit card
  (``ref.account_types.has_revolving_credit``): the rows go on THE card, which
  must exist first (ruling#5573), and with two the conversion cannot say which
  card the money went on;
* a Credit row, not deleted, holding no live payback
  (``uq_transactions_credit_payback_unique`` admits at most one, so this is
  "exactly one");
* a Credit row holding a movement of its own: a row Paid, set back to
  Projected and then pressed Credit keeps its payment (ruling **R-BAL61**),
  and choosing between that figure and the payback's is a judgment;
* a payback that is itself in status Credit: a chain, whose deeper payback
  this would delete with no movement in its place;
* a Credit row whose payback records no figure, or ``$0.00``: nothing went on
  the card, and a movement of nothing is not one (``amount <> 0``);
* a day on or before the books of the account it lands on: the credit day on
  the card and on the row's own account (a deleted row's on its own account
  alone), a flagged purchase's own date on the card.  Asked through
  ``budget.books_hold`` and ``budget.account_books_opened_on``, the comparison
  the books-boundary triggers ask, so this refuses in words what a COMMIT would
  refuse;
* a statement match naming a payback, a payback's movement or a flagged
  purchase: the conversion deletes or moves what each names, and the keys of
  ``budget.statement_match_members`` / ``statement_match_creations`` refuse
  both or cascade them away unsaid.

**A database with no old rows passes untouched**: every refusal and every write
reads none, so a fresh database, and every test database, migrates as before.

**Proved after the write, and refused if false**: no row is left in status
Credit, no purchase carries the flag or a payback link and no CC Payback row is
left; each converted row is Paid on its day holding exactly one movement, the
covering one, on its card at its figure; each deleted one is Paid on its day,
deleted still, holding no movement; each moved purchase is on its card,
unflagged and undated.

**The books-boundary triggers' events are fired here.**  Those triggers are
``DEFERRABLE INITIALLY DEFERRED`` (``app.opening_infrastructure._movement``),
so every settled write above queues an event for COMMIT, and PostgreSQL refuses
``ALTER TABLE`` on a table holding pending events.  Every migration of a deploy
runs in ONE transaction (``migrations/env.py``), and step#1034's later
migrations alter both tables.  So the upgrade sets the trigger IMMEDIATE, which
checks the queued events at once, and DEFERRED again, as it was declared.

**Measured** on a restore of production's dump of 2026-12-21, migrated to the
revision below: with no card the upgrade refused, naming the owner; with the
card added through ``account_service.create_account`` as ruling#5572 states,
every refusal held no row, the conversion wrote every old row and left none,
and each converted row's day, figure and source matched its payback's on the
copy before the upgrade, row for row.  An ``ALTER TABLE budget.transactions``
after the conversion in the same transaction was refused for pending trigger
events without the two ``SET CONSTRAINTS`` and legal with them.  The figures
are in the lane's record, not here: this repository is public.

**The downgrade refuses.**  Nothing stored after the upgrade says which rows
were Credit, which purchases carried the flag, or what each payback was and
when it was paid, so no SQL can re-derive them from the budget.  The
pre-deploy dump is the restore; by hand, :data:`HAND_REVERT_SQL` puts back
every row the upgrade wrote, as ``system.audit_log`` recorded it before.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "3dc073ccf390"
down_revision = "e11ecf940de6"
branch_labels = None
depends_on = None


def _ref_id(table: str, name: str) -> str:
    """Return a scalar subquery for one ``ref`` row's id by its NAME.

    A migration resolves a ref row by its name because the id is assigned by
    the sequence and differs between databases; application code never does
    this (``app.ref_cache`` is that door).

    Args:
        table: The ``ref`` table, unqualified.
        name: The row's ``name``.

    Returns:
        The parenthesised subquery.
    """
    return f"(SELECT id FROM ref.{table} WHERE name = '{name}')"


_CREDIT = _ref_id("statuses", "Credit")
_PAID = _ref_id("statuses", "Paid")
_ENTERED = _ref_id("settled_day_bases", "entered")
_RESOLVED = _ref_id("movement_figure_sources", "resolved")

#: The owner's civil today, as ``app.utils.dates.display_today`` reads it.
_TODAY = "(now() AT TIME ZONE 'America/New_York')::date"

#: A row in status Credit whose money goes on the card: one its owner has not
#: deleted.  A deleted one is :data:`_DELETED_CREDIT_SQL`'s (module docstring).
_LIVE_CREDIT = f"t.status_id = {_CREDIT} AND NOT t.is_deleted"

#: Every owner who needs the card: whoever holds such a row or a purchase
#: carrying the CC flag.  A purchase's owner is ``owner_id``, the row's
#: (``fk_transaction_entries_owner_transaction``), never ``user_id``, its author.
_OLD_ROW_OWNERS = (
    f"SELECT t.user_id AS owner_id FROM budget.transactions t "
    f"WHERE {_LIVE_CREDIT} "
    "UNION "
    "SELECT e.owner_id FROM budget.transaction_entries e WHERE e.is_credit"
)

#: Each owner's active credit cards: what ``movement_account.owner_accounts``
#: reads as the owner's cards.
_ACTIVE_CARDS = (
    "SELECT a.id AS card_id, a.user_id AS owner_id FROM budget.accounts a "
    "JOIN ref.account_types k ON k.id = a.account_type_id "
    "WHERE k.has_revolving_credit AND a.is_active"
)

_OWNERS_WITHOUT_ONE_CARD_SQL = (
    f"SELECT o.owner_id FROM ({_OLD_ROW_OWNERS}) o "
    f"LEFT JOIN ({_ACTIVE_CARDS}) c ON c.owner_id = o.owner_id "
    "GROUP BY o.owner_id HAVING COUNT(c.card_id) <> 1 ORDER BY o.owner_id"
)

_LIVE_PAYBACK_OF_T = (
    "SELECT 1 FROM budget.transactions b "
    "WHERE b.credit_payback_for_id = t.id AND NOT b.is_deleted"
)

_PAYBACKLESS_SQL = (
    f"SELECT t.id FROM budget.transactions t WHERE {_LIVE_CREDIT} "
    f"AND NOT EXISTS ({_LIVE_PAYBACK_OF_T}) ORDER BY t.id"
)

_HOLDING_A_MOVEMENT_SQL = (
    f"SELECT t.id FROM budget.transactions t WHERE t.status_id = {_CREDIT} "
    "AND EXISTS (SELECT 1 FROM budget.transaction_entries e "
    "            WHERE e.transaction_id = t.id) ORDER BY t.id"
)

_CREDIT_PAYBACKS_SQL = (
    "SELECT b.id FROM budget.transactions b "
    f"WHERE b.credit_payback_for_id IS NOT NULL AND b.status_id = {_CREDIT} "
    "ORDER BY b.id"
)

#: Each live Credit row with its owner's card, its live payback, that payback's
#: status and its covering movement where it holds one.  Read only once the
#: refusals above have run, so the card join finds exactly one card and the
#: payback join exactly one payback per row.
_CREDIT_ROWS_FROM = (
    "FROM budget.transactions t "
    f"JOIN ({_ACTIVE_CARDS}) c ON c.owner_id = t.user_id "
    "JOIN budget.transactions b "
    "  ON b.credit_payback_for_id = t.id AND NOT b.is_deleted "
    "JOIN ref.statuses bs ON bs.id = b.status_id "
    "LEFT JOIN budget.transaction_entries m "
    "  ON m.transaction_id = b.id AND m.covers_settlement "
    f"WHERE {_LIVE_CREDIT}"
)

#: What went on the card: what the payback's payment moved where the payback is
#: settled, its plan where it is not.
_FIGURE = "CASE WHEN bs.is_settled THEN m.amount ELSE b.estimated_amount END"

#: Who wrote that figure: the payment's own source, or the press's ``resolved``.
_FIGURE_SOURCE = (
    f"CASE WHEN bs.is_settled THEN m.figure_source_id ELSE {_RESOLVED} END"
)

#: The Credit press's day (``transaction_service._card_day.credit_day``) for
#: a row with a date, which every row converted here is (module docstring).
_CREDIT_DAY = f"LEAST(t.due_date, {_TODAY})"

#: Each Credit row its owner deleted, with the day it is Paid on.
_DELETED_CREDIT_SQL = (
    f"SELECT t.id, {_CREDIT_DAY} AS day FROM budget.transactions t "
    f"WHERE t.status_id = {_CREDIT} AND t.is_deleted ORDER BY t.id"
)

_FIGURELESS_SQL = (
    f"SELECT t.id {_CREDIT_ROWS_FROM} "
    f"AND COALESCE({_FIGURE}, 0) = 0 ORDER BY t.id"
)


def _outside_books(account: str, day: str) -> str:
    """Return the predicate "*day* is on or before *account*'s books open".

    The books-boundary triggers' own comparison (``budget.books_hold``) of the
    day their own function says the books open, so this refuses exactly what a
    COMMIT would.  An account with no opening record bounds nothing there
    (``IS FALSE`` reads that NULL as no refusal), as it does in the trigger.

    Args:
        account: The SQL expression for the account's id.
        day: The SQL expression for the day.

    Returns:
        The predicate.
    """
    return (
        f"budget.books_hold(budget.account_books_opened_on({account}), {day}) "
        "IS FALSE"
    )


#: A deleted row is asked of its own account alone: it is dated there, and
#: puts nothing on the card.
_ROWS_OUTSIDE_BOOKS_SQL = (
    f"SELECT t.id FROM budget.transactions t WHERE t.status_id = {_CREDIT} "
    f"AND ({_outside_books('t.account_id', _CREDIT_DAY)} "
    f"     OR NOT t.is_deleted AND EXISTS (SELECT 1 FROM ({_ACTIVE_CARDS}) c "
    f"         WHERE c.owner_id = t.user_id "
    f"           AND {_outside_books('c.card_id', _CREDIT_DAY)})) "
    "ORDER BY t.id"
)

_PURCHASES_OUTSIDE_BOOKS_SQL = (
    "SELECT e.id FROM budget.transaction_entries e "
    f"JOIN ({_ACTIVE_CARDS}) c ON c.owner_id = e.owner_id "
    f"WHERE e.is_credit AND {_outside_books('c.card_id', 'e.purchased_on')} "
    "ORDER BY e.id"
)

_PAYBACK_IDS = (
    "SELECT id FROM budget.transactions WHERE credit_payback_for_id IS NOT NULL"
)

#: Every movement the conversion deletes or moves.
_OLD_MOVEMENT_IDS = (
    "SELECT id FROM budget.transaction_entries WHERE is_credit "
    "UNION "
    f"SELECT id FROM budget.transaction_entries "
    f"WHERE transaction_id IN ({_PAYBACK_IDS})"
)

#: Every match naming one of them, or a payback row it created.
_MATCHED_SQL = (
    "SELECT DISTINCT n.match_id FROM ("
    "  SELECT match_id, transaction_entry_id AS entry_id, NULL::integer AS row_id"
    "    FROM budget.statement_match_members"
    "  UNION ALL"
    "  SELECT match_id, transaction_entry_id, transaction_id"
    "    FROM budget.statement_match_creations"
    ") n "
    f"WHERE n.entry_id IN ({_OLD_MOVEMENT_IDS}) "
    f"   OR n.row_id IN ({_PAYBACK_IDS}) "
    "ORDER BY n.match_id"
)

_UNDO_THEN_CREDIT = (
    "Press Undo CC on each, which sets it back to Projected and deletes its "
    "payback, deploy again, and once this release is in press Credit on each "
    "to put it on the card."
)


def _refuse_if_any(bind: sa.Connection, sql: str, sentence: str) -> None:
    """Refuse, naming the rows, when *sql* selects any.

    Args:
        bind: A SQLAlchemy connection.
        sql: A one-column ``SELECT`` of the ids at fault, ordered.
        sentence: What the rows are and how each is repaired; the count is
            put first, the ids after, the diagnostic query last.

    Raises:
        RuntimeError: When *sql* selects a row.
    """
    ids = [str(row[0]) for row in bind.execute(sa.text(sql))]
    if ids:
        raise RuntimeError(
            f"{len(ids)} {sentence}  Ids: {', '.join(ids)}.  "
            f"Diagnose with: {sql}"
        )


def refuse_unconvertible(bind: sa.Connection) -> None:
    """Refuse the conversion while any old row cannot be converted without a judgment.

    **Module-level so a test can DRIVE each refusal** (the chain's own
    pattern, ``ad573b07bede.refuse_unanswerable_rows``).  The card first,
    because every later predicate reads the owner's one card.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: Naming the count, the rows, the repair and the
            diagnostic query.
    """
    _refuse_if_any(
        bind, _OWNERS_WITHOUT_ONE_CARD_SQL,
        "owner(s) holding a row in status Credit or a purchase ticked CC "
        "before the card was an account hold no active credit card, or more "
        "than one (auth.users ids below).  Those rows go on the owner's card, "
        "so it must exist first (ruling#5573): add it under Accounts, its "
        "books opening before the first of those rows' days, and import its "
        "statement; with two or more, archive every card but the one the rows "
        "went on.  Then deploy again.",
    )
    _refuse_if_any(
        bind, _PAYBACKLESS_SQL,
        "budget.transactions row(s) in status Credit hold no live CC Payback, "
        f"so nothing says what went on the card.  {_UNDO_THEN_CREDIT}",
    )
    _refuse_if_any(
        bind, _HOLDING_A_MOVEMENT_SQL,
        "budget.transactions row(s) in status Credit hold a payment or "
        "purchases of their own beside their CC Payback, and which figure "
        "went on the card is not this conversion's to choose.  "
        f"{_UNDO_THEN_CREDIT}  The press puts a payment the row keeps on the "
        "card, and refuses a row tracking purchases in words.",
    )
    _refuse_if_any(
        bind, _CREDIT_PAYBACKS_SQL,
        "CC Payback row(s) (budget.transactions) are themselves in status "
        "Credit, a chain whose deeper payback this would delete with nothing "
        "on the card in its place.  Press Undo CC on each, then deploy again.",
    )
    _refuse_if_any(
        bind, _FIGURELESS_SQL,
        "budget.transactions row(s) in status Credit have a CC Payback that "
        "records no figure, or $0.00, so nothing went on the card.  "
        f"{_UNDO_THEN_CREDIT}  Set what each cost before pressing Credit.",
    )
    _refuse_if_any(
        bind, _ROWS_OUTSIDE_BOOKS_SQL,
        "budget.transactions row(s) in status Credit would be dated on or "
        "before the day the books open on the card, or on the row's own "
        "account, so that balance holds them already.  Restate that account's "
        "opening (its edit page, under Accounts) to a day before the first of "
        "them, then deploy again.",
    )
    _refuse_if_any(
        bind, _PURCHASES_OUTSIDE_BOOKS_SQL,
        "budget.transaction_entries purchase(s) ticked CC were bought on or "
        "before the day the card's books open, so its opening balance holds "
        "them already.  Restate the card's opening (its edit page, under "
        "Accounts) to a day before the first of them, then deploy again.",
    )
    _refuse_if_any(
        bind, _MATCHED_SQL,
        "statement match(es) (budget.statement_matches) name a CC Payback, "
        "its payment or a purchase ticked CC, which the conversion deletes or "
        "moves to the card.  Undo each on its account's statements page, then "
        "deploy again.",
    )


def credit_rows_on_the_card(bind: sa.Connection) -> list[dict]:
    """Return what the conversion writes for each live row in status Credit.

    Read after :func:`refuse_unconvertible`, which leaves every row one card
    and one live payback stating a figure.

    Args:
        bind: A SQLAlchemy connection.

    Returns:
        One ``{id, card_id, day, figure, figure_source_id}`` per row, by id.
    """
    return [
        dict(row) for row in bind.execute(sa.text(
            f"SELECT t.id, c.card_id, {_CREDIT_DAY} AS day, {_FIGURE} AS figure, "
            f"{_FIGURE_SOURCE} AS figure_source_id {_CREDIT_ROWS_FROM} "
            "ORDER BY t.id"
        )).mappings()
    ]


def deleted_credit_rows(bind: sa.Connection) -> list[dict]:
    """Return the day each deleted row in status Credit is Paid on.

    Args:
        bind: A SQLAlchemy connection.

    Returns:
        One ``{id, day}`` per row, by id.
    """
    return [
        dict(row) for row in bind.execute(sa.text(_DELETED_CREDIT_SQL)).mappings()
    ]


def flagged_purchases_on_the_card(bind: sa.Connection) -> list[dict]:
    """Return the card each purchase carrying the CC flag moves onto.

    Args:
        bind: A SQLAlchemy connection.

    Returns:
        One ``{id, card_id}`` per purchase, by id.
    """
    return [
        dict(row) for row in bind.execute(sa.text(
            "SELECT e.id, c.card_id FROM budget.transaction_entries e "
            f"JOIN ({_ACTIVE_CARDS}) c ON c.owner_id = e.owner_id "
            "WHERE e.is_credit ORDER BY e.id"
        )).mappings()
    ]


_PUT_ON_THE_CARD_SQL = (
    "INSERT INTO budget.transaction_entries ("
    "  transaction_id, account_id, owner_id, user_id, amount, description,"
    "  purchased_on, settled_on, settled_day_basis_id, reconciled_by_id,"
    "  is_credit, covers_settlement, figure_source_id"
    ") "
    "SELECT t.id, :card_id, t.user_id, t.user_id, :figure, t.name,"
    f"  :day, :day, {_ENTERED}, NULL, false, true, :figure_source_id "
    "FROM budget.transactions t WHERE t.id = :id"
)

_SETTLE_SQL = (
    f"UPDATE budget.transactions SET status_id = {_PAID}, settled_on = :day, "
    f"  settled_day_basis_id = {_ENTERED}, version_id = version_id + 1, "
    "  updated_at = now() "
    "WHERE id = :id"
)

_MOVE_SQL = (
    "UPDATE budget.transaction_entries SET account_id = :card_id, "
    "  is_credit = false, credit_payback_id = NULL, settled_on = NULL, "
    "  settled_day_basis_id = NULL, reconciled_by_id = NULL, "
    "  version_id = version_id + 1, updated_at = now() "
    "WHERE id = :id"
)

_DELETE_PAYBACK_MOVEMENTS_SQL = (
    f"DELETE FROM budget.transaction_entries WHERE transaction_id IN ({_PAYBACK_IDS})"
)

_DELETE_PAYBACKS_SQL = (
    "DELETE FROM budget.transactions WHERE credit_payback_for_id IS NOT NULL"
)


def convert(
    bind: sa.Connection, rows: list[dict], purchases: list[dict], deleted: list[dict],
) -> int:
    """Write *rows* and *purchases* on the card, *deleted* as Paid; delete every CC Payback row.

    The rows' figures were read off their paybacks before anything is
    written, and the paybacks go last.  One statement per planned row, each
    checked to have written exactly that row, so a statement that matched none
    cannot pass silently.

    Args:
        bind: A SQLAlchemy connection.
        rows: :func:`credit_rows_on_the_card`'s answer.
        purchases: :func:`flagged_purchases_on_the_card`'s answer.
        deleted: :func:`deleted_credit_rows`' answer.

    Returns:
        How many CC Payback rows were deleted.

    Raises:
        RuntimeError: When a statement wrote another number of rows than one.
    """
    for sql, plan in (
        (_PUT_ON_THE_CARD_SQL, rows),
        (_SETTLE_SQL, rows),
        (_SETTLE_SQL, deleted),
        (_MOVE_SQL, purchases),
    ):
        for planned in plan:
            written = bind.execute(sa.text(sql), planned).rowcount
            if written != 1:
                raise RuntimeError(
                    f"{written} row(s) written for {planned}, where one was "
                    f"planned, so nothing was committed: {sql}"
                )
    bind.execute(sa.text(_DELETE_PAYBACK_MOVEMENTS_SQL))
    return bind.execute(sa.text(_DELETE_PAYBACKS_SQL)).rowcount


_LEFT_SQL = (
    "SELECT 'a row in status Credit', id FROM budget.transactions "
    f"  WHERE status_id = {_CREDIT} "
    "UNION ALL "
    "SELECT 'a CC Payback row', id FROM budget.transactions "
    "  WHERE credit_payback_for_id IS NOT NULL "
    "UNION ALL "
    "SELECT 'a purchase flagged CC or linked to a payback', id "
    "  FROM budget.transaction_entries "
    "  WHERE is_credit OR credit_payback_id IS NOT NULL "
    "ORDER BY 1, 2"
)

_ROW_AS_WRITTEN_SQL = (
    f"SELECT t.status_id = {_PAID} AND t.settled_on = :day "
    f"   AND t.settled_day_basis_id = {_ENTERED} "
    "   AND (SELECT COUNT(*) FROM budget.transaction_entries e "
    "        WHERE e.transaction_id = t.id) = 1 "
    "   AND EXISTS (SELECT 1 FROM budget.transaction_entries e "
    "        WHERE e.transaction_id = t.id AND e.covers_settlement "
    "          AND NOT e.is_credit AND e.account_id = :card_id "
    "          AND e.amount = :figure AND e.figure_source_id = :figure_source_id "
    "          AND e.purchased_on = :day AND e.settled_on = :day "
    f"          AND e.settled_day_basis_id = {_ENTERED} "
    "          AND e.reconciled_by_id IS NULL) "
    "FROM budget.transactions t WHERE t.id = :id"
)

_DELETED_ROW_AS_WRITTEN_SQL = (
    f"SELECT t.status_id = {_PAID} AND t.settled_on = :day "
    f"   AND t.settled_day_basis_id = {_ENTERED} AND t.is_deleted "
    "   AND NOT EXISTS (SELECT 1 FROM budget.transaction_entries e "
    "        WHERE e.transaction_id = t.id) "
    "FROM budget.transactions t WHERE t.id = :id"
)

_PURCHASE_AS_WRITTEN_SQL = (
    "SELECT e.account_id = :card_id AND NOT e.is_credit "
    "   AND e.credit_payback_id IS NULL AND e.settled_on IS NULL "
    "   AND e.reconciled_by_id IS NULL "
    "FROM budget.transaction_entries e WHERE e.id = :id"
)


def refuse_unless_converted(
    bind: sa.Connection, rows: list[dict], purchases: list[dict], deleted: list[dict],
) -> None:
    """Refuse unless nothing of the old shape is left and each planned write stands.

    The proof of the total rule in both directions (module docstring), run
    after the write so a false claim aborts the transaction rather than
    shipping.

    Args:
        bind: A SQLAlchemy connection.
        rows: What :func:`convert` was handed for the live Credit rows.
        purchases: What it was handed for the flagged purchases.
        deleted: What it was handed for the deleted Credit rows.

    Raises:
        RuntimeError: Naming what is left, or the row written otherwise than
            planned.
    """
    left = bind.execute(sa.text(_LEFT_SQL)).all()
    if left:
        raise RuntimeError(
            f"{len(left)} row(s) of the old Credit shape are left after the "
            f"conversion, so nothing was committed: "
            f"{'; '.join(f'{what} {row_id}' for what, row_id in left)}."
        )
    for sql, plan, what in (
        (_ROW_AS_WRITTEN_SQL, rows, "budget.transactions"),
        (_DELETED_ROW_AS_WRITTEN_SQL, deleted, "budget.transactions"),
        (_PURCHASE_AS_WRITTEN_SQL, purchases, "budget.transaction_entries"),
    ):
        for planned in plan:
            if not bind.execute(sa.text(sql), planned).scalar():
                raise RuntimeError(
                    f"{what} {planned['id']} does not stand as the conversion "
                    f"wrote it ({planned}), so nothing was committed."
                )


#: The books-boundary trigger on both movement tables (one name, two tables).
_MOVEMENT_TRIGGER = "budget.ck_movement_after_books_open"


def upgrade():
    """Refuse the unconvertible, write the old rows on the card, prove it, fire the triggers."""
    bind = op.get_bind()
    refuse_unconvertible(bind)
    rows = credit_rows_on_the_card(bind)
    purchases = flagged_purchases_on_the_card(bind)
    deleted = deleted_credit_rows(bind)
    paybacks = convert(bind, rows, purchases, deleted)
    refuse_unless_converted(bind, rows, purchases, deleted)
    bind.execute(sa.text(f"SET CONSTRAINTS {_MOVEMENT_TRIGGER} IMMEDIATE"))
    bind.execute(sa.text(f"SET CONSTRAINTS {_MOVEMENT_TRIGGER} DEFERRED"))
    print(
        f"step#1034: put {len(rows)} Credit row(s) and {len(purchases)} "
        f"purchase(s) ticked CC on the card; deleted {paybacks} CC Payback "
        f"row(s).  Marked {len(deleted)} deleted Credit row(s) Paid."
    )


#: The upgrade's writes put back by hand, from ``system.audit_log``'s record
#: of each row as it was.  In order: the payments put on the card go; each
#: converted row is back in status Credit with the day it had; each category a
#: payback names and revision ``b7bf7238c785`` deleted since is back, from the
#: log too; each payback and then each of its payments is back as it was; each
#: purchase that carried the flag or a payback link is back on its account,
#: flagged and linked as it was.
#:
#: **The upgrade is found by its instant**: every audit row one transaction
#: writes carries that transaction's start (``executed_at`` defaults to
#: ``now()``).  Every row the upgrade converted or deleted was of the old shape
#: until it wrote it, and it proved none is left, so no later write can hold an
#: old image of that shape: the last one that does is the upgrade's.  **Where
#: the upgrade printed four zeros it wrote nothing**, so there is nothing to put
#: back and this must not be run: that last write is then an older press's.
#:
#: **A converted row is one that transaction took out of Credit**, and Credit's
#: id in the log is the one naming none of the other statuses.  Revision
#: ``41dcb2a1f33f`` deletes Credit's ``ref.statuses`` row and its downgrade puts
#: it back under a new id, so the id the log holds may name nothing; the row
#: goes back to the Credit there is now.
HAND_REVERT_SQL = """\
CREATE TEMP TABLE old_credit_audit ON COMMIT DROP AS
SELECT a.* FROM system.audit_log a
 WHERE a.table_schema = 'budget'
   AND a.table_name IN ('transactions', 'transaction_entries')
   AND a.executed_at = (
     SELECT max(o.executed_at) FROM system.audit_log o
      WHERE o.table_schema = 'budget'
        AND (o.table_name = 'transactions'
             AND (o.old_data->>'credit_payback_for_id' IS NOT NULL
                  OR o.old_data->>'status_id' NOT IN (
                    SELECT s.id::text FROM ref.statuses s WHERE s.name <> 'Credit'))
          OR o.table_name = 'transaction_entries'
             AND (o.old_data->>'is_credit' = 'true'
                  OR o.old_data->>'credit_payback_id' IS NOT NULL)));

CREATE TEMP TABLE old_credit_rows ON COMMIT DROP AS
SELECT u.row_id, u.old_data FROM old_credit_audit u
 WHERE u.table_name = 'transactions' AND u.operation = 'UPDATE'
   AND u.old_data->>'status_id' <> u.new_data->>'status_id'
   AND u.old_data->>'status_id' NOT IN (
     SELECT s.id::text FROM ref.statuses s WHERE s.name <> 'Credit');

DELETE FROM budget.transaction_entries
 WHERE id IN (
   SELECT i.row_id FROM old_credit_audit i
    WHERE i.table_name = 'transaction_entries' AND i.operation = 'INSERT'
      AND (i.new_data->>'transaction_id')::integer IN (
        SELECT row_id FROM old_credit_rows));

UPDATE budget.transactions t
   SET status_id = (SELECT id FROM ref.statuses WHERE name = 'Credit'),
       settled_on = o.settled_on,
       settled_day_basis_id = o.settled_day_basis_id,
       version_id = o.version_id, updated_at = o.updated_at
  FROM old_credit_rows u,
       jsonb_populate_record(NULL::budget.transactions, u.old_data) o
 WHERE t.id = o.id;

INSERT INTO budget.categories
SELECT DISTINCT ON (o.id) o.* FROM system.audit_log c,
       jsonb_populate_record(NULL::budget.categories, c.old_data) o
 WHERE c.table_schema = 'budget' AND c.table_name = 'categories'
   AND c.operation = 'DELETE'
   AND NOT EXISTS (SELECT 1 FROM budget.categories k WHERE k.id = o.id)
   AND o.id IN (
     SELECT (p.old_data->>'category_id')::integer FROM old_credit_audit p
      WHERE p.table_name = 'transactions' AND p.operation = 'DELETE'
        AND p.old_data->>'credit_payback_for_id' IS NOT NULL)
 ORDER BY o.id, c.id DESC;

INSERT INTO budget.transactions
SELECT o.* FROM old_credit_audit d,
       jsonb_populate_record(NULL::budget.transactions, d.old_data) o
 WHERE d.table_name = 'transactions' AND d.operation = 'DELETE'
   AND o.credit_payback_for_id IS NOT NULL
 ORDER BY d.id;

INSERT INTO budget.transaction_entries
SELECT o.* FROM old_credit_audit d,
       jsonb_populate_record(NULL::budget.transaction_entries, d.old_data) o
 WHERE d.table_name = 'transaction_entries' AND d.operation = 'DELETE'
   AND o.transaction_id IN (
     SELECT p.row_id FROM old_credit_audit p
      WHERE p.table_name = 'transactions' AND p.operation = 'DELETE'
        AND p.old_data->>'credit_payback_for_id' IS NOT NULL)
 ORDER BY d.id;

UPDATE budget.transaction_entries e
   SET account_id = o.account_id, is_credit = o.is_credit,
       credit_payback_id = o.credit_payback_id, settled_on = o.settled_on,
       settled_day_basis_id = o.settled_day_basis_id,
       reconciled_by_id = o.reconciled_by_id,
       version_id = o.version_id, updated_at = o.updated_at
  FROM old_credit_audit u,
       jsonb_populate_record(NULL::budget.transaction_entries, u.old_data) o
 WHERE u.table_name = 'transaction_entries' AND u.operation = 'UPDATE'
   AND (o.is_credit OR o.credit_payback_id IS NOT NULL)
   AND e.id = o.id;
"""


def downgrade():
    """Refuse: the CC Payback rows and the old rows' Credit state are gone.

    Raises:
        NotImplementedError: Always, naming the restore and the SQL that
            reverts it by hand.
    """
    raise NotImplementedError(
        "Refusing to revert 3dc073ccf390: it deleted every CC Payback row and "
        "its payment, marked every row in status Credit Paid with its payment "
        "on the card (none for a row its owner deleted), and moved every "
        "purchase ticked CC onto the card, and nothing stored in "
        "the budget afterwards says which rows were Credit, which purchases "
        "carried the flag, or what each payback was and when it was paid.  "
        "Restore the pre-deploy dump the deploy took (deploy/shekel-deploy.sh "
        "writes one before every deploy: "
        "~/shekel-backups/shekel_prod_predeploy_<label>_<ts>.dump).  Or, to "
        "keep what was entered since, revert by hand from system.audit_log, "
        "once every later revision is reverted, in one transaction "
        "(psql --single-transaction -f FILE), with FILE holding:\n"
        f"{HAND_REVERT_SQL}"
        "and then: UPDATE public.alembic_version SET version_num = 'e11ecf940de6';"
    )
