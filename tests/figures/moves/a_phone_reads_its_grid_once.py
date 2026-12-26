"""step#4866: after a change a phone draws its grid's figures again from one read.

By the step's Decision of 2026-12-26 on this check: the read that drew a paycheck's totals again,
``/grid/this-period-summary``, is gone, and the one in its place, ``/grid/phone``, is left out by
name (:mod:`tests.figures.addresses`), since it draws what ``/grid`` draws by the same function.
So the names of the page that went are gone, and no figure of any other moves.
"""

_GONE = "page/grid/this-period-summary"


def expected(figures, _records):
    """Return *figures* without the page that went, as it opened and in each of its windows."""
    return {
        name: value for name, value in figures.items()
        if name != _GONE and not name.startswith(f"{_GONE}/")
    }
