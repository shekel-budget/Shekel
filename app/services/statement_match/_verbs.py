"""The four things a bank line can be, and why the app refuses two of them for some lines.

Ruling **bank_import:R-HP**: every bank line ends with exactly one of MATCH, ADD, TRANSFER or
SKIP.  Which of them a line may take is asked where the page offers it
(:func:`~._choices.choices_for`), and each door refuses the rest whatever the page offered.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values, no Flask import, no
query.
"""

from __future__ import annotations

import enum


class Verb(enum.Enum):
    """What one bank line ends up being, as a form names it.

    Four, and they are exhaustive over what a bank can send: it is a row the books already
    hold, it is spending or income they did not have, it is money moved between the owner's
    own accounts, or it is deliberately explained by nothing.
    """

    MATCH = "match"
    ADD = "add"
    TRANSFER = "transfer"
    SKIP = "skip"


#: What the TRANSFER door refuses a line the card's statement calls cash back with (task#6256).
#: It is money the card company gave, or took back, so it came from no account of the owner's: a
#: transfer of a $25.00 one took $25.00 out of Checking that never left it, and left the $25.00
#: in the card's cash back.
TRANSFER_SHUT_CASH_BACK = (
    "This card's statement calls this line cash back.  It is money the card "
    "company gave you or took back, so it did not move between your accounts."
)

#: What the SKIP door refuses a line whose merchant a source files as paying an account the
#: owner holds with (ruling **bank_import:R-JI**): the books hold that money as a transfer, so
#: it is not explained by nothing.
SKIP_SHUT_PAYS_AN_ACCOUNT = (
    "Your bank files that line as a payment to another account you hold, so "
    "it is not explained by nothing -- the money moved between two of your "
    "own accounts.  Match it to its transfer, or press Transfer to make one."
)
