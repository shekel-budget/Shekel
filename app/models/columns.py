"""
Shekel Budget App -- Columns that more than one table has, each declared once.

``user_id: Mapped[OwnerId]`` on a model is the whole column: its SQL type, its key and what a
delete of its parent does, whether it may be empty, and its default.  A table whose column
differs in any of these declares its own.  A column that comes with something done to it is a
mixin's still (:mod:`app.models.mixins`, :mod:`app.models._due_date`).

Most stand at the head of the model's class.  A column's place there decides nothing in the
database, and every reader names the column.  Pylint does read the order: five lines alike in
two models are repeated code to it, so two that share as many keep them in orders of their own.

**A foreign key declared by a type takes PostgreSQL's own name for it**, ``<table>_<column>_fkey``:
one type serves every table, and a name is one table's.  A key that carries its table's name is a
function of it where tables share the key (:func:`owner_key`, :func:`amount_source_key`,
:mod:`app.models._definition_owner`), and its model's own where one table has it.
"""

from datetime import date, datetime
from typing import Annotated

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.orm import MappedColumn, mapped_column

from app.utils.bearer_tokens import TOKEN_HASH_LENGTH

#: Whose row it is.  The CASCADE is what this key does when a user's delete reaches it, and no
#: promise that one can: ``budget.transactions`` refuses it for a user who has any
#: (:class:`~app.models.transaction.Transaction`), and nothing in ``app/`` deletes a user.
OwnerId = Annotated[int, mapped_column(
    Integer, ForeignKey("auth.users.id", ondelete="CASCADE"), nullable=False,
)]

#: Whose row it is, in a table that holds one row for a user at most.
OneToOneOwnerId = Annotated[int, mapped_column(
    Integer, ForeignKey("auth.users.id", ondelete="CASCADE"), nullable=False, unique=True,
)]

#: The account a row of its history, its terms or its imports is about, and goes with.
AccountId = Annotated[int, mapped_column(
    Integer, ForeignKey("budget.accounts.id", ondelete="CASCADE"), nullable=False,
)]

#: The account a table holds one row for at most: its loan terms, its investment settings, or how
#: fast a home gains value.
OneToOneAccountId = Annotated[int, mapped_column(
    Integer, ForeignKey("budget.accounts.id", ondelete="CASCADE"), nullable=False, unique=True,
)]

#: The job a raise or a paycheck line is part of, and goes with.
SalaryProfileId = Annotated[int, mapped_column(
    Integer, ForeignKey("salary.salary_profiles.id", ondelete="CASCADE"), nullable=False,
)]

#: The scenario a row is planned in, and goes with.
ScenarioId = Annotated[int, mapped_column(
    Integer, ForeignKey("budget.scenarios.id", ondelete="CASCADE"), nullable=False,
)]

#: How far a row of the plan has got.
StatusId = Annotated[int, mapped_column(
    Integer, ForeignKey("ref.statuses.id", ondelete="RESTRICT"), nullable=False,
)]

#: The place of a row in its owner's list, lowest first; each list breaks a tie its own way.
SortOrder = Annotated[int, mapped_column(
    Integer, nullable=False, default=0, server_default=text("0"),
)]

#: False retires the row: it does no new work, and what it has done stands.  A user's says whether
#: they may sign in.
ActiveFlag = Annotated[bool, mapped_column(
    Boolean, nullable=False, default=True, server_default=text("true"),
)]

#: True where the owner changed the row by hand, so its item's schedule never writes over it.
OverrideFlag = Annotated[bool, mapped_column(
    Boolean, nullable=False, default=False, server_default=text("false"),
)]

#: True while the row is hidden with its archived item, and nothing else: bringing the item back
#: shows it again, and every balance leaves it out meanwhile.  A month its owner DELETED has no
#: row, but a record on the item (:mod:`app.models.deleted_occurrence`).
DeletedFlag = Annotated[bool, mapped_column(
    Boolean, nullable=False, default=False, server_default=text("false"),
)]

#: WHICH OCCURRENCE of its definition's schedule a row of the plan is: the date the schedule named
#: when the recurrence engine wrote it (plan step **R17**).  Since step#5216 it is a row's
#: identity only while it holds no place in a schedule's line (:data:`PlaceInLine`, ruling#5682):
#: a placed row's is its DATE, which a change of its schedule's dates moves.  This and the two
#: types below are part of what the row IS, and deliberately not in
#: ``recurrence_engine._amounts.DerivedRowFields``, what the definition DERIVES for a period: a
#: maintain pass writes those onto every row it keeps.  It rewrites this one for one reason alone:
#: the row's place has a new date, today or later (ruling#5204, ``app/services/_line_dates.py``).
#:
#: **It is what makes a MOVED row durable**, which is finding **D57**.  The generate pass used to
#: ask "does this PAY PERIOD hold a row", so a row the owner moved to a neighbouring paycheck
#: emptied the period its occurrence named and the next whole-schedule pass wrote a second one:
#: measured on a production clone 2026-08-27 at **8 rows from ONE pass**, seven of them already
#: Paid.  ``pay_period_id`` is the FUNDING and the owner may move it; this column is the cadence.
#:
#: NULL where the row answers no occurrence; each model says which of its rows do not.
OccursOn = Annotated[date | None, mapped_column(Date, nullable=True)]

#: WHICH PLACE IN ITS SCHEDULE'S LINE a row of the plan answers (step#5216, ruling#5682): the 1st,
#: 2nd, 3rd... occurrence of its definition's schedule, numbered as the walk numbers it
#: (``recurrence._occurrence._numbered``, from the ``from_place`` of its terms).  A change of when
#: the bills fall due re-dates the line, so the date an occurrence falls due on can move while its
#: place does not, and what the owner did to it (paid it, deleted it, gave it its own price) stays
#: with it.  It is the unique key of a row that has one
#: (``idx_transactions_template_scenario_place``, ``idx_transfers_template_scenario_place``).
#:
#: **NULL where the row answers no place**, which ``occurs_on`` alone decided when the migration
#: gave each existing row its place (``6b51949c2c1b``, whose docstring lists every kind): a row no
#: schedule wrote, and a dated row OFF its definition's schedule.  **That last NULL is the stored
#: fact**, and no later save works it out again from the row's date: which row answers each date
#: is settled once, when a line begins (:mod:`app.services.line_start`, task#6406).
PlaceInLine = Annotated[int | None, mapped_column(Integer, nullable=True)]

#: WHICH OF ITS DEFINITION'S PRICE SERIES prices a row of the plan, if one does
#: (``TemplateAmountVersion.series_number``, whose module says why there can be several;
#: step#5216's task#6205).  A row keeps the number it was written with, so a bill left due by an
#: old schedule goes on reading that schedule's price; one a new schedule's line takes in is the
#: one exception (``line_start.begin_the_line``).
#:
#: NULL where none does; each model says which of its rows those are, and the CHECK that holds it.
PriceSeriesNumber = Annotated[int | None, mapped_column(Integer, nullable=True)]

#: When the row was written: the instant its transaction BEGAN, by the database's clock.  Of two
#: transactions the later to begin can be the first to commit, so it puts no two rows in order.  A
#: table whose rows are never edited has this alone: an ``updated_at`` there would say they are.
CreatedAt = Annotated[datetime, mapped_column(
    DateTime(timezone=True), nullable=False, server_default=func.now(),
)]

#: When the row was last saved, as :data:`CreatedAt` says when it was written.
UpdatedAt = Annotated[datetime, mapped_column(
    DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
)]

#: The SHA-256, as lowercase hex, of the token a browser's cookie carries
#: (:mod:`app.utils.bearer_tokens`).
TokenHash = Annotated[str, mapped_column(String(TOKEN_HASH_LENGTH), nullable=False)]


def owner_key(table: str) -> MappedColumn[int]:
    """Whose row of *table* it is, by a key the table's migration named.

    :data:`OwnerId` but for the name.

    Args:
        table: The table's name, which names the key.

    Returns:
        The column ``user_id``.
    """
    return mapped_column(
        Integer,
        ForeignKey("auth.users.id", name=f"fk_{table}_user_id", ondelete="CASCADE"),
        nullable=False,
    )


def amount_source_key(table: str) -> MappedColumn[int | None]:
    """The relation that prices a row of *table*, or NULL where the row states its own figure.

    RESTRICT: a relation deleted from under a row it prices would leave one that claims a figure
    it does not have, so the database refuses the delete (ruling **R-FI**).

    Args:
        table: The table's name, which names the key.

    Returns:
        The column ``amount_source_id``.
    """
    return mapped_column(
        "amount_source_id", Integer,
        ForeignKey(
            "ref.amount_sources.id", name=f"fk_{table}_amount_source_id", ondelete="RESTRICT",
        ),
        nullable=True,
    )
