"""The SOURCE ADAPTER registry -- ruling **R-FP**'s seam, in one table.

*A statement importer is a SOURCE ADAPTER over one normalized line shape*, so
everything downstream of this module -- verification, identity, recording, and
in later leaves the matching and its review -- is source-independent.  Adding a
way for a statement to arrive is a parser plus one row here plus one
:class:`~app.enums.StatementSourceEnum` member; it is never a branch in the
importer.

**Two adapters, one per institution the developer banks with**: SECU's checking
CSV (:mod:`._secu_csv`) and Capital One's card OFX (:mod:`._capital_one_ofx`,
**ruling#5045**).  The two read different formats because the two banks put
different facts in them, and each module says what was measured.  The SimpleFIN
feed that was once to be the second was dropped after a trial
(**ruling#4833**).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app import ref_cache
from app.enums import StatementSourceEnum
from app.models.account import Account
from app.services.account_category import is_liability_account
from app.services.account_projection import is_revolving

from . import _capital_one_ofx, _secu_csv
from ._errors import StatementParseError
from ._line import ParsedStatement


@dataclass(frozen=True)
class SourceAdapter:
    """One source's reader, which accounts its files are for, and how to get one.

    Attributes:
        parse: Reads the file's bytes into a :class:`~._line.ParsedStatement`,
            or refuses them.
        for_a_card: ``True`` when the source exports a CREDIT CARD's
            statement, ``False`` when it exports a bank account's.  A fact
            about the SOURCE rather than about one file, so it is known before
            a byte is read, and a reader whose format can state the other kind
            refuses such a file as one it does not read.
        balance_day_is_exact: ``True`` when the day a file writes beside its
            balance is the day that balance is for, so nothing is worked out
            (:mod:`._stated_day`, **ruling#5117**).  ``False`` when it is only
            the day of the export, which the lines can be behind
            (:mod:`._anchor`).  A fact about the source, measured on its real
            files, as :attr:`for_a_card` is.
        file_types: The files the form's picker shows, as its ``accept`` list.
            A convenience for the owner: the reader decides what the bytes are.
        download_note: What to ask the bank for, in words for the owner: which
            format, and what it holds that its other formats do not.
    """

    parse: "Callable[[bytes], ParsedStatement]"
    for_a_card: bool
    balance_day_is_exact: bool
    file_types: str
    download_note: str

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
        parse=_secu_csv.parse,
        for_a_card=False,
        # The 2026-08-21 export is headed 08-21 and states 08-18's closing.
        balance_day_is_exact=False,
        file_types=".csv,text/csv",
        # **It offers the running-balance column rather than requiring it.**
        # The note once read "with the running-balance column included", which
        # sent the owner hunting an export option their bank had stopped
        # producing, to satisfy a rule the importer does not enforce.  It says
        # what the column BUYS and lets them decide.
        download_note=(
            "Export your transactions as CSV. If your bank offers a "
            "running-balance column, include it: it is what lets the import "
            "check the file against itself, so a missing line is caught. "
            "Without it the import still works, and that check is simply not "
            "available."
        ),
    ),
    StatementSourceEnum.CAPITAL_ONE_CARD_OFX: SourceAdapter(
        parse=_capital_one_ofx.parse,
        for_a_card=True,
        # ``DTASOF`` is the moment of the download in all three real files.
        balance_day_is_exact=True,
        file_types=".ofx",
        download_note=(
            "Download your card's transactions from Capital One as OFX, not "
            "CSV. The OFX file says what you owe and which days it covers, "
            "and the import records both; the CSV says neither."
        ),
    ),
}


def supported_sources() -> "list[StatementSourceEnum]":
    """Return the sources an import can actually be performed from.

    What the upload may submit; the form offers the ones that fit its account
    (:func:`~._reads.available_sources`).  Derived from :data:`_ADAPTERS` rather
    than listed a second time, so a source whose ref row exists but whose parser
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


def exact_balance_day_source_ids() -> "frozenset[int]":
    """Return the sources whose files state the day their balance is for.

    :attr:`SourceAdapter.balance_day_is_exact` for a reader holding stored
    imports, which name their source by its ``ref.statement_sources`` id.

    Returns:
        Those sources' ids.
    """
    return frozenset(
        ref_cache.statement_source_id(member)
        for member, adapter in _ADAPTERS.items()
        if adapter.balance_day_is_exact
    )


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
