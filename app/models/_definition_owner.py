"""
Shekel Budget App -- What makes a row one definition's: a bill's, an income's or a transfer's.

A price (:mod:`app.models.template_amount_version`), a deleted month
(:mod:`app.models.deleted_occurrence`) and a schedule (:mod:`app.models.recurrence_rule`) each
belong to one :class:`~app.models.transaction_template.TransactionTemplate` or one
:class:`~app.models.transfer_template.TransferTemplate`.  The two are two tables, so the row
holds a key to each and leaves one empty: the key says which kind its owner is.  A schedule may
be a payroll line's too, so its own table says how many of its three keys are set.
"""

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, text
from sqlalchemy.orm import MappedColumn, mapped_column


def definition_key(table: str, kind: str) -> MappedColumn[int | None]:
    """The key of a row of *table* to the definition it belongs to, where that is of *kind*.

    The database deletes the row with its definition, whatever deletes the definition: a page, a
    restore, a statement typed by hand (finding **F-6**).

    Args:
        table: The table's name, which names the key.
        kind: ``transaction`` for a bill or an income, ``transfer`` for a transfer.

    Returns:
        The column ``<kind>_template_id``, NULL where the owner is of another kind.
    """
    return mapped_column(
        Integer,
        ForeignKey(
            f"budget.{kind}_templates.id", name=f"fk_{table}_{kind}_template_id",
            ondelete="CASCADE",
        ),
        nullable=True,
    )


def one_definition(table: str) -> CheckConstraint:
    """The rule that a row of *table* belongs to one definition: never to two, never to none.

    Args:
        table: The table's name, which names the rule.

    Returns:
        The CHECK.  ``<>`` between two tests for NULL is true where one alone holds.
    """
    return CheckConstraint(
        "(transaction_template_id IS NULL) <> (transfer_template_id IS NULL)",
        name=f"ck_{table}_one_owner",
    )


def one_for_each_definition(name: str, kind: str, *columns: str) -> Index:
    """The rule that a definition of *kind* has one row at most for each value of *columns*.

    Also what a definition's rows are loaded by.  Rows of the other kind are left out, since an
    index over their NULL key answers nothing, and two rows empty in the same column count as
    the same.

    Args:
        name: The index's name.
        kind: As :func:`definition_key` takes it.
        columns: The columns that tell a definition's rows apart.

    Returns:
        The unique index.
    """
    key = f"{kind}_template_id"
    return Index(
        name, key, *columns,
        unique=True,
        postgresql_where=text(f"{key} IS NOT NULL"),
        postgresql_nulls_not_distinct=True,
    )
