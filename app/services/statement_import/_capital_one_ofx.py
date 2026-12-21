"""The Capital One card OFX adapter -- one source, read into the shared shape.

Ruling **R-FP**'s seam, second entry (task#5050 of
``bank_import:X-hf``, step#1242).  It turns the credit card's own OFX download
into :class:`~._line.StatementLine` values and does nothing else: no database,
no clock, no request, no matching.

**Why this format and not the CSV** (**ruling#5045**), which is the
opposite of :mod:`._secu_csv`'s answer because the bank is different.  Measured
2026-12-20 on two pairs downloaded together: the two formats hold the same lines
(161 of 161, and 112 of 112), equal on both days, name and amount.  The OFX
also states the ACCOUNT, the DAYS the file covers, an ID for each line and what
is OWED; Capital One's CSV states none of the four.  The one thing only the CSV
holds is Capital One's category, which files a payment and cash back alike.

**What each fact in the file is, measured over the three real files (378
lines, 2026-08-04 to 2026-12-20):**

* A day is midnight with no zone (``20260309000000.000``), and it is a CIVIL
  day.  Reading it as the UTC instant the OFX standard would make of it puts
  every line one day early in New York; the CSV of the same download states the
  day itself, and the two agree.
* ``DTASOF``, the day of the balance, is a real instant in UTC with no zone
  stated.  A file saved at 9:30 PM on March 31 in New York reads 01:30 on
  April 1, so its day is the New York day of that instant.
* ``LEDGERBAL`` is negative when money is owed, and a charge is negative, so
  both are already in the held sign
  (:attr:`~._line.ParsedStatement.stated_balance`) and nothing here flips one.
  ``AVAILBAL`` beside it is the credit left to spend, not a balance.
* ``FITID`` names one line for good: every line two of the files share carries
  the same id, days, name and amount in both.
* ``MEMO`` repeats ``NAME`` on every line, and ``CCACCTTO`` says which plastic
  card was used.  Neither is read.

**It refuses rather than guesses**, because a file this reader has not been
shown could mean something else by the same words: another bank may sign what is
owed the other way.  So the file must say it is Capital One's, hold ONE card's
statement, and state each field exactly once in the shape above.

**The file is parsed with the standard library, and a DOCTYPE is refused before
it is.**  Every entity a file could define for itself is declared inside one, so
without it there is nothing to expand; Capital One writes none.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from operator import attrgetter
from xml.etree import ElementTree

from app.utils.dates import to_display_date

from ._errors import StatementParseError
from ._line import ParsedStatement, StatementLine
from ._payload import decode, line_amount, money, refuse_past_line_limit

#: What Capital One calls itself in its own files (``SIGNONMSGSRSV1``'s ``ORG``).
_CAPITAL_ONE = "C1"

#: The one currency the app holds money in.
_DOLLARS = "USD"

#: The one shape this file writes a moment in, and its ``strptime`` spelling.
#: The digits are counted BEFORE the parse, because ``strptime`` reads a short
#: stamp as something else: ``2026011000000.000``, a digit missing, parses as
#: January 1.  The century is held so that no crafted day lands where the day
#: before it does not exist.
_MOMENT = re.compile(r"(?:19|20)[0-9]{12}\.[0-9]{3}")
_MOMENT_FORMAT = "%Y%m%d%H%M%S.%f"

#: The longest text this reader stores from one field, which is the narrowest
#: column it fills (``budget.line_source_ids.external_id``).  The longest in the
#: real files is 23, and the OFX standard ends a ``NAME`` at 32.
_LONGEST_TEXT = 64

#: The last four digits of a card number, whatever stands before them.
_LAST_FOUR = re.compile(r"[0-9]{4}\Z")

#: What Capital One adds to a store's name that is not its name
#: (**ruling#5046**: order codes, store numbers and phone numbers).  Four shapes,
#: in the order written below (every example is made up):
#:
#: * An ORDER CODE is one run of capitals and digits against the star, with a
#:   digit in it: ``Bookshop.com*4X7K20Q19``.  What follows a star is otherwise a
#:   name and is kept: ``PUB*PAPERBACKS`` holds no digit, and
#:   ``SQ *CORNER CAFE`` stands off its star, the way card processors write the
#:   shop they collect for.
#: * A MARKED store number, wherever it stands: ``LUMBER BARN #0042*``
#:   and ``ROAD STOP #0042 OUTSIDE``.
#: * A bare number at the END, which is a store number (``GROCER 1234``), a
#:   phone number (``GROCER.COM 8005550100``) or a year
#:   (``Grocer+ Member 2026``); ``T-`` before one is how Target writes its own.
#: * A phone number at the end, written with dashes.
#:
#: Each asks for something BEFORE it, so a name can lose its additions and never
#: all of itself: a station called ``76`` stays ``76``.  Each takes every space it
#: stands off by, or one store would have a name with a space after it and a name
#: without.
_NOT_THE_NAME = re.compile(
    r"(?<=\S)\*[A-Z0-9]*[0-9][A-Z0-9]*\Z"
    r"|\s+\#[0-9]+\*?(?=\s|\Z)"
    r"|\s+(?:T-)?[0-9]+\Z"
    r"|\s+[0-9]{3}-[0-9]{3}-[0-9]{4}\Z"
)

#: The last words of every refusal here: a file is not the owner's to repair.
_NOT_IMPORTED = (
    "Nothing was imported.  Download the card's transactions from Capital One "
    "again, as OFX."
)


def _only(parent: ElementTree.Element, tag: str) -> ElementTree.Element:
    """Return *parent*'s one *tag* element, refusing none and refusing two.

    Args:
        parent: The element that should hold it.
        tag: Its OFX name.

    Returns:
        The element.

    Raises:
        StatementParseError: When it is missing or repeated.  Taking the first
            of two would be a guess about which one the bank meant.
    """
    found = parent.findall(tag)
    if len(found) != 1:
        raise StatementParseError(
            f"This file states {tag} {len(found)} times inside {parent.tag}, "
            f"where a Capital One card's file states it once.  "
            f"{_NOT_IMPORTED}"
        )
    return found[0]


def _text(parent: ElementTree.Element, tag: str) -> str:
    """Return the text of *parent*'s one *tag*, refusing a blank or a huge one.

    Args:
        parent: The element that should hold it.
        tag: Its OFX name.

    Returns:
        The text, trimmed.

    Raises:
        StatementParseError: When it is missing, repeated, blank or longer than
            :data:`_LONGEST_TEXT`.
    """
    text = (_only(parent, tag).text or "").strip()
    if not text:
        raise StatementParseError(
            f"This file leaves {tag} blank inside {parent.tag}.  "
            f"{_NOT_IMPORTED}"
        )
    if len(text) > _LONGEST_TEXT:
        raise StatementParseError(
            f"This file's {tag} is {len(text)} characters long, and the "
            f"longest that can be recorded is {_LONGEST_TEXT}: "
            f"'{text[:_LONGEST_TEXT]}...'.  {_NOT_IMPORTED}"
        )
    return text


def _moment(parent: ElementTree.Element, tag: str) -> datetime:
    """Return the moment *parent*'s one *tag* states, as the file wrote it.

    Args:
        parent: The element that should hold it.
        tag: Its OFX name.

    Returns:
        The naive moment.  Whether it is a civil day or a UTC instant is the
        caller's to know, because the file marks neither.

    Raises:
        StatementParseError: When it is not a real moment in the one shape
            Capital One writes.
    """
    raw = _text(parent, tag)
    try:
        if _MOMENT.fullmatch(raw):
            return datetime.strptime(raw, _MOMENT_FORMAT)
    except ValueError:
        # Fourteen digits that are no date, such as a thirteenth month.  It is
        # refused below in the same words as a stamp of another shape.
        pass
    raise StatementParseError(
        f"This file states {tag} as '{raw}', which is not a date the way "
        f"Capital One writes one.  {_NOT_IMPORTED}"
    )


def _day(parent: ElementTree.Element, tag: str) -> date:
    """Return the civil day *parent*'s one *tag* states.

    Args:
        parent: The element that should hold it.
        tag: Its OFX name.

    Returns:
        The day, read as written and never converted (module docstring).

    Raises:
        StatementParseError: When it is not a day, or carries a time.  A time
            would make it an instant whose zone the file does not state, and
            the day it falls on would then be a guess.
    """
    stated = _moment(parent, tag)
    if stated.time() != time.min:
        raise StatementParseError(
            f"This file states {tag} with a time of day, "
            f"{stated:%Y-%m-%d %H:%M:%S}, where Capital One states a day "
            f"alone.  {_NOT_IMPORTED}"
        )
    return stated.date()


def _merchant_name(name: str) -> str:
    """Return the store's name without the codes Capital One adds to it.

    The name is what a standing rule is stated against, so ``Amazon.com`` has
    to be one name however many orders it holds.  The line itself keeps the
    full wording (:attr:`~._line.StatementLine.description`).

    **Taken until none is left**, because dropping one can leave another at the
    end: ``GROCER 1234 #0042`` ends in a marked number, and only without it does
    ``1234`` stand last.  One pass gave that store two names (task#5115).

    Args:
        name: The line's ``NAME``, as the file states it.

    Returns:
        The name, never blank (:data:`_NOT_THE_NAME`).
    """
    while (shorter := _NOT_THE_NAME.sub("", name)) != name:
        name = shorter
    return name


def _line(transaction: ElementTree.Element) -> StatementLine:
    """Return one ``STMTTRN`` as the normalized line it states.

    Args:
        transaction: The element.

    Returns:
        The :class:`~._line.StatementLine`.  It names no category and no running
        balance, because the file states neither.

    Raises:
        StatementParseError: When a field is missing, repeated or unreadable.
    """
    name = _text(transaction, "NAME")
    return StatementLine(
        posted_on=_day(transaction, "DTPOSTED"),
        transaction_on=_day(transaction, "DTUSER"),
        amount=line_amount(_text(transaction, "TRNAMT")),
        description=name,
        merchant=_merchant_name(name),
        external_id=_text(transaction, "FITID"),
    )


def _account_identity(statement: ElementTree.Element) -> str:
    """Return what this file calls its account: the card's last four digits.

    Four digits are all Capital One writes, and all this keeps if it ever
    writes more: a full card number is not the app's to hold.

    Args:
        statement: The file's one ``CCSTMTRS``.

    Returns:
        ``"Capital One card ending <four digits>"``.

    Raises:
        StatementParseError: When the account does not end in four digits.
    """
    stated = _text(_only(statement, "CCACCTFROM"), "ACCTID")
    found = _LAST_FOUR.search(stated)
    if found is None:
        raise StatementParseError(
            f"This file names its account '{stated}', which does not end in "
            f"a card's last four digits.  {_NOT_IMPORTED}"
        )
    return f"Capital One card ending {found.group()}"


def _card_statement(text: str) -> ElementTree.Element:
    """Return the one card statement *text* holds, refusing any other file.

    Args:
        text: The decoded file.

    Returns:
        Its ``CCSTMTRS`` element.

    Raises:
        StatementParseError: When the text is not XML, defines a document type,
            is not Capital One's, holds a bank account's statement, holds no
            card's statement or several, or is not in dollars.
    """
    if "<!DOCTYPE" in text:
        raise StatementParseError(
            f"This file defines a document type (DOCTYPE), which Capital One's "
            f"files never do, so it was not read.  {_NOT_IMPORTED}"
        )
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise StatementParseError(
            f"This file could not be read as OFX ({exc}).  {_NOT_IMPORTED}"
        ) from exc
    bank = root.findtext("SIGNONMSGSRSV1/SONRS/FI/ORG", default="").strip()
    if bank != _CAPITAL_ONE:
        raise StatementParseError(
            f"This file does not say it is Capital One's: where Capital One "
            f"writes '{_CAPITAL_ONE}' it holds '{bank[:_LONGEST_TEXT]}'.  "
            f"{_NOT_IMPORTED}"
        )
    if root.find(".//STMTRS") is not None:
        raise StatementParseError(
            f"This file holds a bank account's statement, and this kind of "
            f"import reads a credit card's.  {_NOT_IMPORTED}"
        )
    statements = root.findall("CREDITCARDMSGSRSV1/CCSTMTTRNRS/CCSTMTRS")
    if len(statements) != 1:
        raise StatementParseError(
            f"This file holds {len(statements)} card statements, and an import "
            f"records one card at a time.  {_NOT_IMPORTED}"
        )
    currency = _text(statements[0], "CURDEF")
    if currency != _DOLLARS:
        raise StatementParseError(
            f"This file's amounts are in {currency}, and this app holds money "
            f"in {_DOLLARS} only.  {_NOT_IMPORTED}"
        )
    return statements[0]


def parse(payload: bytes) -> ParsedStatement:
    """Return everything this file states: its card, its days, lines and balance.

    Args:
        payload: The uploaded file's raw bytes.

    Returns:
        The :class:`~._line.ParsedStatement`.  Its lines are in CHRONOLOGICAL
        order, oldest first: the file lists them newest first, so they are
        turned round, and then sorted by day so that the order is true of any
        file rather than assumed of this one.  **A file with no line in it is
        read, not refused**: it still states the days it covers and what is owed
        (rulings **R-BAL71**, **R-BAL74**).

    Raises:
        StatementParseError: When the file is not one Capital One card's OFX, or
            any field read from it is missing, repeated or malformed.
    """
    statement = _card_statement(decode(payload, "OFX"))
    listing = _only(statement, "BANKTRANLIST")
    transactions = listing.findall("STMTTRN")
    refuse_past_line_limit(len(transactions))
    owed = _only(statement, "LEDGERBAL")
    return ParsedStatement(
        external_account_id=_account_identity(statement),
        lines=sorted(
            (_line(transaction) for transaction in reversed(transactions)),
            key=attrgetter("posted_on"),
        ),
        declared_start=_day(listing, "DTSTART"),
        declared_end=_day(listing, "DTEND"),
        stated_balance=money(
            _text(owed, "BALAMT"), "the balance the file states",
        ),
        stated_balance_on=to_display_date(
            _moment(owed, "DTASOF").replace(tzinfo=timezone.utc)
        ),
    )
