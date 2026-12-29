"""What has been recorded for an account, for the page that shows it.

Read-only, and separate from :mod:`._record` for the reason every package here
splits that way: the write door and the reader answer different questions, and a
reader living inside the door is a reader nobody can call without one.

Services-boundary discipline: plain data in, frozen dataclasses out, no Flask
import.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import InstrumentedAttribute

from app.exceptions import NotFoundError
from app.extensions import db
from app.models.account import Account
from app.models.merchant_rule import MerchantRule
from app.models.ref import StatementSource
from app.models.statement_import import (
    BankStatementLine,
    StatementImport,
    StatementLineSighting,
)
from app.models.statement_line_skip import StatementLineSkip
from app.models.statement_match import StatementMatchMember

from ._adapters import (
    adapter_for,
    exact_balance_day_source_ids,
    supported_sources,
)
from ._anchor import (
    ImportedBalance,
    PlacementRelease,
    dated_outside,
)
from ._balance import BankRecord, file_names_of


@dataclass(frozen=True)
class SourceOption:
    """One adapter a user may import this account's files with.

    Attributes:
        value: The :class:`~app.enums.StatementSourceEnum` member's value --
            what the form submits and what
            :func:`~._adapters.parse_statement` resolves.
        label: The human-readable name, from ``ref.statement_sources``.
        file_types: The files the form's picker shows
            (:attr:`~._adapters.SourceAdapter.file_types`).
        download_note: What to ask the bank for
            (:attr:`~._adapters.SourceAdapter.download_note`).
    """

    value: str
    label: str
    file_types: str
    download_note: str


def available_sources(account: Account) -> "list[SourceOption]":
    """Return the sources a user may choose for *account*, labelled.

    The INTERSECTION of three facts, and it is an intersection deliberately: the
    ref table says which sources the database knows about,
    :func:`~._adapters.supported_sources` says which ones have a parser, and
    :meth:`~._adapters.SourceAdapter.fits` says which are for this KIND of
    account.  A row seeded ahead of its adapter -- which is exactly what happens
    when a later leaf seeds a source before writing its reader -- must not be
    offerable, a parser whose ref row is missing must not be silently
    unlabelled, and a choice the door refuses every file of
    (:func:`~._identity.verify_account_kind`, which asks the same method) is not
    a choice.

    Args:
        account: The account whose statements page is being drawn.

    Returns:
        One :class:`SourceOption` per usable source, in enum declaration order.
        EMPTY for a debt that is not a card: no reader answers for the sign its
        bank would state a balance in.
    """
    labels = dict(
        db.session.query(StatementSource.name, StatementSource.display_name)
        .all()
    )
    return [
        SourceOption(
            value=member.value,
            label=labels[member.value],
            file_types=adapter_for(member).file_types,
            download_note=adapter_for(member).download_note,
        )
        for member in supported_sources()
        if member.value in labels and adapter_for(member).fits(account)
    ]


@dataclass(frozen=True)
class RecordedSpan:
    """What an account's imports have recorded, in total.

    Attributes:
        line_count: How many lines are recorded.
        runs: The days the files DECLARE, as ``(first, last)`` for each unbroken
            stretch, ascending.  Empty exactly when nothing is imported, which is
            what a page may call *nothing recorded*: a file covering a quiet
            month holds no line and still records its days.
        net_amount: The signed sum of every recorded line.  Shown because it is
            the one figure that says at a glance whether a record is plausible;
            it is NOT compared against any app balance here, which is
            :mod:`app.services.bank_agreement`'s subject.
    """

    line_count: int
    runs: "list[tuple[date, date]]"
    net_amount: Decimal


def recorded_span(account_id: int, record: BankRecord) -> RecordedSpan:
    """Return what *account_id* has recorded, for the statements page to state.

    **The days are the files', never the lines'** (task#5115): a first and last
    LINE day leaves out the quiet days at either end, and claims as covered a
    gap between two files that nobody imported -- finding#1516's reading, on
    another page.

    Args:
        account_id: The account to summarise.
        record: Its :func:`~._balance.bank_record`, taken from the caller
            because :func:`import_history` needs the same one.

    Returns:
        Its :class:`RecordedSpan`.  An account with nothing recorded gets a zero
        count, no run and a ``$0.00`` net, which is the honest answer rather
        than an absence the caller has to branch on.
    """
    return RecordedSpan(
        line_count=(
            db.session.query(db.func.count(BankStatementLine.id))
            .filter(BankStatementLine.account_id == account_id)
            .scalar()
        ),
        runs=[(run.first_day, run.last_day) for run in record.runs],
        net_amount=(
            record.cumulative[-1] if record.cumulative else Decimal("0.00")
        ),
    )


def matches_by_import(account_id: int) -> "dict[int, list[int]]":
    """Return which accepted matches name a line each of *account_id*'s imports ALONE holds.

    What :func:`~._undo.delete_import` releases.

    **A line another import also sighted is not this import's to lose**
    (ruling **R-BI10**, plan step ``bank_import:X-f6b-1``): deleting this
    import leaves that line standing, so a match naming it is released by
    nothing and is absent here.  *It read every line this import FIRST
    recorded until that step*, which released matches on lines a later
    re-import had sighted and would now keep.

    Args:
        account_id: The account whose imports to read.

    Returns:
        ``{import_id: [match_id, ...]}``, each list ascending, covering only
        the imports that alone hold a matched line.  An import with none is
        absent.
    """
    sole = StatementLineSighting.sole_import_of_each_line(account_id)
    rows = (
        db.session.query(sole.c.import_id, StatementMatchMember.match_id)
        .join(
            StatementMatchMember,
            StatementMatchMember.bank_statement_line_id == sole.c.line_id,
        )
        .filter(StatementMatchMember.account_id == account_id)
        .distinct()
        .order_by(sole.c.import_id, StatementMatchMember.match_id)
        .all()
    )
    by_import: "dict[int, list[int]]" = {}
    for import_id, match_id in rows:
        by_import.setdefault(import_id, []).append(match_id)
    return by_import


def skips_by_import(account_id: int) -> "dict[int, int]":
    """Return how many SKIP decisions each import's own lines hold.

    Plan step ``bank_import:X-gj-4a``, ruling **bank_import:R-JG**.  A skip
    claims nothing but its own line, so
    ``fk_statement_line_skips_line_account`` CASCADES rather than refusing a
    delete -- which means deleting an import destroys the owner's own answers,
    silently, unless something counts them.  Its OWN lines are the ones no
    other import sighted (:meth:`~app.models.statement_import
    .StatementLineSighting.sole_import_of_each_line`), for the reason
    :func:`matches_by_import` gives: a line another import holds survives
    the delete, and its skip with it.

    :func:`~._undo.delete_import` counts them here, before they go.

    Args:
        account_id: The account whose imports to read.

    Returns:
        ``{import_id: count}``, covering only the imports that alone hold a
        skipped line.  An import with none is absent.
    """
    sole = StatementLineSighting.sole_import_of_each_line(account_id)
    rows = (
        db.session.query(sole.c.import_id, db.func.count(StatementLineSkip.id))
        .join(
            StatementLineSkip,
            StatementLineSkip.bank_statement_line_id == sole.c.line_id,
        )
        .filter(StatementLineSkip.account_id == account_id)
        .group_by(sole.c.import_id)
        .all()
    )
    return dict(rows)


@dataclass(frozen=True)
class OwnedLines:
    """The lines one import ALONE holds, as the two facts a delete needs.

    Attributes:
        count: How many there are -- the lines that GO with the import.
        days: Every day one of them posts on, ascending -- what a placement
            release is keyed on (:class:`~._anchor.LineChange`).  All of them
            and not the earliest, because a placement rests on the days that
            were imported when it was worked out and may hold only the last.
    """

    count: int
    days: "tuple[date, ...]"


def lines_by_import(account_id: int) -> "dict[int, OwnedLines]":
    """Return, per import that alone holds a line, how many and on which days.

    :func:`~._undo.delete_import` reads it to say how many lines went and
    which days the placements it releases are asked about.

    **The lines an import holds ALONE, since plan step ``bank_import:X-f6b-1``**
    (ruling **R-BI10**): deleting the import removes exactly those
    (``budget.remove_line_left_unsighted``), so this is what the receipt
    counts and the days the release is keyed on.  A line another import also
    sighted stays, and an import that sighted nothing on its own -- a
    re-import of a span already held -- is absent: it removes nothing and so
    releases nothing.

    Args:
        account_id: The account whose imports to read.

    Returns:
        ``{import_id: OwnedLines}``, covering only the imports that alone
        hold a line.
    """
    sole = StatementLineSighting.sole_import_of_each_line(account_id)
    rows = (
        db.session.query(
            sole.c.import_id,
            db.func.count(BankStatementLine.id),
            db.func.array_agg(BankStatementLine.posted_on.distinct()),
        )
        .join(BankStatementLine, BankStatementLine.id == sole.c.line_id)
        .filter(BankStatementLine.account_id == account_id)
        .group_by(sole.c.import_id)
        .all()
    )
    return {
        import_id: OwnedLines(count=count, days=tuple(sorted(days)))
        for import_id, count, days in rows
    }


def _orphan_merchants_by(
    account_id: int, holder: "InstrumentedAttribute[int]",
) -> "dict[int, list[int]]":
    """Return which merchants each value of *holder* is the ONLY one still naming.

    **THE one spelling of the question both removal doors ask** (step#1241,
    ``CLAUDE.md`` rule 14): a merchant is forgotten when no surviving sighting
    names it and no standing rule is about it (plan step
    ``bank_import:X-gd-1``; the key moved onto the sighting at
    ``bank_import:X-f6b-1b``, ruling **R-BI16**).  A removal takes every
    sighting sharing one value of a column -- an import's, or a line's -- so
    it orphans exactly the unanswered merchants whose naming sightings ALL
    share that value.  ONE distinct value across them means the removal of
    that value takes the last; a merchant two values name survives either
    removal and is absent here.  Served by
    ``idx_statement_line_sightings_account_merchant``.

    Args:
        account_id: The account whose sightings to read.  The sightings'
            account is what scopes it; a sighting's merchant is held to its
            account by ``fk_statement_line_sightings_merchant_account``.
        holder: The sighting column a removal empties of sightings:
            :attr:`~app.models.statement_import.StatementLineSighting.import_id`
            or ``.line_id``.

    Returns:
        ``{holder_value: [merchant_id, ...]}``, each list ascending, covering
        only the values whose removal would orphan a merchant.
    """
    answered = (
        db.session.query(MerchantRule.merchant_id)
        .filter(MerchantRule.account_id == account_id)
    )
    rows = (
        db.session.query(db.func.min(holder), StatementLineSighting.merchant_id)
        .filter(
            StatementLineSighting.account_id == account_id,
            StatementLineSighting.merchant_id.isnot(None),
            StatementLineSighting.merchant_id.notin_(answered),
        )
        .group_by(StatementLineSighting.merchant_id)
        .having(db.func.count(db.distinct(holder)) == 1)
        .order_by(StatementLineSighting.merchant_id)
        .all()
    )
    by_holder: "dict[int, list[int]]" = {}
    for value, merchant_id in rows:
        by_holder.setdefault(value, []).append(merchant_id)
    return by_holder


def orphan_merchants_by_import(account_id: int) -> "dict[int, list[int]]":
    """Return which merchants each import is the ONLY thing still naming.

    Plan step ``bank_import:X-gr``, finding **BI-490**: deleting an import
    takes its sightings, so it orphans exactly the unanswered merchants that
    only its own sightings name (:func:`_orphan_merchants_by`).
    :func:`~._undo.delete_import` reads the list before the rows go and
    deletes it after (:func:`~._merchants.forget_merchants`).

    **Read over the SIGHTINGS and not over the lines' derived merchant**,
    because that is the question: an import's deletion takes its sightings,
    and a merchant no surviving sighting names is one no line's read can
    answer -- so a merchant named on a line only by THIS import's sighting is
    orphaned even where another import also sighted the line under another
    word, and the line's read moves to the survivor's word with nothing to
    repair (finding **BI-504**, which the stored key made a stale copy of).

    A merchant named by NO sighting is not attributed to any import, and
    none exists to attribute: :func:`~._merchants.resolve_merchants` creates
    a row only for a word this pass then writes onto a sighting, in the same
    statement pass, and nothing rewrites a sighting's merchant afterwards.
    Measured on the developer's own database 2026-09-12: 67 merchants, 0
    named by no line.

    Args:
        account_id: The account whose imports to read.

    Returns:
        ``{import_id: [merchant_id, ...]}``, each list ascending, covering
        only the imports that would orphan a merchant.  An import with none is
        absent.
    """
    return _orphan_merchants_by(account_id, StatementLineSighting.import_id)


def orphan_merchants_by_line(account_id: int) -> "dict[int, list[int]]":
    """Return which merchants each recorded line is the ONLY thing still naming.

    step#1241 (ruling#5281): removing one line takes every sighting of it,
    whichever imports wrote them, so it orphans the unanswered merchants that
    only that line's sightings name (:func:`_orphan_merchants_by`), as
    :func:`orphan_merchants_by_import` is for an import.
    :func:`~._line_removal.remove_line` deletes the list.

    Args:
        account_id: The account whose lines to read.

    Returns:
        ``{line_id: [merchant_id, ...]}``, each list ascending, covering only
        the lines that would orphan a merchant.  A line with none is absent.
    """
    return _orphan_merchants_by(account_id, StatementLineSighting.line_id)


@dataclass(frozen=True)
class ImportRecord:  # pylint: disable=too-many-instance-attributes
    """One import as the page shows it: what it did.

    Pylint: too-many-instance-attributes -- **eight because the page's import
    row shows eight things** (8/7), not because the value wants splitting.
    What deleting it would take back is asked when Delete is pressed and not
    before (step#7253).
    ``StatementLine``, ``CandidateRow``, ``CreatedPurchase`` and
    ``PurchaseDestination`` carry the same disable for the same reason: a row
    that genuinely states N things is not improved by hiding ``N - 7`` of them.

    **Its two counts and its window are DERIVED** (plan step
    ``bank_import:X-f6b-1``, ruling **R-IY**): what a file held is how many
    sightings its import wrote, what it added is how many of those lines it
    sighted FIRST (:meth:`~app.models.statement_import.StatementLineSighting
    .counts_by_import`), and the window is the one the import declared.  The
    columns that stored the counts were a cache with no reconciler, and this
    class's earlier paragraph about a "live" count beside them argued from a
    premise -- that only the import's own cascade removes a line -- which the
    sighting relation made false: a line goes with its LAST sighting, so an
    import's own line count is exactly the kind of figure a stored column
    could drift from.

    Attributes:
        import_id: The act, so a delete control can name it.
        created_at: When it ran.
        file_name: What was uploaded.
        declared_start: The first day the import declared it answers for.
        declared_end: The last.
        line_count: Lines this file showed that are still recorded -- the
            sightings this import wrote that stand.  What the file held
            until a line it showed is removed on its own (step#1241): that
            takes the line's every sighting, so the count of each import
            that showed it drops by one while the file is unchanged.
        recorded_count: Lines this act was the first to sight.  The
            difference from :attr:`line_count` is the overlap with what was
            already known, and showing it is what makes idempotency VISIBLE.
        balance: What the file said the account held and how firmly, or
            ``None`` when it stated no balance.  How firmly is worked out from
            the statements standing NOW, so deleting the one that confirmed it
            changes this row too (**ruling#5086**).
    """

    import_id: int
    created_at: datetime
    file_name: str
    declared_start: date
    declared_end: date
    line_count: int
    recorded_count: int
    balance: "ImportedBalance | None"


#: How many imports one page of the statements page's imports table lists.
#:
#: 20, the bound the table held before it had pages (finding#1458): a page
#: section an owner reads at a glance.  Until step#1241 it was the ONLY page,
#: so an import older than the twentieth could not be reached at all -- and
#: the oldest import is the one that first sighted nearly every line, which
#: is the one the import refusals most often send the owner to delete.
IMPORTS_PER_PAGE: int = 20


def _pages_for(import_count: int) -> int:
    """Return how many pages *import_count* imports fill, which is at least one.

    Ceiling division by :data:`IMPORTS_PER_PAGE`: 20 imports fill one page and
    21 fill two.  **At least one**, because an account nobody has imported into
    still has its one page, which shows that nothing is recorded; the last
    page is never page 0.

    Args:
        import_count: How many imports the account has.

    Returns:
        The number of the last page.
    """
    return max(1, (import_count + IMPORTS_PER_PAGE - 1) // IMPORTS_PER_PAGE)


def _import_count(account_id: int) -> int:
    """Return how many imports *account_id* has, every page's together.

    Narrowed by account alone, as :func:`import_history` narrows its rows: an
    import belongs to one account, and the route has already proved that
    account is the caller's.

    Args:
        account_id: The account whose imports to count.

    Returns:
        The count, zero for an account nobody has imported into.
    """
    return (
        db.session.query(db.func.count(StatementImport.id))
        .filter(StatementImport.account_id == account_id)
        .scalar()
    )


def last_import_page(account_id: int) -> int:
    """Return the number of the last (oldest) page of *account_id*'s imports.

    For the delete door, which comes back to the page it was pressed on or to
    this one when that page is gone: deleting the only import on the last page
    takes that page with it.  The same count and the same arithmetic
    :func:`import_history` pages by, so the door can never land on a page
    the reader would refuse.

    Args:
        account_id: The account whose imports to count.

    Returns:
        The last page's number, from 1.
    """
    return _pages_for(_import_count(account_id))


@dataclass(frozen=True)
class ImportPage:
    """One page of an account's imports, newest first, and where it sits.

    step#1241 (finding#1458, ruling#5281): the table listed the 20 newest
    imports and no more, so an older one could not be reached to be deleted.

    Attributes:
        records: The imports on this page, newest first by
            :meth:`~app.models.statement_import.StatementImport.act_order`,
            at most :data:`IMPORTS_PER_PAGE` of them.  Empty only on the one
            page of an account nobody has imported into.
        number: Which page this is, the newest being 1.
        import_count: How many imports the account has, every page's
            together.
    """

    records: "list[ImportRecord]"
    number: int
    import_count: int

    @property
    def page_count(self) -> int:
        """Return how many pages the account's imports fill, at least one.

        Derived from :attr:`import_count` rather than stored beside it, by the
        one arithmetic :func:`last_import_page` uses.

        Returns:
            The number of the last page.
        """
        return _pages_for(self.import_count)


def import_history(account_id: int, record: BankRecord, page: int = 1) -> ImportPage:
    """Return one page of *account_id*'s imports, newest first.

    Args:
        account_id: The account whose imports to list.
        record: The account's :func:`~._balance.bank_record`, for which figure
            stands and how firmly, and which was withdrawn and why.  ONE read
            for every import on the page (plan step ``balance:X-bj-1``), and the
            caller's, because :func:`recorded_span` states its days from it.
        page: Which page, the newest being 1 (:data:`IMPORTS_PER_PAGE` to a
            page).  **Paged rather than bounded since step#1241**
            (finding#1458): the table listed the 20 newest and stopped,
            while two import refusals promised a repair inside it, and the
            oldest import -- the one that first sighted nearly every line --
            is the first to fall off a newest-first list.  Saying the bound
            on the page (finding **N-330**, 2026-08-20) stopped the
            truncation being silent; pages make every import reachable.

    Returns:
        The :class:`ImportPage`: one :class:`ImportRecord` per import on the
        page, newest first, with how many imports there are in all.
        **Values rather than ORM rows** (plan step ``bank_import:X-f6a-4``):
        the page needs facts that are not columns, its counts and how firmly
        its balance stands, and a template reaching through a mapped row for
        some and a passed-in map for the others is two shapes for one table
        section.

    Raises:
        NotFoundError: When *page* is not one of the account's pages, from 1
            to :func:`last_import_page`.  An account with no import has page
            1, empty.
    """
    import_count = _import_count(account_id)
    if not 1 <= page <= _pages_for(import_count):
        raise NotFoundError(
            f"Account {account_id} has no page {page} of imports: it has "
            f"{_pages_for(import_count)}."
        )
    imports = (
        db.session.query(StatementImport)
        .filter(StatementImport.account_id == account_id)
        .order_by(*(column.desc() for column in StatementImport.act_order()))
        .offset((page - 1) * IMPORTS_PER_PAGE)
        .limit(IMPORTS_PER_PAGE)
        .all()
    )
    if not imports:
        return ImportPage(records=[], number=page, import_count=import_count)
    # ONE aggregate for the two counts of every import on the page (plan
    # step ``bank_import:X-f6b-1``); an import absent from it wrote no
    # sighting, which is the file showing no line that R-BAL71 admits.
    counts = {
        import_id: (sighted, first)
        for import_id, sighted, first in db.session.execute(
            StatementLineSighting.counts_by_import(account_id),
        )
    }
    balances = _imported_balances(imports, record)
    records = [
        ImportRecord(
            import_id=row.id,
            created_at=row.created_at,
            file_name=row.file_name,
            declared_start=row.declared_start,
            declared_end=row.declared_end,
            line_count=counts.get(row.id, (0, 0))[0],
            recorded_count=counts.get(row.id, (0, 0))[1],
            balance=balances[row.id],
        )
        for row in imports
    ]
    return ImportPage(records=records, number=page, import_count=import_count)


def _imported_balances(
    imports: "list[StatementImport]", record: BankRecord,
) -> "dict[int, ImportedBalance | None]":
    """Return each import's balance facts as a value, by import id.

    Args:
        imports: The imports the page renders.
        record: The account's whole :class:`~._balance.BankRecord`.

    Returns:
        ``{import_id: ImportedBalance}``, ``None`` for an import whose file
        stated no balance.  ``stated_balance`` alone is tested, and that is
        exact rather than economical:
        ``ck_statement_imports_stated_balance_paired`` holds it and its day NULL
        together.  A placed figure carries the level's day and how firmly the
        record holds it; a withdrawn one carries neither and says why
        (:class:`~._anchor.PlacementRelease`); a never-placed one says only
        whether it is dated outside its file's days, which is a cause importing
        the file again cannot change (:func:`~._anchor.dated_outside`).
    """
    # Keyed by import id, which ``uq_anchor_history_statement_import`` makes
    # exact: an import owns at most one level.
    placements = {
        level.statement_import_id: (level, release)
        for level, release in record.levels
    }
    causes = file_names_of(
        release.released_by_import_id
        for _level, release in record.levels
        if release is not None and release.released_by_import_id is not None
    )
    exact = exact_balance_day_source_ids()
    balances: "dict[int, ImportedBalance | None]" = {}
    for row in imports:
        level, release = placements.get(row.id, (None, None))
        stands = level is not None and release is None
        balances[row.id] = None if row.stated_balance is None else ImportedBalance(
            stated=row.stated_balance,
            stated_on=row.stated_balance_on,
            effective_on=level.observed_on if stands else None,
            finding=None if level is not None else dated_outside(
                (row.declared_start, row.declared_end), row.stated_balance_on,
                day_is_exact=row.source_id in exact,
            ),
            evidence=record.evidence[row.id] if stands else None,
            release=None if release is None else PlacementRelease(
                placed_on=level.observed_on,
                # ``None`` once the import responsible is deleted, and for
                # a line removed on its own, whose release names no import.
                by_file_name=causes.get(release.released_by_import_id),
                lines_changed_from=release.lines_changed_from,
                released_at=release.created_at,
            ),
        )
    return balances


def recent_lines(
    account_id: int, limit: int = 25,
) -> "list[BankStatementLine]":
    """Return *account_id*'s most recently POSTED lines, newest first.

    Ordered by the bank's own day rather than by when they were recorded: the
    question the page answers is "what does my bank say happened lately", and
    an import backfilling an old span should not push older lines to the top.

    Args:
        account_id: The account whose lines to list.
        limit: How many to return.

    Returns:
        The lines, newest posted day first.
    """
    return (
        db.session.query(BankStatementLine)
        .filter(BankStatementLine.account_id == account_id)
        .order_by(
            BankStatementLine.posted_on.desc(),
            BankStatementLine.id.desc(),
        )
        .limit(limit)
        .all()
    )
