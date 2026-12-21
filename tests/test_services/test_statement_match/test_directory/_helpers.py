"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_match/test_directory.py``, moved verbatim by
``tools/split``.
"""

from app.services.statement_match import DirectoryAsk, merchant_directory


#: What SECU files a card payment under, which ruling **R-GJ** reads.
_CARD_PAYMENT = "Financial Services/Credit Card Payment"


def _no_categories() -> "dict[int, str]":
    """Return the category names a case with no new-envelope answer needs.

    Stated as a helper rather than inlined so a case that DOES need one reads
    as the exception it is: only the NEW ENVELOPE arm names a category, and
    every other answer is total without one.
    """
    return {}


def _directory(seed_user, asked=None, categories=None, account=None):
    """Return the directory for the seeded account.

    Args:
        seed_user: The seeded user bundle.
        asked: What to ask for, or ``None`` for the whole account.
        categories: The owner's active category names by id, or ``None``.
        account: The account, or ``None`` for the seeded checking one.

    Returns:
        The :class:`~app.services.statement_match._directory.MerchantDirectory`.
    """
    return merchant_directory(
        seed_user["user"].id,
        (account or seed_user["account"]).id,
        _no_categories() if categories is None else categories,
        DirectoryAsk() if asked is None else asked,
    )


def _named(directory) -> "list[str]":
    """Return the merchants the directory DREW, in the order it drew them."""
    return [entry.summary.merchant for entry in directory.entries]


def _says(directory, merchant: str) -> str:
    """Return what the directory says about *merchant*.

    Args:
        directory: The rendered directory.
        merchant: The merchant's name.

    Returns:
        Its phrase.

    Raises:
        AssertionError: When the directory drew no row for it -- an absence a
            ``next(..., None)`` would report as a phrase comparison failing.
    """
    for entry in directory.entries:
        if entry.summary.merchant == merchant:
            return entry.says
    raise AssertionError(
        f"the directory drew no row for {merchant}: {_named(directory)}"
    )
