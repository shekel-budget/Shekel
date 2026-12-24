"""
Shekel Budget App -- Effective-dated resolution

The ONE "which row is in effect on a day" walk for a series of rows that
each carry an ``effective_date`` and supersede one another: the row with the
greatest ``effective_date`` at or before the day, and ``None`` before the
earliest row (the series did not exist yet).  Escrow line versions
(:mod:`app.services.escrow_calculator`) and a card's APR rows
(:mod:`app.services.card_apr`) both resolve through it; it was spelled in
each until plan step credit_card:CC-3's review found the second copy (rule 14:
one walk).  Four more spellings of the family remain, three with a fallback of their
own and one with this leaf's ``None`` -- two in
:mod:`app.services.loan_ledger._periods` (``_rate_at_date``,
``_recorded_pi_at_date``), one in :mod:`app.services.rate_period_engine`
(``period_for_date``) and one in
:mod:`app.services.template_amount_service` (``_version_in_effect``) -- and
folding them onto this leaf is ledger row
**BAL-524**'s, owned by plan step ``balance:X-ct`` (filed 2026-09-18; the row
lists each with its fallback).  *Two more are gone: the
amortization engine's ``_governing_terms``, which plan step recurrence:R16-f
deleted with the contract's forward projection it served, and
``template_amount_service.build_amount_history``'s own copy, which reads
``_version_in_effect`` since step#5313.*

**A row may carry NO date**: what the series held before any change of it was
stated, such as a card's starting terms (step#6149).  :func:`starts_on` puts it
before every day, the one statement of where it sorts, and every walk here reads
a row's start through it.

**A series that HOLDS FLAT before its first row** has its walk here too,
:func:`in_effect_or_earliest`, built on :func:`in_effect_on` rather than beside
it, and the span of days it gives each row, :func:`span_in_effect_or_earliest`,
built on that: a card's dated terms read through both (step#2331,
ruling#2333).

**What a history shows beside each row** (Current, Scheduled, Earliest, Past)
is :func:`history_status`, read by a definition's price history and by its
history of what happens to money left over (step#6530).  The escrow drawer has
its own (:func:`app.services.escrow_calculator._version_status`), because an
escrow line's rows can be removals.

A leaf: the standard library only.
"""

from collections.abc import Iterable
from datetime import date
from typing import TypeVar

#: Any row carrying an ``effective_date``, ``None`` for one that names no day;
#: the caller's type comes back.
Row = TypeVar("Row")


def starts_on(row: Row) -> date:
    """Return the day *row* takes effect, for ordering: before every day when it has none.

    Args:
        row: A row exposing an ``effective_date``, which may be ``None``.

    Returns:
        Its ``effective_date``, or :data:`datetime.date.min` for a row with none.
        A day to compare, never one to show: the row states no day.
    """
    return date.min if row.effective_date is None else row.effective_date


def in_effect_on(rows: Iterable[Row], on_date: date) -> Row | None:
    """Return the row in effect on *on_date*, or ``None`` before the first.

    Args:
        rows: Rows each exposing an ``effective_date``, in any order.
        on_date: The day to resolve.

    Returns:
        The row with the greatest ``effective_date <= on_date``, one with no
        date before every dated one; ``None`` when no row starts on or before
        *on_date*.
    """
    candidates = [row for row in rows if starts_on(row) <= on_date]
    return max(candidates, key=starts_on, default=None)


def in_effect_or_earliest(rows: Iterable[Row], on_date: date) -> Row | None:
    """Return the row in effect on *on_date*; before the first, the first.

    :func:`in_effect_on`'s answer wherever it has one, and the EARLIEST row
    for a day before every row: the series holds flat backwards, ruling
    **R-I**'s shape for a stated figure, so a resolver over a series with
    any row is total.  ``None`` is reserved for an EMPTY series.

    Args:
        rows: Rows each exposing an ``effective_date``, in any order.
        on_date: The day to resolve.

    Returns:
        The row with the greatest ``effective_date <= on_date``; the row with
        the least ``effective_date`` when none is on or before *on_date*;
        ``None`` when *rows* is empty.
    """
    rows = list(rows)
    found = in_effect_on(rows, on_date)
    if found is not None:
        return found
    return min(rows, key=starts_on, default=None)


def span_in_effect_or_earliest(
    rows: Iterable[Row], on_date: date,
) -> tuple[Row, date | None, date | None] | None:
    """Return :func:`in_effect_or_earliest`'s row and the span ``[start, end)`` it governs.

    The span is every day that walk answers this same row on: from the row's
    own date -- or, for the EARLIEST row, from the beginning of time, because
    the series holds flat backwards -- until the next row's date, or forever
    for the latest.  Stated here, beside the hold-flat rule it follows, so a
    walk that steps from span to span (a card's statement closes,
    :mod:`app.services.card_statement`) never re-derives which days the rule
    gives a row.

    Args:
        rows: Rows each exposing an ``effective_date``, in any order.
        on_date: The day to resolve.

    Returns:
        ``(row, start, end)``: ``start`` is ``None`` for the earliest row and
        ``end`` is ``None`` for the latest; ``None`` when *rows* is empty.
    """
    rows = list(rows)
    row = in_effect_or_earliest(rows, on_date)
    if row is None:
        return None
    start = starts_on(row)
    has_earlier = any(starts_on(other) < start for other in rows)
    end = min(
        (starts_on(other) for other in rows if starts_on(other) > start),
        default=None,
    )
    return row, (start if has_earlier else None), end


def history_status(
    row: Row, *, in_effect: Row | None, earliest: Row, on_date: date,
) -> tuple[str, str]:
    """Return how a history panel marks *row*: ``(key, label)``.

    The row in effect on *on_date* is ``current``; one that starts later is
    ``scheduled``, a change already set; the oldest, when it is neither, is
    ``earliest``, named because it answers every day before the first change.
    Anything else is ``past``.

    Args:
        row: The row to mark.
        in_effect: The series' row in effect on *on_date*.
        earliest: The series' oldest row.
        on_date: The day the history is read on.

    Returns:
        ``(status_key, status_label)``: the CSS modifier and its caption, both
        worked out here so a template never compares a status string.
    """
    if row is in_effect:
        return ("current", "Current")
    if starts_on(row) > on_date:
        return ("scheduled", "Scheduled")
    if row is earliest:
        return ("earliest", "Earliest")
    return ("past", "Past")
