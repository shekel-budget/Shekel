"""The SOURCE ADAPTER registry -- ruling **R-FP**'s seam, in one table.

*A statement importer is a SOURCE ADAPTER over one normalized line shape*, so
everything downstream of this module -- verification, identity, recording, and
in later leaves the matching and its review -- is source-independent.  Adding a
way for a statement to arrive is a parser plus one row here plus one
:class:`~app.enums.StatementSourceEnum` member; it is never a branch in the
importer.

**One adapter today, and that is a scope decision rather than an oversight.**
SECU's checking CSV is the only format the developer's own accounts need for
this leaf: the Capital One card export has no Shekel account to be imported
into until the credit-card arc creates one (card plan#1242), and the SimpleFIN
feed that was to be the second was dropped after a trial (ruling **plan#4833**).
What this module buys with one entry is that the second one costs nothing
structural -- which is the whole of R-FP.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.enums import StatementSourceEnum
from app.models.account import Account
from app.services.account_category import is_liability_account
from app.services.account_projection import is_revolving

from . import _secu_csv
from ._errors import StatementParseError
from ._line import ParsedStatement


@dataclass(frozen=True)
class SourceAdapter:
    """One source's reader, and which kind of account its files are for.

    Attributes:
        parse: Reads the file's bytes into a :class:`~._line.ParsedStatement`,
            or refuses them.
        for_a_card: ``True`` when the source exports a CREDIT CARD's
            statement, ``False`` when it exports a bank account's.  A fact
            about the SOURCE rather than about one file, so it is known before
            a byte is read, and a reader whose format can state the other kind
            refuses such a file as one it does not read.
    """

    parse: "Callable[[bytes], ParsedStatement]"
    for_a_card: bool

    def fits(self, account: Account) -> bool:
        """Return whether *account* is the kind this source's files are for.

        A card's file fits a card (:func:`~app.services.account_projection
        .is_revolving`).  A bank account's file fits any account that is not a
        DEBT, which is wider than "not a card" on purpose: a debt's stated
        balance has to arrive in the held sign
        (:attr:`~._line.ParsedStatement.stated_balance`), and a reader built
        for money ON DEPOSIT has never been shown how its bank signs money
        owed, so a custom debt account is refused with the card.

        Args:
            account: The account the file would be recorded on.

        Returns:
            ``True`` when this source's files may be recorded on it.
        """
        if self.for_a_card:
            return is_revolving(account)
        return not is_liability_account(account)


#: Which adapter reads which source.  A ``dict`` keyed by the ENUM MEMBER rather
#: than by the ref-table id, because this mapping is about code and a ref id is
#: a database fact -- and because a member that gains no entry here fails at the
#: lookup below with a message naming it, rather than resolving to some
#: default parser that would read the wrong file happily.
_ADAPTERS = {
    StatementSourceEnum.SECU_CHECKING_CSV: SourceAdapter(
        parse=_secu_csv.parse, for_a_card=False,
    ),
}


def supported_sources() -> "list[StatementSourceEnum]":
    """Return the sources an import can actually be performed from.

    What the upload form offers.  Derived from :data:`_ADAPTERS` rather than
    listed a second time, so a source whose ref row exists but whose parser
    does not cannot be offered -- the form and the importer answer "which
    sources work" from one place.

    Returns:
        The supported members, in enum declaration order.
    """
    return [member for member in StatementSourceEnum if member in _ADAPTERS]


def adapter_for(source: StatementSourceEnum) -> SourceAdapter:
    """Return the adapter that reads *source*, refusing a source with none.

    The ONE lookup, read by :func:`parse_statement` and by the check that the
    account is the kind the source is for
    (:func:`~._identity.verify_account_kind`), so an unwritten source is
    refused in one sentence whichever asks first.

    Args:
        source: The source the USER stated on the upload form.

    Returns:
        Its :class:`SourceAdapter`.

    Raises:
        StatementParseError: When *source* has no adapter.
    """
    adapter = _ADAPTERS.get(source)
    if adapter is None:
        raise StatementParseError(
            f"There is no importer for {source.value!r} yet.  Nothing was "
            f"imported."
        )
    return adapter


def parse_statement(
    source: StatementSourceEnum, payload: bytes,
) -> ParsedStatement:
    """Return what *payload* says, read by *source*'s adapter.

    Args:
        source: Which adapter to read the bytes with.  The USER states this on
            the upload form; it is not sniffed from the content.  Guessing the
            format would mean guessing which account a file is for whenever two
            institutions' exports look alike, and ruling R-FP makes that
            mapping a fact rather than a guess.
        payload: The uploaded file's raw bytes.

    Returns:
        The :class:`~._line.ParsedStatement` -- what the file calls its own
        account, its lines in CHRONOLOGICAL order, and the per-FILE facts it
        states about itself.  **One value rather than a widening tuple**: a
        source states more than two things (SECU opens with a ``Balance as of``
        header), and every reader was positional at the moment that stopped
        being obvious.

    Raises:
        StatementParseError: When *source* has no adapter, or when its parser
            refuses the payload.
    """
    return adapter_for(source).parse(payload)
