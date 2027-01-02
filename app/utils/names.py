"""When two names its owner typed are one name.

One name is one item, and so one row of the grid (ruling#6571, step#6532); a pay stub's one-off is
refused where a paycheck line has its name (ruling **R-SAL51** (b)); and a charge is asked about
where a new item would have a paid bill's (step#8039).  All compare two names here.

**Capitals and extra spaces make no other name** (a Decision on step#6532): a browser draws
"LOWES  14" and "LOWES 14" alike, so two rows of them could not be told apart.
"""

from sqlalchemy import ColumnElement, func


def name_key(name: str) -> str:
    """Return the form a name is COMPARED in: capitals and extra spaces ignored."""
    return " ".join(name.split()).lower()


def name_key_clause(name: ColumnElement[str] | str) -> ColumnElement[str]:
    """Return :func:`name_key` of a name the database holds, or is handed.

    The database's own rule that keeps one item of a name compares by this
    (``ex_transaction_templates_one_item_of_a_name``).

    Args:
        name: The column, or the name itself.
    """
    return func.lower(func.btrim(func.regexp_replace(name, r"\s+", " ", "g")))
