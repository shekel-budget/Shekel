"""step#7148: after a change the grid's table draws its totals and balances again from one read.

By the step's Decision of 2026-12-26 (comment 5919): the two reads that drew them,
``/grid/balance-row`` and ``/grid/subtotal-rows``, are gone, and the one in their place,
``/grid/table``, is left out by name (:mod:`tests.figures.addresses`), since it draws what
``/grid`` draws by the same function.  So the names of the two pages that went are gone, and no
figure of any other moves.
"""

_GONE = ("page/grid/balance-row", "page/grid/subtotal-rows")


def expected(figures, _records):
    """Return *figures* without the pages that went, as each opened and in each of its windows."""
    return {
        name: value for name, value in figures.items()
        if name not in _GONE and not name.startswith(tuple(f"{page}/" for page in _GONE))
    }
