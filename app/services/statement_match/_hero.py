"""The Reconcile page's HERO: the four figures that answer *am I done*.

**The one part of the page that reads the account's
:class:`~app.services.bank_agreement.BankAgreement`** -- the books' balance
beside the bank's, day by day.  Everything else
:func:`~._reconcile.reconcile_page` renders is about the statement LINES:
which are waiting, which an act explains, which the owner skipped, and what
the last import recorded; it reads the agreement only to check that it names
the scope's account and to build this.  That is the seam this module was cut
on, out of :mod:`._reconcile` at its 1,000-line ceiling (task#2365,
2026-10-30), before finding **BAL-651**'s fix adds the day the records run
through to the hero.  The page carries the hero as
:attr:`~._reconcile.ReconcilePage.hero`, which
:attr:`~._reconcile.ReconcilePage.is_done` reads.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read, and no query: the
agreement arrives built, because only a route builds the
:class:`~app.services.balance_at.BalanceContext` it needs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from datetime import date
    from decimal import Decimal

    from app.services.bank_agreement import BankAgreement


@dataclass(frozen=True)
class Hero:  # pylint: disable=too-many-instance-attributes
    """The four figures that answer *am I done*.

    Pylint: ``too-many-instance-attributes`` (8/7) -- the eight ARE one answer:
    the day and its four money figures (bank, books, off by, and what waits to
    post between them, ruling#5371), the inbox's count, and the two that say
    whether the day is current.  :attr:`~._reconcile.ReconcilePage.is_done` reads
    three of them together, and the money figures are all present or all absent
    (below), so splitting them would part what that rule binds.

    Ruling: the number is the hero (the design language's first principle).
    Done is ``off_by`` at zero and ``to_explain`` at zero, and the page says
    exactly that under them.

    Attributes:
        day: The day all three figures are about -- the latest day BOTH
            records state a balance for, the books' opening day included
            (:attr:`~app.services.bank_agreement.BankAgreement.headline`,
            ruling **R-BAL286**) -- or ``None`` exactly when no drawn day
            carries both, e.g. no anchored import, or a bank balance placed
            only before the books open, after NOW or past the two-year draw.
        bank: What the bank's own record says the account held that day, or
            ``None`` with *day*.
        books: What the app's records say it held that day, or ``None`` with
            *day*.
        off_by: The books LESS the bank, less what the books hold waiting to
            post (:attr:`~app.services.bank_agreement.AgreementDay.off_by`,
            ruling#5371), or ``None`` with *day*.  **Signed in that
            direction**, which is
            :attr:`~app.services.bank_agreement.AgreementDay.gap`'s own
            convention: positive means the books stand higher.
        waiting: What the books hold that the bank had yet to post by *day*'s
            end -- a card's purchases waiting to post, and a payment a typed
            balance already had (step#6768) -- which :attr:`books`
            holds and :attr:`bank` cannot, or ``None`` with *day*.  So
            :attr:`books` less :attr:`bank` is :attr:`off_by` plus this, and the
            page names it beside the off by rather than leaving the two figures
            above it to be subtracted by eye.  Off a card only such a payment
            can make it anything but ``0.00``.
        to_explain: How many lines the inbox holds.
        unpriced_after: How many drawn days after :attr:`day` the books state
            a balance for and the bank's own record cannot price -- a later
            import placing no balance, the gap before one, or the days after
            every statement through the books' last record.  **Zero is what
            makes the hero current**, and the other four do not imply it, so
            :attr:`~._reconcile.ReconcilePage.is_done` refuses done over it
            and the page says *priced through <day>*.  Named by adversarial
            review 2026-08-29.  *The days after every statement were not
            drawn until finding* **BAL-651** *was fixed (ruling#2346), so
            statements stopping three weeks before the records read zero here
            and the page read Done.*
        records_through: The books' last record -- a settled row, a true-up
            (ruling#2400), or on a card a bill counted from its date (step#4601),
            on or before NOW -- where it falls AFTER
            :attr:`day`, else ``None``.  What the page names beside *priced
            through <day>* (ruling#2346): the records a statement has
            yet to price run that far.  ``None`` with :attr:`day`, and where
            the records end on or before it, since then no record waits on a
            statement.

    **The money figures are all-or-nothing**, and that is the point of
    carrying the day beside them: a hero that printed two of three would be
    inviting a subtraction the app could not perform.
    """

    day: "date | None"
    bank: "Decimal | None"
    books: "Decimal | None"
    off_by: "Decimal | None"
    waiting: "Decimal | None"
    to_explain: int
    unpriced_after: int
    records_through: "date | None"


def hero(agreement: "BankAgreement | None", to_explain: int) -> Hero:
    """Return the four figures that answer *am I done*.

    Args:
        agreement: The account's :class:`~app.services.bank_agreement
            .BankAgreement`, or ``None`` for an account no statement has been
            imported for.
        to_explain: How many lines the inbox holds.

    Returns:
        The :class:`Hero`.  Its money figures are all present or all
        absent, because they are one comparison on one day: an account with no
        anchored import has a bank side nothing places, and printing two of
        three would invite a subtraction the app cannot perform.
    """
    day = None if agreement is None else agreement.headline
    if day is None:
        return Hero(
            day=None, bank=None, books=None, off_by=None, waiting=None,
            to_explain=to_explain, unpriced_after=0, records_through=None,
        )
    last_record_on = agreement.last_record_on
    return Hero(
        day=day.day,
        bank=day.bank_balance,
        books=day.app_balance,
        off_by=day.off_by,
        waiting=day.waiting_through,
        to_explain=to_explain,
        # Each later day has a books balance (the hero's is on or after the
        # opening) and no bank one (the hero is the LATEST carrying both).
        unpriced_after=sum(1 for other in agreement.days if other.day > day.day),
        records_through=(
            last_record_on
            if last_record_on is not None and last_record_on > day.day
            else None
        ),
    )
