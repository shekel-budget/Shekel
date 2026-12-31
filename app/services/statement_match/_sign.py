"""Which way a bank's money moved, and how a figure says so.

One convention for this whole package: an amount is POSITIVE where money came INTO the account.
:func:`is_inflow` is the one place that is asked, and :func:`bank_figure` the one place a page or
a sentence writes it down.

A leaf, so every module can reach it: what a submission says of an item that changed is written
below everything that knows about rules.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain data out, no Flask
import, no query.
"""

from decimal import Decimal

from app.utils.money import money_text


def is_inflow(amount: Decimal) -> bool:
    """Return whether *amount* is money ARRIVING.

    ``bank_statement_lines.amount`` and :attr:`~._offers.BankLine.amount` are both signed
    positive INTO the account.  Six readers once spelled the comparison themselves, which is six
    places to write it backwards, and what it decides is which way real money moved.

    **Every line goes one way or the other, and the schema is why**:
    ``ck_bank_statement_lines_amount_real_nonzero`` declares ``amount <> 0``, so
    ``not is_inflow(amount)`` is *money leaving* and every caller takes two arms, not three.  The
    constraint is graded by ``test_statement_import_schema.TestALineMustMoveMoney``.

    Args:
        amount: The line's own figure, exact, on the bank's convention.

    Returns:
        Whether the bank moved money INTO the account on this line.
    """
    return amount > 0


def bank_figure(amount: Decimal) -> str:
    """Return a bank line's amount as the page writes it.

    Most lines are money leaving, so that is the plain figure and money arriving is the one
    marked, by its plus sign.

    Args:
        amount: The line's amount, signed as the bank signs it.

    Returns:
        ``$4.05`` for money leaving, ``+$50.00`` for money arriving.
    """
    sign = "+" if is_inflow(amount) else ""
    return f"{sign}{money_text(abs(amount))}"
