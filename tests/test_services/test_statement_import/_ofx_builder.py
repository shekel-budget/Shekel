"""Build Capital One-shaped card OFX payloads for the importer's tests.

**The SHAPE is the developer's real download and every VALUE is made up**, since
this repository is public: the XML prolog and the OFX processing instruction,
the sign-on block naming ``C1``, one element a line, the newest transaction
first, each closing tag running into the next opening one, a ``MEMO`` repeating
the ``NAME``, a ``CCACCTTO`` naming the plastic card used, and the two balances
one after the other.

**The builder writes a RIGHT file**, and a case that needs a wrong one says which
text to change (``build(...).replace(...)``), so a refusal is always about the
one thing its case broke.
"""

from __future__ import annotations

from datetime import date

#: The card's last four digits, as the file states its account.
LAST_FOUR = "0000"

#: What the adapter returns as "what this file calls its account".
ACCOUNT_IDENTITY = "Capital One card ending 0000"

_TRANSACTION = """<STMTTRN>
   <TRNTYPE>{kind}</TRNTYPE>
   <DTPOSTED>{posted:%Y%m%d}000000.000</DTPOSTED>
   <DTUSER>{made:%Y%m%d}000000.000</DTUSER>
   <TRNAMT>{amount}</TRNAMT>
   <FITID>{line_id}</FITID>
   <NAME>{name}</NAME>
   <CCACCTTO>
      <ACCTID>9999</ACCTID>
   </CCACCTTO>
   <MEMO>{name}</MEMO>
</STMTTRN>"""

_FILE = """<?xml version="1.0" encoding="utf-8" ?>
<?OFX OFXHEADER="200" VERSION="202" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>
<OFX>
<SIGNONMSGSRSV1>
<SONRS>
<STATUS>
<CODE>0</CODE>
<SEVERITY>INFO</SEVERITY>
</STATUS>
<DTSERVER>{as_of}</DTSERVER>
<LANGUAGE>ENG</LANGUAGE>
<FI>
<ORG>C1</ORG>
<FID>1001</FID>
</FI>
</SONRS>
</SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1>
<CCSTMTTRNRS>
<TRNUID>0</TRNUID>
<CCSTMTRS>
<CURDEF>USD</CURDEF>
<CCACCTFROM>
<ACCTID>{account}</ACCTID>
</CCACCTFROM>
<BANKTRANLIST>
<DTSTART>{start:%Y%m%d}000000.000</DTSTART>
<DTEND>{end:%Y%m%d}000000.000</DTEND>
{transactions}</BANKTRANLIST>
<LEDGERBAL>
<BALAMT>{balance}</BALAMT>
<DTASOF>{as_of}</DTASOF>
</LEDGERBAL>
<AVAILBAL>
<BALAMT>5000.00</BALAMT>
<DTASOF>{as_of}</DTASOF>
</AVAILBAL>
</CCSTMTRS>
</CCSTMTTRNRS>
</CREDITCARDMSGSRSV1>
</OFX>
"""


def line(posted, amount, name, *, made=None, line_id=None):
    """Return one ``STMTTRN``, as the file writes it.

    Args:
        posted: The ``date`` the line posted.
        amount: The signed amount as TEXT: a charge is negative.
        name: What the bank calls it.
        made: The day the purchase was made; *posted* when not given.
        line_id: The bank's id for the line; built from the other facts when
            not given, so two different lines never share one by accident.

    Returns:
        The element's text.
    """
    return _TRANSACTION.format(
        kind="DEBIT" if amount.startswith("-") else "CREDIT",
        posted=posted, made=made or posted, amount=amount, name=name,
        line_id=line_id or f"{posted:%Y%m%d}{abs(hash_of(name, amount)):07d}",
    )


def hash_of(name, amount):
    """Return a small number that is the same for the same words on every run.

    ``hash()`` is salted per process, so an id built from it would differ
    between two workers reading one fixture.
    """
    return sum(
        position * ord(letter)
        for position, letter in enumerate(f"{name}{amount}", start=1)
    )


def build(
    lines, *, start=date(2026, 3, 1), end=date(2026, 3, 31), balance="-100.00",
    as_of="20260401013000.250", account=LAST_FOUR,
):
    """Return a whole file over *lines*.

    Args:
        lines: The :func:`line` texts, NEWEST FIRST as the bank lists them.
        start: The first day the file says it covers.
        end: The last.
        balance: What the card holds, negative when owed.
        as_of: The balance's own moment, in UTC.  The default is 9:30 PM on
            2026-03-31 in New York, which is already April in UTC.
        account: What the file calls its account.

    Returns:
        The file's bytes.
    """
    return _FILE.format(
        transactions="".join(lines), start=start, end=end, balance=balance,
        as_of=as_of, account=account,
    ).encode("utf-8")
