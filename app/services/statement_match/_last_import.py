"""When an account's newest import ran.

The Reconcile page's Done lists what was answered since then (:mod:`._done`).  What each import
recorded is on the statements page, one row an import
(:func:`~app.services.statement_import.import_history`).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a value out, no Flask
import, no clock read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.extensions import db
from app.models.statement_import import StatementImport

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from datetime import datetime


def newest_import_at(account_id: int) -> "datetime | None":
    """Return when an account's newest import ran, or ``None`` where it has none.

    What an import records by itself carries this same instant, since both are written in one
    transaction, so what was answered since the import begins AT it.

    **Newest by the act order the MODEL states**
    (:meth:`~app.models.statement_import.StatementImport.act_order`), which every reader of
    *the newest import* shares.

    Args:
        account_id: The account, which the route proved is the caller's.
    """
    return (
        db.session.query(StatementImport.created_at)
        .filter(StatementImport.account_id == account_id)
        .order_by(*(column.desc() for column in StatementImport.act_order()))
        .limit(1)
        .scalar()
    )
