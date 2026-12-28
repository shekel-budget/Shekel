"""A database error a test makes itself, shaped as the one PostgreSQL's driver raises."""

from types import SimpleNamespace

from sqlalchemy.exc import IntegrityError


class _DriverError(Exception):
    """The driver's own error, with the packet that names the constraint it broke."""

    def __init__(self, constraint_name: str) -> None:
        """Name the constraint."""
        super().__init__(f"forged violation of {constraint_name}")
        self.diag = SimpleNamespace(constraint_name=constraint_name)


def forged_integrity_error(constraint_name: str) -> IntegrityError:
    """An ``IntegrityError`` naming *constraint_name* where psycopg names it.

    ``app.utils.db_errors.is_unique_violation`` reads
    ``exc.orig.diag.constraint_name``, so it tells this one apart exactly as it
    does one a live database raised.
    """
    return IntegrityError("stmt", {}, _DriverError(constraint_name))
