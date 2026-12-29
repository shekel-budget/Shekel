"""A per-row DERIVATION whose name on the class refuses to key a query.

:class:`DerivedFlag` is for a fact read off ANOTHER table's row: a generated row's flags are
its template's, and a definition repeats when it has a rule.  A query over this table's class
cannot ask one without stating the rule a second time in SQL (ruling **R-IZ**), so a query that
tries fails to build.
"""

from typing import NoReturn


class DerivedFlag(property):
    """A property whose name on the CLASS refuses every use a query makes of it.

    A plain ``property`` read on its class answers itself, and compares ``False`` to
    everything, so ``filter_by(flag=True)`` returned no rows with no error (measured
    2026-09-11).  This one answers itself there too, and raises when it is compared, tested
    or handed to SQL.  On a row it is a ``property`` like any other.

    A ``hybrid_property`` was rejected: its SQL body would be the second spelling, and no
    query keys on one of these.  A name given as a STRING, ``text("...")``, is raw SQL and
    never reaches here.
    """

    def _refuse(self, *_args: object, **_kwargs: object) -> NoReturn:
        """Raise the one refusal; bound below to every operator a query uses."""
        raise TypeError(
            f"{self.fget.__qualname__} is a per-row derivation, not a column, so it "
            "cannot key a query: its answer is read off another table's row "
            "-- a generated row's flag is its template's, a definition's "
            "cadence is its rule's.  Load the rows and ask each one."
        )

    # ``!=`` follows ``__eq__``, and a class that defines ``__eq__`` alone has no hash.
    __eq__ = _refuse
    __bool__ = _refuse
    # SQLAlchemy asks for this before anything else, so a bare ``where(Transaction.flag)``
    # is refused by name and not as "SQL expression element expected".
    __clause_element__ = _refuse

    def __getattr__(self, attr: str) -> NoReturn:
        """Refuse ``.is_()``, ``.in_()`` and every other comparator lookup.

        A dunder it lacks is an ordinary ``AttributeError``: Python's own tools ask an object
        for those, and ``pydoc`` could not describe a model whose flag refused one.
        """
        if attr.startswith("__"):
            raise AttributeError(attr)
        self._refuse()
