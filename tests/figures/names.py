"""What a figure is called and how its value is written: the form two versions are compared in."""

import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from urllib.parse import quote

#: What separates a name's parts, so no part may hold it.
_SEPARATOR = "/"
#: What separates the amounts of a figure made of several.  An amount holds no comma, so the text
#: says where one ends and the next begins.
BETWEEN = ", "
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


def family_of(name: str) -> str:
    """Return the family a figure's name begins with."""
    return name.partition(_SEPARATOR)[0]


def plan_name(key: "int | str | tuple[int | str, int | str]") -> str:
    """Return the part of a name that says which plan.

    Args:
        key: As ``transfer_legs.cell_key`` gives it: the id of a row of
            ``budget.transactions``, or a transfer's id and the account of one of its sides.
    """
    if isinstance(key, tuple):
        transfer_id, account_id = key
        return f"transfer-{transfer_id}-on-{account_id}"
    return f"row-{key}"


def owners_words(words: str) -> str:
    """Return words the owner chose, as a part of a name: the separator and ``%`` escaped.

    For what the app itself knows only by its words.  Two different texts stay different.
    """
    return quote(words, safe=" !\"#$&'()*+,-.:;<=>?@[]^_`{|}~")


def fact(value: "Decimal | str | int | date | Enum | None") -> "Decimal | str":
    """Return *value* as a figure where it may be no amount: a count, a yes or no, a day, a kind.

    An amount the app says it does not know is ``None``, so it is read as that and never left
    out.  A ``float`` is passed on, for :func:`figure_text` to refuse.
    """
    if isinstance(value, Enum):
        return value.name
    return str(value) if value is None or isinstance(value, (int, date)) else value


def fields_of(record: object, *not_figures: str) -> "Iterator[tuple[str, Decimal | str]]":
    """Yield the name and the :func:`fact` of each field of a dataclass that holds no other.

    Args:
        record: The dataclass instance.
        not_figures: The fields that are no figure of their own: what the figure is named by.
    """
    for (name,), value in facts_in(record, *not_figures):
        yield name, value


def facts_in(
    held: object, *not_figures: str,
) -> "Iterator[tuple[tuple[str, ...], Decimal | str]]":
    """Yield each :func:`fact` inside what the app answers with, by the fields that lead to it.

    Whatever the fields are, so one a later step adds is read without a change here.  A record
    inside a record is gone into, and so is a mapping by the members of an enum.  Anything else
    is one fact, with no name of its own.

    Args:
        held: The record, or a value that may be ``None`` in place of one.
        not_figures: The fields of *held* itself to leave out.
    """
    if is_dataclass(held):
        inside = {field.name: getattr(held, field.name) for field in fields(held)}
    elif isinstance(held, Mapping):
        inside = {member.name: value for member, value in held.items()}
    else:
        yield (), fact(held)
        return
    for name, value in inside.items():
        if name not in not_figures:
            for parts, figure in facts_in(value):
                yield (name, *parts), figure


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


def figures_text(amounts: "Iterable[Decimal]") -> str:
    """Return several amounts as one figure: each as :func:`figure_text` has it, in order."""
    return BETWEEN.join(figure_text(amount) for amount in amounts)


def reading_text(figures: "Mapping[str, str]") -> str:
    """Return a whole reading as the file of it holds it: one JSON object, a line a figure."""
    return json.dumps(figures, ensure_ascii=False, indent=0, sort_keys=True)
