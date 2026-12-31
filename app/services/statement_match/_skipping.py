"""The SKIP act: recording that a bank line is explained by nothing, and undoing it.

Rulings **bank_import:R-HP**, **R-JG** and **R-JH**.  SKIP is the fourth of the four verbs a
bank line can end on, and the only one that names no row of the owner's: *a duplicate your bank
later reversed, or a figure that is not money you spent*.  This module is its two doors.  What
they have recorded is listed in the Reconcile page's Done (:mod:`._done`), whose Undo names a
skip by the id :func:`unskip_line` takes.

**It MOVES NO MONEY and can move none, which is what makes this leaf safe.**
Both doors write exactly one table -- ``budget.statement_line_skips`` -- and
that table holds no figure.  A skip does not change what the bank showed, does
not record a movement in the books, and does not close the difference between
the two: :func:`~app.services.bank_agreement.bank_agreement` goes on reporting
the line's amount as a disagreement, which is right, because the money the bank
showed genuinely is not in the books.  What a skip changes is that the
Reconcile page stops asking.

**One reader is deliberately left alone**, and saying so is the point:
:func:`~app.services.bank_agreement.bank_agreement`'s day drill-down labels
each line matched or not, and a skipped line reads NOT matched there forever.
That is right rather than an oversight -- the drill-down explains a money
DIFFERENCE, a skip closes none, and a line the owner has disposed of is still
money their books do not hold.  Recorded because it is a reader of *has this
line been answered* that this step did not change, and an unrecorded omission
reads as one nobody considered.  Named by adversarial design review
2026-09-02.

**A line carries at most ONE answer, and the two halves of that are enforced at
different tiers because they are different shapes.**  *Skipped at most once* is
one table's own key (``uq_statement_line_skips_line``).  *Skipped OR matched,
never both* spans two tables, so no CHECK can carry it -- the same position
:func:`~._accept.accept_match`'s balance refusal is in -- and :func:`skip_line`
refuses it at the door, reading the very predicate the review pass splits on so
the screen and the door cannot disagree about what "already answered" means.

**A repeat is absorbed and a contradiction is refused**, and the asymmetry is
deliberate.  Pressing skip twice on one line states the same decision twice, so
the second press returns the standing row and writes nothing -- an outcome, not
an error, because there is nothing for the owner to fix.  Skipping a line an
accepted match already explains states a *different* answer for the same line,
which is the state ruling **R-HP** forbids, so it is refused by name.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no clock read.  Neither door commits
-- the route owns the unit of work, exactly as
:func:`~._release.release_match` beneath the same screen does.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine
from app.models.statement_line_skip import StatementLineSkip
from app.utils.log_events import (
    BUSINESS,
    EVT_STATEMENT_LINE_SKIPPED,
    EVT_STATEMENT_LINE_UNSKIPPED,
    log_event,
)

from ._offers import as_bank_line
from ._resolve import locked_for_write
from ._undisposed import matched_among
from ._verbs import SKIP_SHUT_PAYS_AN_ACCOUNT
from ._vocabulary import filed_merchants

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from ._offers import BankLine

_logger = logging.getLogger(__name__)

#: What the owner is told when the line they named is not one of this account's.
#:
#: **It names no reason**, which is the project's security response rule at the
#: service tier: "not there" and "not yours" answer alike, so a crafted id
#: learns nothing from the difference.  The route above turns this into a 404
#: or a designed refusal depending on which door it came through.
_NO_SUCH_LINE = (
    "That statement line is no longer there.  Reload the page; nothing was "
    "changed."
)

#: What the owner is told when a match already answers the line.
#:
#: **It names the conflict rather than the table**, because the remedy is an
#: act they can perform: undo the match under Done, and the line comes back to
#: the list where it can be skipped.
_ALREADY_MATCHED = (
    "That line is already explained by a match, so it cannot also be skipped. "
    "Undo the match first if you meant to say it explains nothing."
)

#: What the owner is told when the skip they are undoing has gone.
_NO_SUCH_SKIP = (
    "That skip is no longer there.  Reload the page; nothing was changed."
)


@dataclass(frozen=True)
class SkipRequest:
    """One bank line a reviewed pass asks to record as explained by nothing.

    Plan step ``bank_import:X-gj-4b``.  **What the owner SUBMITTED**, where
    :class:`SkippedLine` is what the door DID -- the same seam
    :class:`~._creations.IncomeCreation` and
    :class:`~._creations.RecordedIncome` draw for the act beside it.

    **One field, and the emptiness is the design.**  A skip names no container,
    no row and no figure: ruling **bank_import:R-JG** stores no reason and
    there is none to store, because the decision IS *explained by nothing*.
    Its sibling :class:`~._creations.PurchaseCreation` carries a destination
    because a purchase is filed against something the owner chooses between,
    and this is what that argument looks like when the verb takes no argument
    at all.

    **It lives HERE and not in :mod:`._creations`**, which is the module for
    *what the owner may ask this import to CREATE*.  A skip creates nothing;
    what it produces is a decision, and this module owns the act.

    Attributes:
        line_id: The bank line to dispose of.  Graded before it arrives, by
            :class:`~app.schemas.validation.statements.StatementSkipSchema`,
            through the same ``RowId`` every other id on a reviewed pass is
            graded by -- so a forged or unparseable id is refused at the
            schema and never reaches :func:`skip_line`.
    """

    line_id: int


@dataclass(frozen=True)
class SkippedLine:
    """One recorded decision that a bank line is explained by nothing.

    Attributes:
        skip_id: The act, so a later screen can offer to undo it.
        line: The bank's own record of the movement
            (:class:`~._offers.BankLine`) -- the merchant, the posted day and
            the amount.  **Carried even though the caller supplied its id**,
            for the reason :attr:`~._outcome.AppliedItem.line_ids` is: a batch
            reports per-item outcomes and pairs each with what was submitted,
            and an outcome that could not say which line it was about would
            have to be paired by position.  The door is holding the row
            already, so carrying it costs no read; deriving the figure in
            :mod:`._batch` instead would be a second query for a fact this
            function had in hand.
        was_already_skipped: Whether this act found the decision already
            recorded and wrote nothing.  **Reported rather than hidden**: a
            door that absorbs a repeat and says nothing is indistinguishable
            from one that wrote, which is the shape this package refuses on
            every receipt it builds.  ``True`` is a stale double-submit, never
            a state the Reconcile page can offer -- a skipped line is not in
            the pass.
    """

    skip_id: int
    line: "BankLine"
    was_already_skipped: bool

    @property
    def line_id(self) -> int:
        """Return the bank line this act disposes of.

        **A property over :attr:`line` rather than a field beside it**, which
        is ``CLAUDE.md`` rule 14 at its smallest grain: the id is ON the line,
        and a second copy would be a second thing to keep in step for the sake
        of callers that want only the id.

        Returns:
            The ``budget.bank_statement_lines`` row id.
        """
        return self.line.line_id


def _line_on(
    line_id: int, owner_id: int, account_id: int,
) -> "BankStatementLine | None":
    """Return the recorded line LOCKED, or ``None`` when it is not the caller's.

    **The account and the owner are FILTERS and not checks on a fetched row**,
    which is the shape :func:`~._release.release_match` uses for the same
    reason: a query that cannot return another caller's row needs no second
    reader to remember comparing one.  The OWNER term is joined through the
    account rather than assumed from ``@require_owner``: without it,
    ``skip_line(someone_elses_line, attacker, that_account)`` gets past this
    read and is stopped only by ``fk_statement_line_skips_owner`` at flush --
    an ``IntegrityError``, which is a 500 and an aborted transaction rather
    than an answer a screen can render.  Named by adversarial security review
    2026-09-02.

    **IT TAKES A ROW LOCK, under the owner's write lock that already keeps two
    tabs apart** (:func:`~._resolve.locked_for_write` says what is left for
    this one).  Ruling R-HP's "exactly one verb" needs one of the two.  Both
    halves of the exclusivity are app-tier reads -- this door asks whether a
    match answers the line, and :func:`~._resolve.load_line` asks whether a
    skip does -- and write transactions run at ``READ COMMITTED``
    (:mod:`app.db_transaction`), so two writers interleave like this without a
    lock: T1 finds no match and inserts a skip, T2 finds no skip and inserts a
    member, both commit, and the line carries BOTH answers with nothing
    raising.  No key can catch it, because the pair spans two tables.  What
    both writers DO share is the bank line row itself, which both of their
    foreign keys reference -- so locking it here and in ``load_line``, each
    BEFORE it reads the other table, serialises them on the one row they have
    in common.

    **The lock's MODE is :func:`~._resolve.locked_for_write`'s, stated there
    once** (ruling **bank_import:R-BI5**, plan step ``bank_import:X-gi-5``).
    This docstring argued ``FOR NO KEY UPDATE`` over a statement that
    rendered ``FOR UPDATE`` from plan step ``bank_import:X-gj-4a`` until
    then -- the SQLAlchemy flag was inverted -- which is why the mode is now
    a helper both doors call rather than a flag each restates.  **So is the
    REFRESH** (finding **BI-493**, plan step ``bank_import:X-gv``): the
    instance this returns is the locked row as it stands, not the one the
    pass's derivation hydrated before the lock, which is what lets
    :func:`skip_line` read ``merchant_id`` off it for ruling **R-JI**.

    Args:
        line_id: The bank line.
        owner_id: The user the route proved owns the account.
        account_id: The account the route proved the caller owns.

    Returns:
        The :class:`~app.models.statement_import.BankStatementLine`, locked
        for this transaction, or ``None``.
    """
    return locked_for_write(
        db.session.query(BankStatementLine)
        .join(
            Account,
            db.and_(
                Account.id == BankStatementLine.account_id,
                Account.user_id == owner_id,
            ),
        )
        .filter(
            BankStatementLine.id == line_id,
            BankStatementLine.account_id == account_id,
        )
    ).one_or_none()


def _standing_skip(
    line_id: int, account_id: int,
) -> "StatementLineSkip | None":
    """Return the skip already recorded for this line, or ``None``.

    Args:
        line_id: The bank line.
        account_id: The account the route proved the caller owns.

    Returns:
        The :class:`~app.models.statement_line_skip.StatementLineSkip`, or
        ``None``.  At most one can exist
        (``uq_statement_line_skips_line``), so this is total rather than a
        first-of-many.
    """
    return (
        db.session.query(StatementLineSkip)
        .filter(
            StatementLineSkip.bank_statement_line_id == line_id,
            StatementLineSkip.account_id == account_id,
        )
        .one_or_none()
    )


def skip_line(line_id: int, owner_id: int, account_id: int) -> SkippedLine:
    """Record that one bank line is explained by nothing the owner budgets for.

    Ruling **bank_import:R-JG**.  Does NOT commit -- the route owns the session
    boundary.

    Args:
        line_id: The bank line to dispose of.
        owner_id: The user the route proved owns the account.
        account_id: The account it must belong to.

    Returns:
        The :class:`SkippedLine`.  Its ``was_already_skipped`` is ``True``
        where the decision was already standing and this call wrote nothing.

    Raises:
        ValidationError: On any of three refusals, all of which fire BEFORE
            anything is written.  *line_id* names no line this caller holds --
            the set-operation form of the project's "404 for both not-found
            and not-yours" rule.  An accepted match already answers it, which
            is the two-answers state ruling **R-HP** forbids.  Or the source
            files its merchant as paying an account the owner holds (ruling
            **R-JI**), which is money that moved between two of their own
            accounts rather than a line explained by nothing.
    """
    line = _line_on(line_id, owner_id, account_id)
    if line is None:
        raise ValidationError(_NO_SUCH_LINE)

    standing = _standing_skip(line_id, account_id)
    if standing is not None:
        # **A repeat is the same decision, so it is an outcome and not a
        # refusal.**  Reported as such rather than absorbed silently: see
        # :attr:`SkippedLine.was_already_skipped`.
        return SkippedLine(
            skip_id=standing.id, line=as_bank_line(line),
            was_already_skipped=True,
        )

    # **The pass's own predicate, asked of ONE line**
    # (:func:`~._undisposed.matched_among`).  A second spelling here
    # would be free to disagree with the list the screen drew the card from,
    # which is how a door comes to refuse what a screen offered -- and this one
    # refuses, so the disagreement would be visible to the owner as a button
    # that does not work.
    if matched_among(frozenset({line_id}), account_id):
        raise ValidationError(_ALREADY_MATCHED)

    # **The SOURCE's own observation, ruling R-JI, asked through the ONE
    # reader that owns this vocabulary** (:func:`~._vocabulary
    # .filed_merchants`).  A line whose merchant a source files as
    # paying an account the owner holds is not "explained by nothing" -- the
    # money moved, and the card arc will pair it -- so recording that decision
    # would store a claim the app already knows to be false.  Asked of the
    # LINE's merchant, and a line naming none contributes nothing, which is
    # that reader's own totality rule rather than a guard restated here.  A
    # payment made TO this card is not refused: the app does pair one, with its
    # transfer, so skipping it is the owner's to choose (task#5052).
    if (
        line.merchant_id is not None
        and line.merchant_id in filed_merchants(account_id).account_payments
    ):
        raise ValidationError(SKIP_SHUT_PAYS_AN_ACCOUNT)

    skip = StatementLineSkip(
        bank_statement_line_id=line_id,
        account_id=account_id,
        user_id=owner_id,
    )
    db.session.add(skip)
    # FLUSHED so the act has an id before it is reported, which is the
    # discipline ``money_writer.attach`` keeps: a receipt naming an act the
    # caller cannot address is a receipt nothing can act on.
    db.session.flush()

    log_event(
        _logger, logging.INFO, EVT_STATEMENT_LINE_SKIPPED, BUSINESS,
        "A bank line was recorded as explained by nothing.",
        user_id=owner_id, account_id=account_id, line_id=line_id,
        skip_id=skip.id,
    )
    return SkippedLine(
        skip_id=skip.id, line=as_bank_line(line), was_already_skipped=False,
    )


def unskip_line(skip_id: int, owner_id: int, account_id: int) -> int:
    """Undo one skip, putting its bank line back among the ones to explain.

    Ruling **bank_import:R-JG**.  Does NOT commit -- the route owns the session
    boundary.

    **It destroys the decision rather than answering it**, which is what makes
    the table a state rather than a log: the forensic record of the skip having
    existed is ``system.audit_log``'s, written by the DELETE trigger every
    ``budget`` table carries, with the whole old row and the acting user id.
    The module docstring of
    :mod:`app.models.statement_line_skip` carries the whole argument.

    **It removes NOTHING else, and that is the difference from**
    :func:`~._release.release_match`.  That door destroys the rows its act
    CREATED, so its control needs a confirmation naming them; a skip created
    nothing, so undoing one takes nothing back and needs none.

    Args:
        skip_id: The act to undo.
        owner_id: The user the route proved owns the account.
        account_id: The account it must belong to.

    Returns:
        The bank line that is unexplained again.

    Raises:
        ValidationError: When *skip_id* names no skip on this owner's account.
            Raised rather than ignored because this door names ONE act on
            purpose -- :func:`~._release.release_match`'s own rule.
    """
    skip = (
        db.session.query(StatementLineSkip)
        .filter(
            StatementLineSkip.id == skip_id,
            StatementLineSkip.account_id == account_id,
            StatementLineSkip.user_id == owner_id,
        )
        .one_or_none()
    )
    if skip is None:
        raise ValidationError(_NO_SUCH_SKIP)

    line_id = skip.bank_statement_line_id
    db.session.delete(skip)
    # FLUSHED so the row is really gone before the caller re-derives a pass
    # from this session -- the ordering :func:`~._release.release_match` keeps
    # for the same reason: the screen a door answers with must not be built
    # over the state the door replaced.
    db.session.flush()

    log_event(
        _logger, logging.INFO, EVT_STATEMENT_LINE_UNSKIPPED, BUSINESS,
        "A skip was undone; its bank line is waiting to be explained again.",
        user_id=owner_id, account_id=account_id, line_id=line_id,
        skip_id=skip_id,
    )
    return line_id
