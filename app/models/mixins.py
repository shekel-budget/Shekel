"""
Shekel Budget App -- What more than one kind of row can do

:class:`ArchivedOnMixin`, a definition put away and brought back, and
:class:`OptimisticLockMixin`, a row that can be open in two forms at once, each hold a
column and what is done with it.  A column alone is a type, not a mixin
(:mod:`app.models.columns`).  :func:`is_out_of_date` is the one test of a form
drawn before a later save, and :func:`reject_settle_instant` the one rule of a
day money moved on.
"""

from datetime import date, datetime

from sqlalchemy import ColumnElement, inspect
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import declared_attr

from app.extensions import db


class ArchivedOnMixin:
    """The day a bill's or a transfer's definition was archived, or no day (step#5217).

    Adds one column:

      ``archived_on`` -- DATE, NULL while the definition is not archived, which is what
                         the NULL says.  The owner's own day (``display_today``), kept
                         until the definition is brought back.

    **The day is the fact, and :attr:`is_active` is read off it.**  A month due while its item
    was archived is not owed once it comes back (**ruling#5206**), so bringing it back has
    to know when it was put away; a yes or no beside the day would be one fact in two columns.
    :attr:`is_active` has no setter, so no writer can archive a definition without its day.
    """

    archived_on = db.Column(db.Date)

    @hybrid_property
    def is_active(self) -> bool:
        """Whether this definition is not archived.  A hybrid, so a query filters by it too."""
        return self.archived_on is None

    @is_active.inplace.expression
    @classmethod
    def _is_active_in_sql(cls) -> ColumnElement[bool]:
        """:attr:`is_active` for a query."""
        return cls.archived_on.is_(None)

    def archive(self, on: date) -> None:
        """Archive this definition on the day *on*; one already archived keeps its first day.

        Archive pressed again, from a second tab, archived nothing: a gym put away Mar 15 and
        pressed again Jun 1 has been away since Mar 15.
        """
        if self.archived_on is None:
            self.archived_on = on

    def bring_back(self) -> date | None:
        """Say this definition is no longer archived, and return the day it was.

        The day is returned because it is gone once this has run, and what came due since is
        given up by it (:func:`~app.services.definition_return.give_up_the_time_archived`).
        """
        since, self.archived_on = self.archived_on, None
        return since


def is_out_of_date(drawn_at: int | None, version: int) -> bool:
    """Whether something was saved again after the form now being saved was drawn.

    A form carries the version its row had when the page was drawn.  The row's moves on when the
    row is written, so a change held in another table moves it only where its writer says so
    (:meth:`OptimisticLockMixin.bump_for_its_rows`).  Any difference is out of date, a version
    ahead of the row's too: a restored database holds an older one, and the form was not drawn
    from it.

    Args:
        drawn_at: The version the form sent, or ``None`` where it sent none.
        version: The version held now.

    Returns:
        ``True`` where they differ.  ``False`` where the form sent none, since nothing says when it
        was drawn: **that form writes over a save made since**, and only one made while this
        request runs is refused, as the row is written (:class:`OptimisticLockMixin`).  So every
        form sends its version, and a door that must have one refuses a form without it first.
    """
    return drawn_at is not None and drawn_at != version


class OptimisticLockMixin:
    """Optimistic-locking version counter for concurrently-edited rows.

    Adds one column plus the mapper configuration that activates
    SQLAlchemy's version-counter concurrency control:

      ``version_id`` -- INTEGER NOT NULL DEFAULT 1.  SQLAlchemy issues
                        ``UPDATE ... WHERE id = ? AND version_id = ?`` on
                        every flush of a dirty row, atomically increments
                        the counter in the same statement, and raises
                        ``StaleDataError`` when the rowcount is 0 -- i.e.
                        a concurrent commit already advanced the counter.

    Routes that mutate a row carrying this mixin MUST catch
    ``StaleDataError`` and surface a 409 Conflict (or a flash + redirect
    for full-page forms) so the loser retries against fresh state.  This
    is the commit C-18 / F-010 optimistic-locking contract.

    ``__mapper_args__`` is supplied via ``@declared_attr`` -- not a plain
    class attribute -- because declarative copies the mixin's
    ``version_id`` Column onto each subclass, and the ``version_id_col``
    mapper option must point at THAT subclass's own copy.  A plain
    ``{"version_id_col": version_id}`` dict would capture the mixin's
    original (unmapped) column and misconfigure every subclass.  The
    column itself is declared at class level (NOT via ``@declared_attr``)
    so the emitted DDL is byte-identical to the prior inline
    declarations; ``flask db migrate`` against a migrated schema must
    produce an empty diff.

    A model that needs its own ``__mapper_args__`` keys (e.g. polymorphic
    config) cannot use this mixin as-is -- it would have to merge the
    ``version_id_col`` entry into its own declared-attr, as
    :class:`~app.models.transaction.Transaction` does.
    """

    version_id = db.Column(
        db.Integer, nullable=False, server_default="1",
    )

    @declared_attr
    @classmethod
    def __mapper_args__(cls):
        """Map the version counter so each subclass locks on its own copy."""
        return {"version_id_col": cls.version_id}

    def changed_since(self, drawn_at: int | None) -> bool:
        """Whether this row was saved again after a form was drawn at *drawn_at*.

        :func:`is_out_of_date`, asked of this row's version.  What a page then says is the page's.
        """
        return is_out_of_date(drawn_at, self.version_id)

    def bump_for_its_rows(self) -> None:
        """Advance the counter for a change held in ANOTHER table's rows.

        A definition's counter guards what its forms show, and some of that is
        rows of a child table: its dated prices, and its dated answers for
        money left over.  A child row added or corrected changes no column of
        this one, so SQLAlchemy sends no UPDATE of it and the counter would
        stand still, and a second stale form would save over the first.

        Assigning the next value makes the flush ``UPDATE ... SET version_id =
        n + 1 WHERE id = ? AND version_id = n``: the mapper takes an assigned
        counter as the new value and still checks the loaded one, so a
        concurrent writer still raises ``StaleDataError``.  **One save
        advances it once**, whichever of its writes ask here and whatever
        column of the row it also writes: a counter already advanced and not
        yet flushed is left as it is.

        The caller asks only for a row the database holds; one being created
        has shown no form its counter.
        """
        if not inspect(self).attrs.version_id.history.has_changes():
            self.version_id = self.version_id + 1


def reject_settle_instant(value: date | None) -> date | None:
    """Return *value*, refusing a ``datetime`` where a civil DAY is required.

    **The ONE statement of finding N-179's rule**, consumed by the column's own
    ORM validator below and by :class:`app.services.settle_day.SettleDay`'s
    constructor -- which runs at the CALLER, so a wrong-typed day cannot even be
    packaged for a settle door, let alone reach a row.

    ``datetime`` subclasses ``date``, so a type annotation catches nothing and
    the value flows all the way to PostgreSQL, which coerces it into the
    ``DATE`` column on the SESSION clock -- UTC.  An instant at
    2026-03-04 04:30 UTC is 2026-03-03 23:30 Eastern, so the row stores
    2026-03-04: one day later than the user's civil day, silently, which is
    exactly the UTC-vs-display split ruling **R-DH (b)** exists to delete,
    reintroduced one layer down.  Measured during the X-f1 conversion: 16 test
    sites handed the seam an instant and 8 of them stayed GREEN while doing it,
    one writing a journal entry whose ``DATE`` column held
    ``2026-03-20T13:00:00+00:00``.

    Args:
        value: The candidate settle day, or ``None``.

    Returns:
        *value* unchanged, so the function composes into an assignment.

    Raises:
        TypeError: When *value* is a ``datetime``.  A programming error at the
            call site rather than user input -- no form can submit an instant
            into a date field -- so it is not a ``ValidationError``.
    """
    if isinstance(value, datetime):
        raise TypeError(
            f"A settle day must be a date, got datetime {value!r}.  A "
            "settle records the CIVIL DAY its money moved, and an instant "
            "handed here is truncated by PostgreSQL on the session clock "
            "(UTC), so an evening-Eastern settle would be filed on the "
            "following day.  Pass the user's civil day -- display_today(), or "
            "the day the bank showed."
        )
    return value
