"""What every reader does to a file before its own format begins.

The leaf the readers share (task#5050 of ``bank_import:X-hf``,
step#1242): the bytes become text, a file far beyond any real statement is
refused, and a figure becomes a cents-rounded ``Decimal`` the database can hold.
Each stood in the CSV reader while that was the only one; a second reader
spelling them again would be two rules for one money value.

What stays with a READER is what its own bank writes: which marks sit inside a
figure (:func:`money`'s *ignoring*), what a day looks like, and which way the
bank signs what is owed.

Services-boundary discipline: plain data in, plain data out; no database, no
clock, no request.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from app.utils.money import round_money

from ._errors import StatementParseError

#: The largest file an import will read, in lines.  The developer's own full
#: year-to-date checking export is 361; a decade of weekly activity is under
#: 6,000.  It exists because one import writes one row per line AND one audit
#: row per line, so an unbounded file is an unbounded write amplified twice.
#: The size in BYTES is ``MAX_CONTENT_LENGTH``'s to bound, before a reader runs.
MAX_LINES = 20_000

#: The largest figure a statement's money columns hold (``Numeric(12, 2)``).
_LARGEST_FIGURE = Decimal("9999999999.99")


def decode(payload: bytes, file_format: str) -> str:
    """Return *payload* as text, refusing what cannot be stored.

    Args:
        payload: The uploaded bytes.
        file_format: What the reader reads, as the owner would say it
            (``"CSV"``), for the sentence that tells them what to download.

    Returns:
        The decoded text, read as UTF-8 with a BOM tolerated.

    Raises:
        StatementParseError: When the bytes are not text, or carry a NUL.  A
            NUL survives ``decode`` and ``csv.reader`` intact and only fails
            deep inside the driver, at the write: psycopg2 raised a bare
            ``ValueError`` that escaped the route's ``SQLAlchemyError``
            handlers as a 500, and psycopg 3 (since plan step balance:X-dj)
            raises a ``DataError`` those handlers turn into a generic failure.
            Neither is the sentence this gives.
    """
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise StatementParseError(
            f"This file is not text the importer can read.  Export it again "
            f"as {file_format}.  Nothing was imported."
        ) from exc
    if "\x00" in text:
        raise StatementParseError(
            f"This file contains binary data where text was expected, so it "
            f"is not a {file_format} export.  Nothing was imported."
        )
    return text


def refuse_past_line_limit(line_count: int) -> None:
    """Refuse a file holding more than :data:`MAX_LINES` transactions.

    Args:
        line_count: How many the file holds, or how many a reader still
            counting has met so far.

    Raises:
        StatementParseError: When that is past the limit.
    """
    if line_count > MAX_LINES:
        raise StatementParseError(
            f"This file holds more than {MAX_LINES:,} transactions, which "
            f"is far beyond any real statement.  Nothing was imported."
        )


def money(raw: str, label: str, *, ignoring: str = "") -> Decimal:
    """Return *raw* as a cents-rounded finite Decimal, refusing anything else.

    Constructed from the string per ``docs/coding-standards.md``: money never
    passes through float, least of all at the boundary where it enters from a
    file.  Rounded through :func:`app.utils.money.round_money` rather than a
    bare ``quantize`` so a bank exporting sub-cent precision is handled by the
    app's ONE rounding rule (``ROUND_HALF_UP``) -- SECU's own OFX writes six
    decimal places (``-165.220000``), so the case is real.

    **The finiteness check is not defensive style; it closes a measured hole.**
    ``Decimal("NaN")`` does NOT raise on construction and does NOT raise in
    ``round_money``'s quantize -- it returns ``Decimal('NaN')`` -- so without
    this arm a file stating ``NaN`` for an amount is accepted, committed into a
    ``Numeric(12,2)`` column (PostgreSQL takes it), and then poisons everything
    downstream: it compares equal to nothing so no matcher can ever see it, it
    makes ``SUM()`` over the account ``NaN``, and the ``money`` display macro's
    ``value < 0`` raises ``InvalidOperation`` -- so every later render of the
    page 500s, permanently, with no in-app way to remove the row.

    **The size is refused before the rounding, against the column's own
    width.**  A larger figure either raised ``InvalidOperation`` from
    ``quantize`` (``1E+30``, found by adversarial robustness review 2026-08-22)
    or rounded and reached the database as an overflow.  Its size is taken with
    ``copy_abs``, which only drops the sign: ``abs`` is arithmetic, rounds to
    the context and so raised ``Overflow`` itself on an exponent past it
    (``1E+9999999``, task#5115), which nothing here catches.

    Args:
        raw: The text the file holds.
        label: What to call it if it will not parse.
        ignoring: The characters this source writes INSIDE a figure that are no
            part of its value, such as a dollar sign and a thousands comma.
            **Empty unless the reader says otherwise**, because a comma is not
            always one: the OFX standard lets a bank write ``12,34`` for 12.34,
            and dropping that comma would read it as 1,234.00.

    Returns:
        The value, rounded to cents.

    Raises:
        StatementParseError: When the text is not a finite number the
            statement's columns can hold.
    """
    try:
        value = Decimal(
            raw.strip().translate(str.maketrans("", "", ignoring))
        )
    except InvalidOperation as exc:
        raise StatementParseError(
            f"This file has {label} that is not an amount: {raw!r}.  Nothing "
            f"was imported."
        ) from exc
    if not value.is_finite():
        raise StatementParseError(
            f"This file has {label} that is not a real number: {raw!r}.  "
            f"Nothing was imported."
        )
    if value.copy_abs() > _LARGEST_FIGURE:
        raise StatementParseError(
            f"This file has {label} too large to record: {raw!r}.  Nothing "
            f"was imported."
        )
    return round_money(value)


def line_amount(raw: str, *, ignoring: str = "") -> Decimal:
    """Return one LINE's amount, refusing one that moves no money.

    A recorded line may not state zero
    (``ck_bank_statement_lines_amount_real_nonzero``), and this is the refusal
    that comes before the database's.

    Args:
        raw: The text the file holds.
        ignoring: As :func:`money`'s.

    Returns:
        The signed amount, in cents.

    Raises:
        StatementParseError: When it is not an amount (:func:`money`), or is
            zero to the cent.
    """
    amount = money(raw, "an amount", ignoring=ignoring)
    if amount == 0:
        raise StatementParseError(
            f"This file has a line that moves no money: its amount is "
            f"{raw!r}.  Nothing was imported."
        )
    return amount
