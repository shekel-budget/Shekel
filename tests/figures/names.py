"""What a figure is called and how its value is written: the form two versions are compared in."""

from datetime import date
from decimal import Decimal

#: What separates a name's parts, so no part may hold it.
_SEPARATOR = "/"
#: The fewest digits an amount is written with after its point.
_CENT_DIGITS = 2


class NothingMeasured(RuntimeError):
    """The database, or a page, is not what a figure can be read from, so the run ends."""


def figure_name(family: str, *parts: "int | str | date") -> str:
    """Return the name of one figure: its family, then *parts*, in order.

    Args:
        family: The family's word in :data:`tests.figures.families.FAMILIES`.
        parts: What tells the figure from the family's others: an id, a civil day (written
            as its ISO date) or a fixed word.

    Raises:
        ValueError: A part is empty or holds the separator, so two different figures could
            take one name.
    """
    texts = [family, *(
        part.isoformat() if isinstance(part, date) else str(part) for part in parts
    )]
    if any(not text or _SEPARATOR in text for text in texts):
        raise ValueError(f"no figure can be named by {texts}")
    return _SEPARATOR.join(texts)


def figure_text(value: "Decimal | str") -> str:
    """Return *value* as the reading writes it.

    An amount keeps every digit it has, is padded to the cent and has no other trailing zero,
    and zero has no sign, so ``5.1`` and ``5.10`` are one text and ``5.101`` is another.  It is
    never rounded: a fraction of a cent is a difference this has to show.  Words are written
    as they are.

    Raises:
        TypeError: The value is neither, a ``float`` above all, whose digits are not the
            amount's.
        ValueError: The amount is not a number.
    """
    if isinstance(value, str):
        return value
    if not isinstance(value, Decimal):
        raise TypeError(f"a figure is a Decimal or text, not {value!r}")
    if not value.is_finite():
        raise ValueError(f"a figure is a number, not {value}")
    # ``copy_abs``, not ``abs``, which rounds to the arithmetic's 28 digits.
    whole, _, fraction = f"{value.copy_abs():f}".partition(".")
    sign = "-" if value < 0 else ""
    return f"{sign}{whole}.{fraction.rstrip('0').ljust(_CENT_DIGITS, '0')}"
