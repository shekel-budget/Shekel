"""What an ACCEPTED match looks like now.

Plan step ``bank_import:X-f6a-2`` built this reader; plan step
``bank_import:X-f6a-3d`` moved it out of :mod:`._reads`, which had grown past
the 1,000-line module ceiling.  The boundary is a real one rather than a place
to cut: :mod:`._reads` answers *what is there to do*, and this answers *what
was already done*.

**They are read by two different SCREENS since plan step
``bank_import:X-gf-2``** (ruling **bank_import:R-GX**), which is the same
boundary made visible: the review screen was the exception queue, and every
act already accepted is settled -- on the register then, and on the Reconcile
page's two settled tabs since plan step ``bank_import:X-gj-1c`` retired it --
where it is found and undone.  So this
module no longer runs inside the review pass at all -- it was valuing 221 acts
on the developer's own account on every render of a page whose panel for them
he was not reading -- and it needs no :class:`~._scope.ReviewScope`, no
calendar and no candidate derivation of its own.

**Nothing here asks whether a match still agrees with the bank**
(:mod:`app.models.statement_match`): the day and the amount of each record it
names are read from its bank line.

Services-boundary discipline: reads only, plain data in, frozen dataclasses
out, no Flask import.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.statement_match import StatementMatch
from app.services import transfer_legs
from app.services.money_moved import Share

from ._acts import named_rows, newest_acts, shares_named
from ._verbs import Verb


@dataclass(frozen=True)
class AcceptedGroup:
    """One accepted match, as the screen lists it.

    **What an Undo would take back is not on it**: that is asked when Undo is
    pressed (:func:`~._release.release_match`, step#7253).

    :attr:`filed_at_import` is the one fact here not derivable from what the act
    names: WHAT filed an act can be read off it and THAT an import filed it
    cannot, which is why ruling **R-GT** stores a column at all.

    **It does not say whether the match still agrees with the bank, because it
    always does** (step#7250).  It carried that as a flag until then, asked of a
    day and an amount each record stored.  Both are read from the bank line
    now (:mod:`app.models._line_word`), and no record leaves a line it shares
    (**ruling#563**), so there is nothing left to disagree.

    Attributes:
        match_id: The act, so the screen can offer to release it.
        posts_on: The day its bank line posted.
        amount: The signed amount the line states.
        description: What the bank called the line.
        labels: What each record it names is called now (:func:`_label`).
        filed_at_import: Whether an IMPORT performed this act with no press
            rather than a person ticking it (ruling **R-GT**, plan step
            ``bank_import:X-ge``).  **The column exists so that this can be
            SHOWN**: it is the one fact about an act that is not derivable from
            what the act names, which is R-GT's own argument for storing it and
            against a foreign key to the rule row -- and a fact written and
            never seen is the shape this arc keeps finding.  It is what lets
            the import receipt list exactly the acts nobody pressed, and what
            lets the register say which of the accepted matches the owner
            agreed to line by line.  **No default, which is the discipline every
            other link in this chain keeps**: ``ReviewedBatch.consent``,
            ``create_purchase_from_line``'s keyword-only flag and the column
            itself all refuse one, because the two values are *the owner agreed
            to this* and *the app did it on their behalf* -- and a default
            claims the first by omission.  It defaulted to ``False`` until an
            adversarial security review named it, 2026-08-26: the DISPLAY half
            of a consent fact may no more assume consent than the writing half.
        verb: What the act DID, in the Reconcile screen's vocabulary (ruling
            **bank_import:R-HP**, plan step ``bank_import:X-gj-1a``): MATCH,
            ADD or TRANSFER, which the settled card opens on in the past
            tense.  MATCH unless EVERY row this act names is one it made
            (:attr:`created_every_row`): a MATCH says *this line IS a row the
            books already hold*, so an act naming even one row it did not
            create is one.  An act that made every row it names is a TRANSFER
            when what it names is a transfer's side, the Transfer button's
            act (task#5267 under step#5047), and an ADD otherwise.  A
            transfer's record passes to the act on its other side when the
            pressing act is undone (ruling#5259), and that act then reads
            TRANSFER: the transfer it names was made from a bank line, and
            goes when it is undone.
            **Made every row is NOT "did this act create anything"**, and
            that reading is wrong on the case this whole arc exists for: an
            unbalanced group mints ruling **R-FN**'s residual row and records
            it as a creation (:func:`~._accept.accept_match`), so a payroll
            MATCH -- seven
            deposits and `$18,132.63` on the developer's own account -- creates
            something while matching rows that already existed, and would have
            been captioned *Added*.  Reproduced by adversarial review
            2026-08-29 against ``test_residual``'s own fixture.
            **Nor is it "did it create a PURCHASE"**: ruling **R-GW**'s income
            door creates an uncategorized TRANSACTION and is an ADD, which a
            kind test would call a match.  What separates them is whether
            anything PRE-EXISTED, and that is what this asks.
    """

    match_id: int
    posts_on: date
    amount: Decimal
    description: str
    labels: "tuple[str, ...]"
    verb: Verb
    filed_at_import: bool

    @property
    def created_every_row(self) -> bool:
        """Return whether EVERY row this act names is one it made.

        The question :attr:`verb` turns on (see it): an ADD or a TRANSFER
        made all of it, and a MATCH named something the books already held.

        Returns:
            ``False`` exactly for a MATCH.
        """
        return self.verb is not Verb.MATCH


def _as_listed(matches: Sequence[StatementMatch]) -> list[AcceptedGroup]:
    """Return each act as the register lists it, in the order given.

    Every subject below arrives through the act's own joins, which carry its account
    (:data:`~._acts._WHOLE_ACT`, finding **bank_import:N-358**), so no row is fetched back by
    id and none is read an act at a time.

    Args:
        matches: The acts, loaded whole (:func:`~._acts.newest_acts`).

    Returns:
        One :class:`AcceptedGroup` per act.
    """
    named = shares_named(matches)
    groups = []
    for match in matches:
        shares = named[match.id]
        # **Asked where both relations are loaded**, which is only here: what
        # an act NAMES and what it MADE are two tables
        # (:class:`~app.models.statement_match.StatementMatchCreation`), and
        # every reader downstream has the labels rather than the ids.  What
        # it names is read through :func:`~._acts.named_rows` (plan steps
        # ``credit_card:CC-5-4a-1`` / ``CC-5-4a-2``): naming a row's
        # payment names THAT ROW and not a purchase, so a residual the act
        # minted -- created as a row, named as its payment -- still meets
        # its creation here, and a payment is never mistaken for a
        # purchase the act would have had to create.  A transfer side's
        # payment names its LEG (a ``(transfer id, account id)`` pair, plan
        # step ``balance:X-bi-6-4d-2``), which only a transfer this act made
        # can equal (:func:`_made_by`).
        named_items, named_purchases = named_rows(match, shares)
        member_keys = (
            {(item, None) for item in named_items}
            | {(None, event_id) for event_id in named_purchases}
        )
        groups.append(AcceptedGroup(
            match_id=match.id,
            posts_on=match.line.posted_on,
            amount=match.line.amount,
            description=match.line.description,
            labels=tuple(_label(share) for share in shares),
            verb=_verb(member_keys, _made_by(match), named_items),
            filed_at_import=match.filed_at_import,
        ))
    return groups


def _made_by(match: StatementMatch) -> "set[tuple]":
    """Return what *match* CREATED, keyed as its named members are.

    The keys :func:`_as_listed` builds from :func:`~._acts.named_rows`:
    a row as ``(row id, None)``, a purchase as ``(None, event id)``.  **A
    transfer the act made is BOTH its legs**, ``(leg key, None)`` for each,
    the leg key being ``transfer_legs.cell_key``'s ``(transfer id, account
    id)`` pair (task#5267): making a transfer made both its sides, the act
    names the one on its own account, and keying both asks the creation
    nothing about which account that is.

    Args:
        match: The act, its creations' transfers loaded
            (:data:`~._acts._WHOLE_ACT`).

    Returns:
        The set of keys.
    """
    made: "set[tuple]" = set()
    for creation in match.creations:
        if creation.transfer_id is None:
            made.add((creation.transaction_id, creation.event_id))
            continue
        made.update(
            (transfer_legs.cell_key(leg), None)
            for leg in transfer_legs.side_legs(creation.transfer)
        )
    return made


def _verb(
    member_keys: "set[tuple]", made: "set[tuple]",
    named_items: "set[int | tuple[int, int]]",
) -> Verb:
    """Return what an accepted act DID: MATCH, ADD or TRANSFER.

    :attr:`AcceptedGroup.verb` states the rule.  **An act naming NO row
    created nothing it names**, so the empty case is a MATCH rather than
    vacuously an ADD, which is what a bare subset test would answer.  No act
    is left so: a record a match names is never deleted
    (:func:`app.services.money_writer.remove`, finding#2249).

    Args:
        member_keys: What the act names, keyed as :func:`_made_by` keys.
        made: What it created (:func:`_made_by`).
        named_items: The plan items it names (:func:`~._acts.named_rows`),
            a leg by its pair (``transfer_legs.is_leg_key``).

    Returns:
        The :class:`~._verbs.Verb`.
    """
    if not member_keys or not member_keys <= made:
        return Verb.MATCH
    if any(transfer_legs.is_leg_key(item) for item in named_items):
        return Verb.TRANSFER
    return Verb.ADD


#: How many SETTLED acts the register renders before it stops: the newest, of
#: what is a log (ruling **bank_import:R-GX**, developer 2026-08-27).
#:
#: **A bound on what is READ as much as on what is rendered** (step#7253,
#: finding#1460): no act past it is loaded.  *Every act was read to draw these while one
#: that no longer agreed with the bank had to be found and drawn whatever its age, until
#: step#7250 left none that could.*
#:
#: Measured on the developer's own data 2026-08-27: 221 acts, 216,637 bytes, so
#: this cuts the register's own card to about a quarter of that.
REGISTER_LIMIT = 50


@dataclass(frozen=True)
class AcceptedCounts:
    """How many acts this account has ACCEPTED, and how many an import filed.

    Plan step ``bank_import:X-gj-1a``.  The Reconcile screen shows a count on
    every tab whichever tab is open, so it needs these two numbers on every
    render -- and :func:`accepted_register` is the wrong way to get them:
    it loads and names up to :data:`REGISTER_LIMIT` acts to produce them.  Measured on
    the developer's own account 2026-08-29: 221 accepted acts, of which 0 filed
    at an import.

    **Two counts and not one**, because they partition the same set: the
    Filed at import tab holds exactly the acts nobody pressed (**R-GT**), and
    Explained holds the rest.  A screen deriving one from the other by
    subtraction in Jinja would be computing in a template.

    Attributes:
        total: Every accepted act on this account.
        at_import: Those an import performed with no press (**R-GT**).
    """

    total: int
    at_import: int

    @property
    def by_hand(self) -> int:
        """Return how many acts a person ticked.

        Returns:
            The remainder, which is the Explained tab's own count.
        """
        return self.total - self.at_import


def accepted_counts(owner_id: int, account_id: int) -> AcceptedCounts:
    """Return how many acts this account has accepted, and how many at import.

    **ONE read of two aggregates**, rather than two queries or one list
    valued for its length.

    **It filters on the OWNER as well as the account**, which is the narrowing
    the loader (:mod:`._acts`) already applies for the reason recorded there:
    the account implies the owner, and a reader feeding a screen narrows by
    the same columns the write door does.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account to count for.

    Returns:
        The :class:`AcceptedCounts`.
    """
    total, at_import = db.session.query(
        db.func.count(StatementMatch.id),
        db.func.count(StatementMatch.id).filter(StatementMatch.filed_at_import.is_(True)),
    ).filter(
        StatementMatch.account_id == account_id,
        StatementMatch.user_id == owner_id,
    ).one()
    return AcceptedCounts(total=total, at_import=at_import)


@dataclass(frozen=True)
class AcceptedRegister:
    """The accepted acts a register renders, and how many it withheld.

    Plan step ``bank_import:X-gf-2``, ruling **bank_import:R-GX**.  **The
    count travels with the rows** because a truncated list that does not say
    it is truncated is a page claiming to be the whole record -- and this one
    is the only surface where an act can be found and undone.

    Attributes:
        shown: The acts to render, newest first.
        withheld_count: How many acts the bound left out -- ``0`` when the
            whole record is on screen, which is what tells the surface whether
            to offer the link that shows everything.
    """

    shown: "tuple[AcceptedGroup, ...]"
    withheld_count: int


def accepted_register(
    owner_id: int, account_id: int, limit: "int | None" = REGISTER_LIMIT,
    *, filed_at_import: "bool | None" = None,
) -> AcceptedRegister:
    """Return this account's accepted acts as a register renders them.

    Args:
        owner_id: The user whose acts to list.
        account_id: The account.
        limit: How many acts to render, or ``None`` for all of them -- which
            is what the *show everything* link asks for.
        filed_at_import: Which half of the accepted set to return -- ``True``
            for the acts an import performed with no press, ``False`` for the
            acts a person ticked, ``None`` for both, which is the register
            page's own question and this parameter's default.

            **It narrows in SQL, before the bound** (plan step
            ``bank_import:X-gj-1a``).  The Reconcile screen shows the two
            halves as two tabs (**R-GT**), and a caller slicing this function's
            result would take the newest :data:`REGISTER_LIMIT` of BOTH and
            then drop the other half from them: with 60 hand acts and 10
            import acts the Explained tab would render about 43 rows under a tab
            captioned *60*, which is a caption promising a number the tab does
            not deliver -- the defect the retired queue's ``_sweeps_for``
            existed to refuse, one surface over.

    Returns:
        The :class:`AcceptedRegister`.  Its :attr:`~AcceptedRegister
        .withheld_count` is over the narrowed set, so a tab that states it
        states its own truncation and not the whole account's.
    """
    acts, total = newest_acts(
        owner_id, account_id, limit, filed_at_import=filed_at_import,
    )
    return AcceptedRegister(
        shown=tuple(_as_listed(acts)), withheld_count=total - len(acts),
    )


def _label(share: Share) -> str:
    """Return what a record an accepted match names is called now.

    Two arms, because the owner names a purchase and nobody names a payment: a
    payment is called what its bill, deposit or transfer is called now.

    Args:
        share: The record.

    Returns:
        Its label.
    """
    return share.name if share.is_purchase else share.plan.name
