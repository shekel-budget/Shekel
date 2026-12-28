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

from datetime import datetime
from typing import Annotated

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func, text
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
