"""How an accepted act is READ whole, and the two questions asked of one.

An act is only readable with its bank line, what it names and what it made, and
two readers need exactly that: the register's accepted list
(:mod:`._accepted_view`) and the undo (:mod:`._undo_plan`).  What both share is
here: the loader (:data:`_WHOLE_ACT`), which the undo asks for the acts it ends
(:func:`acts_of`), the register for the newest (:func:`newest_acts`) and the Reconcile
page's Done for those answered since a moment (:func:`acts_where`),
and what an act NAMES, first as the records
themselves (:func:`shares_named`, step#6233) and then as the plan items and
purchases they are (:func:`named_rows`).  Nothing here writes.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, ORM
rows out for the two folds that hold them, no Flask import.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from sqlalchemy import ColumnElement
from sqlalchemy.orm import Query, selectinload

from app.extensions import db
from app.models.financial_event import EventShare, FinancialEvent
from app.models.statement_match import StatementMatch, StatementMatchCreation
from app.services import transfer_legs
from app.services.money_moved import Share, recorded_load, shares_in_hand

#: How to load an act WHOLE -- its line, what it names and what it made -- in
#: one option list both of its readers share.
#:
#: **The subjects are loaded through the act rather than fetched back by id**
#: (finding **bank_import:N-358**, plan step ``bank_import:X-gf-2``).  Two
#: readers used to collect the ids and SELECT
#: them by primary key alone; the scope travels in these joins instead
#: (:class:`~app.models.statement_match.StatementMatch`), so a scoped act
#: can only ever hand back its own account's line and money, and its own
#: owner's created rows.
#:
#: **It is also what deleted the WARM.**  The undo reached each
#: created subject with ``db.session.get`` -- right for the door, which read
#: one act, and 478 queries for a reader folding 230 -- so the bulk paths
#: warmed the identity map first and then had to HOLD the result, SQLAlchemy's
#: identity map being weak.  A relationship loaded here is held by the act, so
#: neither step is a discipline a future caller can forget.
#:
#: The chains are exactly what the two folds then read: a record's own plan, for
#: its name and its direction, and what a plan the act MADE holds, for what its
#: undo would take back.  What the plan of a record the act merely NAMES holds is
#: loaded for no reader: a record is worth its own amount (step#6233), where each
#: was priced until then by everything paid on its bill.
_WHOLE_ACT = (
    selectinload(StatementMatch.line),
    # What ``shares_in_hand`` reads to say what a record was for, published by
    # ``transfer_legs`` because which links a record's plan is found by is that
    # package's to name.
    selectinload(StatementMatch.sides).options(*transfer_legs.movement_parent_loads()),
    selectinload(StatementMatch.creations).selectinload(
        StatementMatchCreation.transaction,
    ).options(recorded_load()),
    # A purchase the act made, and what its envelope holds: whether the envelope
    # still lets a purchase go turns on it (``entry_service``'s refusal).
    selectinload(StatementMatch.creations).selectinload(
        StatementMatchCreation.event,
    ).joinedload(FinancialEvent.shares).joinedload(
        EventShare.transaction,
    ).options(recorded_load()),
    # A transfer the act made (task#5267): the register keys it by its two
    # legs (``_accepted_view._made_by``), which read its endpoints.
    selectinload(StatementMatch.creations).selectinload(
        StatementMatchCreation.transfer,
    ),
)


def shares_named(matches: Sequence[StatementMatch]) -> dict[int, list[Share]]:
    """Return the records each of *matches* names, as the one reader answers them.

    What each is worth, when the bank took it and what it was for, for every
    question asked of an act: what to call its rows, and which of what it made
    it is about.  **Asked of every act at once**: the reader
    asks one query for the days of a card's payments (step#6768), and a page of acts
    asking it act by act would send one for each.

    Args:
        matches: The acts, their records loaded (:data:`_WHOLE_ACT`).

    Returns:
        ``{act id: its records' shares}``, each list in the order of the act's
        ``sides``.
    """
    shares = iter(shares_in_hand([side for match in matches for side in match.sides]))
    return {match.id: [next(shares) for _ in match.sides] for match in matches}


def named_rows(
    match: StatementMatch, shares: Sequence[Share],
) -> "tuple[set[int | tuple[int, int]], set[int]]":
    """Return the plan items an act NAMES by its records, and the events of its purchases.

    A row the act made that is in one of these sets is a SUBJECT, what the act is
    about, and one in neither is a CONTAINER.  Derived from the act's records
    rather than stored, because they are the one statement of what it names.

    **A plan is named through its PAYMENT** (rulings **R-CC43**, **R-CC45**): the
    residual a group made and the bill the owner ticked are named by the payment
    each holds, so the record of a residual's making meets its payment.  A PURCHASE
    names itself, by its event, and not its envelope, which is a container (ruling
    **R-GG**).

    **A plan is named by** ``transfer_legs.cell_key`` (ruling **R-BAL87**): a
    row's ``id``, or for a transfer's side its LEG, the ``(transfer id, account
    id)`` pair.  The two cannot collide, so neither reader needs a branch: the
    undo asks the set for the id of a row the act made, which a pair never equals,
    and the register compares the whole set with everything the act made, where the
    pair is what tells a transfer the act made from one it matched
    (``AcceptedGroup.verb``).

    Args:
        match: The act.
        shares: Its records (:func:`shares_named`).

    Returns:
        ``(items, event ids)``.
    """
    items = set()
    purchases = set()
    for side, share in zip(match.sides, shares, strict=True):
        if share.is_purchase:
            purchases.add(side.event_id)
        else:
            items.add(transfer_legs.cell_key(share.plan))
    return items, purchases


def acts_of(
    owner_id: int, account_id: int, match_ids: Collection[int],
) -> list[StatementMatch]:
    """Return these acts of one account WHOLE, newest first: what the undo ends.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account they must belong to.
        match_ids: The acts.

    Returns:
        Those of them that are this owner's on this account, loaded
        whole (:data:`_WHOLE_ACT`).  Fewer than were asked for where one is not, which the
        undo refuses.
    """
    return acts_where(owner_id, account_id, StatementMatch.id.in_(match_ids))


def acts_where(
    owner_id: int, account_id: int, *narrowed: ColumnElement[bool],
) -> list[StatementMatch]:
    """Return an account's acts WHOLE, newest first, narrowed by what the caller asks.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account whose acts to read.
        narrowed: The clauses each act must meet; none for every act of the account.

    Returns:
        The acts, loaded whole (:data:`_WHOLE_ACT`).
    """
    return _the_accounts(owner_id, account_id).filter(*narrowed).all()


def newest_acts(
    owner_id: int, account_id: int, limit: int | None,
    *, filed_at_import: bool | None = None,
) -> tuple[list[StatementMatch], int]:
    """Return an account's newest acts WHOLE, and how many it has: what the register lists.

    **Only what is returned is read** (step#7253): the bound is in the query, so a list of 50
    costs the same whether the account holds 50 acts or 5,000.  The count is of the same rows
    in the same statement, so the two cannot disagree: it is taken over them all before the
    bound falls.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account whose acts to read.
        limit: How many to return, one at least, or ``None`` for all of them.
        filed_at_import: Which half of the account's acts to read and count: ``True`` for those
            an import performed with no press (ruling **R-GT**), ``False`` for those a person
            ticked, ``None`` for both.

    Returns:
        ``(acts, total)``: the newest, loaded whole (:data:`_WHOLE_ACT`), and how many there
        are of that half.
    """
    query = _the_accounts(owner_id, account_id).add_columns(db.func.count().over())
    if filed_at_import is not None:
        query = query.filter(StatementMatch.filed_at_import.is_(filed_at_import))
    if limit is not None:
        query = query.limit(limit)
    rows = query.all()
    # No rows means none to count: a bound is never zero.
    return [act for act, _ in rows], rows[0][1] if rows else 0


def _the_accounts(owner_id: int, account_id: int) -> Query:
    """Return the read of an account's acts that both loaders narrow, newest first.

    **It filters on the OWNER as well as the account**, and the write door
    :func:`~._release.release_matches` reads through it.  The account implies the owner
    (``fk_statement_matches_owner``), so the second column can only ever be redundant.  Named by
    adversarial security review 2026-08-24.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account.

    Returns:
        The query, each act loaded whole (:data:`_WHOLE_ACT`).
    """
    return (
        db.session.query(StatementMatch)
        .options(*_WHOLE_ACT)
        .filter(
            StatementMatch.account_id == account_id,
            StatementMatch.user_id == owner_id,
        )
        .order_by(StatementMatch.created_at.desc(), StatementMatch.id.desc())
    )
