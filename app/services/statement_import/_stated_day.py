"""A balance whose file says which day it is for: placed there, and kept there.

**This serves a source that states its balance's own day**
(:attr:`~._adapters.SourceAdapter.balance_day_is_exact`), which is Capital One's
card OFX.  ``DTSTART`` and ``DTEND`` are the days its lines cover, and ``DTASOF``
the moment its balance was taken: in all three real files the moment of the
download, the same as ``DTSERVER`` and as when the file was saved.  A source
whose header names only the day of the export has the day worked out from its
lines instead (:mod:`._anchor`).

**Such a balance is placed on its stated day when the file covers that day, and
nowhere otherwise** (**ruling#5117**, Josh 2026-12-21).  Nothing already recorded
is asked, so the order the files come in changes nothing, and neither does a span
nobody imported.  Until then the day was worked out as SECU's is, which

* put a balance dated after the file's last day on that last day, so a January
  file downloaded in March placed March's balance on January 31; and
* turned a right file away because an earlier file was a cent out.

**Whether it disagrees is read off the record once it is in**
(:func:`disagreement_on_record`).  Both balances stay, as two statements that
agree confirm each other (:mod:`app.services.bank_record`) and one that agrees with nothing
shows as off by its difference on the books-vs-bank page.  And nothing withdraws
one afterwards: it was worked out from no line, so no line recorded or deleted
since can undercut it (:func:`~._placements.placements_of`).

Services-boundary discipline: no Flask import, no clock read and no query.
"""

from __future__ import annotations

from app.services.bank_record import (
    BankAnchor,
    BankRecord,
    Checkpoint,
    RecordedRun,
    walk_rank,
)

from ._anchor import DayFinding, Disagreement, ImportedBalance, dated_outside
from ._line import ParsedStatement


def place_on_stated_day(parsed: ParsedStatement) -> "ImportedBalance | None":
    """Return *parsed*'s balance on the day it states, or on none.

    Args:
        parsed: The file, from a source that states its balance's own day.

    Returns:
        The :class:`~._anchor.ImportedBalance`: placed when its day is one the
        file covers or the day before its first, which is the balance its first
        line moved (:func:`~._anchor.dated_outside`).  ``None`` when the file
        states no balance.
    """
    if parsed.stated_balance is None or parsed.stated_balance_on is None:
        return None
    outside = dated_outside(
        (parsed.declared_start, parsed.declared_end), parsed.stated_balance_on,
        day_is_exact=True,
    )
    return ImportedBalance(
        stated=parsed.stated_balance,
        stated_on=parsed.stated_balance_on,
        effective_on=parsed.stated_balance_on if outside is None else None,
        finding=DayFinding.STATED if outside is None else outside,
    )


def _balances_in(run: RecordedRun) -> "dict[int, Checkpoint]":
    """Return every balance *run* holds, by its import, the anchor among them.

    Args:
        run: A recorded run.

    Returns:
        ``{import_id: Checkpoint}``.  The anchor is one the walk reads back
        exactly, because it starts there.  Empty for a run that has none.
    """
    if run.anchor is None:
        return {}
    anchor = Checkpoint(
        day=run.anchor.day, observed=run.anchor.balance,
        walked=run.anchor.balance, evidence=run.anchor.evidence,
        file_name=run.anchor.file_name, import_id=run.anchor.import_id,
    )
    return {point.import_id: point for point in (anchor, *run.checkpoints)}


def disagreement_on_record(
    record: BankRecord, import_id: int,
) -> "Disagreement | None":
    """Return which recorded balance the one *import_id* placed disagrees with.

    Two balances of one run differ by what each is off the walk by, because every
    line between them is in the walk.

    **Only one held at least as firmly counts.**  Where two statements confirm
    each other and a third agrees with neither, the third is the one in doubt, and
    its own receipt and the books-vs-bank page say so; said on the receipt of each
    statement that agrees, it would be said at every import from then on.

    Args:
        record: The account's record, the import in it.
        import_id: An import whose balance stands.

    Returns:
        The :class:`~._anchor.Disagreement` with the firmest such balance, the
        latest among equals, which is the order a walk chooses in
        (:func:`~app.services.bank_record.walk_rank`); ``None`` when there is none.
    """
    # Exactly one run holds a standing balance (``bank_record``'s ``_walk._recorded_runs``).
    [balances] = [
        balances for balances in map(_balances_in, record.runs)
        if import_id in balances
    ]
    ours = balances[import_id]
    against = max(
        (
            other for other in balances.values()
            if other.difference != ours.difference
            and other.evidence.strength >= ours.evidence.strength
        ),
        key=lambda other: (
            *walk_rank(other.evidence, other.day), other.import_id,
        ),
        default=None,
    )
    if against is None:
        return None
    return Disagreement(
        recorded=BankAnchor(
            day=against.day, balance=against.observed,
            evidence=against.evidence, file_name=against.file_name,
            import_id=against.import_id,
        ),
        on=ours.day,
        comes_to=ours.walked - against.difference,
    )
