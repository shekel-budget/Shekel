"""How an accepted act is READ whole, and the two questions asked of one.

An act is only readable with BOTH its relations and what each of them names, and
two readers need exactly that: the register's accepted list
(:mod:`._accepted_view`) and the undo (:mod:`._release`).  What both share is
here: the loader (:func:`acts_of`, :data:`_WHOLE_ACT`), the invariant it narrows
on (:data:`NAMES_A_BANK_LINE`), and what an act NAMES, first as the records
themselves (:func:`shares_named`, step#6233) and then as the plan items and
purchases they are (:func:`named_rows`).  Nothing here writes.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, ORM
rows out for the two folds that hold them, no Flask import.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.statement_match import (
    StatementMatch,
    StatementMatchCreation,
    StatementMatchMember,
)
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import transfer_legs
from app.services.money_moved import Share, recorded_load, shares_in_hand

#: How to load an act WHOLE -- its two relations and the row each of them
#: names -- in one option list both readers of :func:`acts_of` share.
#:
#: **The subjects are loaded through the act rather than fetched back by id**
#: (finding **bank_import:N-358**, plan step ``bank_import:X-gf-2``).  Two
#: readers used to collect the ids off the members and creations and SELECT
#: them by primary key alone; the scope travels in these joins instead
#: (:class:`~app.models.statement_match.StatementMatchMember`), so a scoped act
#: can only ever hand back its own account's lines and movements, and its own
#: owner's created rows.
#:
#: **It is also what deleted the WARM.**  :func:`~._release.planned_removals`
#: reached each
#: created subject with ``db.session.get`` -- right for the door, which reads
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
    selectinload(StatementMatch.members).selectinload(
        StatementMatchMember.line,
    ),
    # What ``shares_in_hand`` reads to say what a record was for, published by
    # ``transfer_legs`` because which links a record's plan is found by is that
    # package's to name.
    selectinload(StatementMatch.members).selectinload(
        StatementMatchMember.entry,
    ).options(*transfer_legs.movement_parent_loads()),
    selectinload(StatementMatch.creations).selectinload(
        StatementMatchCreation.transaction,
    ).options(recorded_load()),
    # A purchase the act made, and what its envelope holds: whether the envelope
    # still lets a purchase go turns on it (``entry_service``'s refusal).
    selectinload(StatementMatch.creations).selectinload(
        StatementMatchCreation.entry,
    ).joinedload(TransactionEntry.transaction).options(recorded_load()),
    # A transfer the act made (task#5267): the register keys it by its two
    # legs (``_accepted_view._made_by``), which read its endpoints.  And each
    # side's record with the act naming it (task#5270): the undo asks whether
    # another act names the OTHER side (``_made_transfers._other_side_act``),
    # so a fold over many acts walks loaded rows, not one query per transfer.
    *(
        selectinload(StatementMatch.creations).selectinload(
            StatementMatchCreation.transfer,
        ).selectinload(side).selectinload(
            TransactionEntry.match_member,
        ).selectinload(StatementMatchMember.match)
        for side in (Transfer.expense_movements, Transfer.income_movements)
    ),
)

#: An accepted act NAMES AT LEAST ONE BANK LINE, as a clause a query can carry.
#:
#: **The invariant, stated once where SQL can apply it** (plan step
#: ``bank_import:X-gj-1c``, finding **bank_import:N-389**).  It was asked in
#: two languages: :func:`acts_of` handed every act to
#: :func:`~._accepted_view.accepted_groups`, which skipped a lineless one in
#: Python, while :func:`~._accepted_view.accepted_counts` counted the table
#: and skipped nothing.  A caption is derived from the second and a tab from
#: the first, so one such act made the Reconcile screen's Explained caption
#: one higher than the tab could draw -- measured on a planted act 2026-08-31:
#: caption ``1``, rendered ``0``, withheld ``0``.
#:
#: **It narrows the LOADER rather than guarding the fold**, which is what
#: deletes the Python guard instead of adding a second one beside it: an act
#: with no line has no day (``max()`` over an empty side), no amount and no
#: wording, so it is not a card and never was -- and a reader that cannot
#: receive one needs no arm for it.  The three guarantees that make the state
#: unreachable in the first place are ``record_match``'s refusal at the one
#: writer, ``fk_statement_match_members_line_account`` no longer cascading,
#: and migration ``e4a7c0f13b92`` having deleted the acts that already held
#: none.  This is the fourth and the only one a reader can apply: a foreign
#: key cannot see an absence.
#:
#: **Reaching one is still an ALARM rather than a silence**, and skipping
#: silently was the original defect (two adversarial reviews, 2026-08-20): the
#: act goes on explaining its records (``money_moved.explained``), so those
#: can never be matched again and no release control exists to free them.
#: :func:`~._accepted_view.accepted_counts` counts the acts this clause
#: EXCLUDES in the same aggregate it counts the ones it admits, and logs them
#: at ERROR -- one query, on the page that reads both numbers.
NAMES_A_BANK_LINE = StatementMatch.members.any(
    StatementMatchMember.bank_statement_line_id.isnot(None),
)



def shares_named(matches: Sequence[StatementMatch]) -> dict[int, list[Share]]:
    """Return the records each of *matches* names, as the one reader answers them.

    What each is worth, when the bank took it and what it was for, for every
    question asked of an act: whether it still holds, what to call its rows, and
    which of what it made it is about.  **Asked of every act at once**: the reader
    asks one query for the days of a card's payments (step#6768), and a page of acts
    asking it act by act would send one for each.

    Args:
        matches: The acts, their members and the members' records loaded
            (:data:`_WHOLE_ACT`).

    Returns:
        ``{act id: its records' shares}``, each list in its act's own order and
        empty for an act naming none.
    """
    named = [
        (match.id, member.entry) for match in matches for member in match.members
        if member.transaction_entry_id is not None
    ]
    of: dict[int, list[Share]] = {match.id: [] for match in matches}
    for (match_id, _), share in zip(
        named, shares_in_hand([entry for _, entry in named]), strict=True,
    ):
        of[match_id].append(share)
    return of


def named_rows(
    shares: Iterable[Share],
) -> "tuple[set[int | tuple[int, int]], set[int]]":
    """Return the plan items and purchase ids an act NAMES by its records.

    A row the act made that is in one of these sets is a SUBJECT, what the act is
    about, and one in neither is a CONTAINER.  Derived from the act's members
    rather than stored, because they are the one statement of what it names.

    **A plan is named through its PAYMENT** (rulings **R-CC43**, **R-CC45**): the
    residual a group made and the bill the owner ticked are named by the payment
    each holds, so the record of a residual's making meets its member.  A PURCHASE
    names itself and not its envelope, which is a container (ruling **R-GG**).

    **A plan is named by** ``transfer_legs.cell_key`` (ruling **R-BAL87**): a
    row's ``id``, or for a transfer's side its LEG, the ``(transfer id, account
    id)`` pair.  The two cannot collide, so neither reader needs a branch: the
    undo asks the set for the id of a row the act made, which a pair never equals,
    and the register compares the whole set with everything the act made, where the
    pair is what tells a transfer the act made from one it matched
    (``AcceptedGroup.verb``).

    Args:
        shares: The act's records (:func:`shares_named`).

    Returns:
        ``(items, purchase_ids)``.
    """
    items = set()
    purchases = set()
    for share in shares:
        if share.is_purchase:
            purchases.add(share.side.id)
        else:
            items.add(transfer_legs.cell_key(share.plan))
    return items, purchases


def acts_of(
    owner_id: int, account_id: int, match_ids: "set[int] | None" = None,
    *, filed_at_import: "bool | None" = None,
) -> "list[StatementMatch]":
    """Return match acts WHOLE, newest first, in one read.

    **The ONE loader, because an act is only readable with both of its
    relations** (plan step ``bank_import:X-f6f``): what it NAMES decides
    whether it still holds, and what it CREATED decides what an undo would take
    back.  Two callers need exactly that -- the register's accepted list and
    the import page's delete preview -- and they spelled the same query with the
    same two eager loads until pylint's ``duplicate-code`` said so.  A third
    relation added later would otherwise be loaded by one reader and lazily
    fetched per row by the other; it is stated once, in :data:`_WHOLE_ACT`.

    **It filters on the OWNER as well as the account**, which the write door
    :func:`~._release.release_match` already does.  The account implies the owner
    (``fk_statement_matches_owner``), so the second column can only ever be
    redundant -- and a reader feeding a destructive control's confirmation
    narrows by the same two columns the control itself does rather than by one
    of them.  Named by adversarial security review 2026-08-24.

    The ORDER is the panel's (newest first) and costs the other caller nothing,
    where an unordered read would have to be sorted twice.

    **It returns only acts that NAME A BANK LINE** (:data:`NAMES_A_BANK_LINE`,
    plan step ``bank_import:X-gj-1c``).  That is a narrowing rather than a
    filter over the result, and it is what makes an act with no day, no amount
    and no wording unreachable by every reader instead of skipped by one of
    them; :func:`~._accepted_view.accepted_counts` shares the clause, so a tab
    caption and the cards under it are one set.  Such an act is still an ALARM
    -- see that clause for where the ERROR is raised and why it is not silent.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account whose acts to read.
        match_ids: The acts to consider, or ``None`` for all of this account's.
            **The import page passes a set**, because it renders at most 20
            imports and every act outside them is a row it will never show --
            an unbounded read of an account's every act is work a page that
            renders 20 imports never uses.

        filed_at_import: Which half of the account's acts to load -- ``True``
            for the acts an import performed with no press (**R-GT**),
            ``False`` for the acts a person ticked, ``None`` for both.  **A second narrowing
            beside** *match_ids* **rather than a filter over the result**, for
            that parameter's own reason: an act the caller will never render
            is work it never uses.

    Returns:
        Its :class:`~app.models.statement_match.StatementMatch` rows that name
        a bank line, newest first, loaded WHOLE (:data:`_WHOLE_ACT`) -- both
        relations and the row each of them names, so a caller folding many
        acts issues no further statement and reaches no subject by id.
    """
    if match_ids is not None and not match_ids:
        return []
    query = (
        db.session.query(StatementMatch)
        .options(*_WHOLE_ACT)
        .filter(
            StatementMatch.account_id == account_id,
            StatementMatch.user_id == owner_id,
            # **The invariant, applied where a caption can share it**
            # (:data:`NAMES_A_BANK_LINE`, plan step ``bank_import:X-gj-1c``).
            # An act naming no bank line has no day, no amount and no wording,
            # so no reader of this function can render one; excluding it HERE
            # is what lets :func:`~._accepted_view.accepted_counts` count the
            # same set from one clause instead of a second spelling in Python.
            NAMES_A_BANK_LINE,
        )
    )
    if match_ids is not None:
        query = query.filter(StatementMatch.id.in_(match_ids))
    if filed_at_import is not None:
        # **Narrowed in SQL, before anything is LOADED** (plan step
        # ``bank_import:X-gj-1a``).  The Reconcile screen renders the two
        # halves as two tabs (**R-GT**), and a caller filtering this
        # function's RESULT would load and price every act on the account to
        # render one half -- 221 of the developer's own to draw a tab holding
        # none of them, which is exactly the cost ruling **R-GX** split the
        # register off the review screen to stop paying.
        query = query.filter(
            StatementMatch.filed_at_import.is_(filed_at_import),
        )
    return query.order_by(
        StatementMatch.created_at.desc(), StatementMatch.id.desc(),
    ).all()
