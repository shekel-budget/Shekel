"""
Shekel Budget App -- The columns more than one table has, each declared once.

``user_id: Mapped[OwnerId]`` on a model is the whole column: its SQL type, its key and what a
delete of its parent does, whether it may be empty, and its default.  A model names each column
it has, so one whose column differs in any of these declares its own, and says why there.

Most stand at the head of the model's class.  Where one stands decides nothing: a table's own
order is its migrations', and every reader names the column.

**A foreign key declared here takes PostgreSQL's own name for it**, ``<table>_<column>_fkey``: one
type serves every table, and a name is one table's.  A key that carries its table's name is a
function of it, where two tables share the key (:func:`amount_source_key`,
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

#: The account a row of its history, its terms or its imports is about, and goes with.
AccountId = Annotated[int, mapped_column(
    Integer, ForeignKey("budget.accounts.id", ondelete="CASCADE"), nullable=False,
)]

#: The account a table holds one row for at most, its loan terms or its investment settings.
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

#: The place its owner gave a row in a list, lowest first; each list breaks a tie its own way.
SortOrder = Annotated[int, mapped_column(
    Integer, nullable=False, default=0, server_default=text("0"),
)]

#: False archives the row: it does no new work, and what it has done stands.
ActiveFlag = Annotated[bool, mapped_column(
    Boolean, nullable=False, default=True, server_default=text("true"),
)]

#: A yes or no that is no until something says yes.
OffFlag = Annotated[bool, mapped_column(
    Boolean, nullable=False, default=False, server_default=text("false"),
)]

#: The instant the database wrote the row.  A table whose rows are never edited has this alone:
#: an ``updated_at`` there would say they are.
CreatedAt = Annotated[datetime, mapped_column(
    DateTime(timezone=True), nullable=False, server_default=func.now(),
)]

#: The instant the row was last saved.
UpdatedAt = Annotated[datetime, mapped_column(
    DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
)]

#: The SHA-256, as lowercase hex, of the token a browser's cookie carries
#: (:mod:`app.utils.bearer_tokens`).
TokenHash = Annotated[str, mapped_column(String(TOKEN_HASH_LENGTH), nullable=False)]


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
