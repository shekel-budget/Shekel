"""Balance-at-T seam -- when the bank's own balance of a day stands in for a card's typed one.

A balance typed for a card is what its website said at a moment, and the card holds it as
what was owed at the end of that day.  $0.00 typed for Jan 20 at noon, and a $30.00
purchase the bank dates Jan 20 posts that evening: the card read $0.00 from that day on,
where $30.00 was owed (step#7917).  Once a file has shown the day whole, its own balance
of the day is a better reading of the same fact, and the day goes by it.

**A card's day does once all of these hold** (step#7917's Decisions), and by what was typed
until then:

1. **The bank has closed it**: one file covers the day and the one after
   (:meth:`~app.services.bank_record.BankRecord.closed_at`).
2. **It is answered**: every line from the day after the card's books opened through the
   day is matched or skipped.  One that is not is money the records will hold once it is,
   and the bank's balance has it already.
3. **What was typed is explained, or has had time to be.**  It may hold a payment he sent
   and has not recorded, which the bank's balance of the day does not, and going by the
   bank would ask him to pay it again.  So either

   * it differs from the bank's by the sum of some of the day's own lines, which is the
     card read partway through the day; or
   * the files have read the days money sent by then can take to post
     (:data:`~app.services.bank_file_coverage.LONGEST_TO_POST`), and every line of them is
     matched, so that payment would be recorded.

   A payment not recorded, of the very sum of some of the day's purchases, reads as the first
   of these: $600.00 owed, $200.00 bought and $200.00 sent, $600.00 typed.  The card then owes
   $800.00 until the payment's own line is matched.

**The figure** is the bank's balance of the day, plus the recorded money the typed balance
held and the bank took later, less the recorded money the bank took by then that he said
was not in it::

    figure = bank's balance + held and taken after the day - taken by it and not held

$800.00 owed, $200.00 of it sent Jan 17 and taken off the website at once, $600.00 typed
that day, the payment's line dated Jan 19 and a $30.00 purchase that evening: the bank held
$830.00 on Jan 17, and ``830 - 200 = 630`` is owed.  From then on the card steps by its
records, so the line of the 19th moves it nowhere a second time.  Which balance holds what
is the replay's own rule (:func:`~._assertions._true_up_holding`).  Money with no bank line
is in neither part: the bank's balance says nothing of it.

**Nothing is stored.**  Undoing a match or deleting a file puts the typed balance back.

**It reads no interest worked out for a close and no automatic cash back**, and is asked once,
where the fold is assembled (:func:`~._cash_fold._assemble`): the card's payments are priced
over its books with those and without them, and both start again from one figure.

**Cards alone.**  No file is read for any other account a typed balance sets: a property, a
401(k), savings whose interest is estimated.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Iterable
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.bank_file_coverage import LONGEST_TO_POST, SpendingShown
from app.services.bank_record import BankRecord, answers_by_day, bank_record
from app.services.cash_ledger import CashAnchorFact, CashLedgerWalk
from app.utils.money import ZERO

from ._assertions import _true_up_holding


def figures_the_bank_sets(account: Account, walk: CashLedgerWalk) -> dict[int, Decimal]:
    """Return what each balance typed for a card sets where the bank's own stands in for it.

    The module docstring's rule, asked of each balance by itself.

    Args:
        account: The account.
        walk: Its walk.

    Returns:
        ``{balance id: the figure its day is set to}``, signed into the account, holding
        only the balances whose day goes by the bank, one that says the same as it among
        them.  Empty for any account but a card, and for a card with no file.
    """
    if not is_revolving(account) or not walk.anchor_facts:
        return {}
    record = bank_record(account.id)
    closed = [
        (anchor, balance) for anchor in walk.anchor_facts
        if (balance := record.closed_at(anchor.observed_on.civil)) is not None
    ]
    if not closed:
        return {}
    answers = answers_by_day(
        account.id, {anchor.observed_on.civil for anchor, _balance in closed},
    )
    figures: dict[int, Decimal] = {}
    for anchor, balance in closed:
        day = anchor.observed_on.civil
        if not answers.all_answered(after=walk.opening.opened_on, through=day):
            continue
        figure = balance + _held_apart_from_the_bank(walk, anchor)
        if _read_partway(
            anchor.anchor_balance - figure, answers.amounts.get(day, ()),
        ) or (
            _shown_past(record, anchor)
            and answers.all_matched(after=day, through=day + LONGEST_TO_POST)
        ):
            figures[anchor.anchor_id] = figure
    return figures


def _held_apart_from_the_bank(walk: CashLedgerWalk, anchor: CashAnchorFact) -> Decimal:
    """Return what *anchor*'s balance holds that the bank's of its day does not, netted.

    Recorded money a bank line dates, alone: what *anchor* or a balance typed before it holds
    and the bank took after its day, less what the bank took by its day and none of them
    holds.

    Args:
        walk: The card's walk.
        anchor: The balance.

    Returns:
        The net, signed into the account.
    """
    day = anchor.observed_on.civil
    typed_by_then = {
        fact.anchor_id for fact in walk.anchor_facts[:walk.anchor_facts.index(anchor) + 1]
    }
    net = ZERO
    for share in walk.moved:
        taken = share.side.bank_day
        if taken.basis is not SettledDayBasisEnum.OBSERVED:
            continue
        held = _true_up_holding(share, walk.coverage, on_a_card=True) in typed_by_then
        if held and taken.civil > day:
            net += share.amount
        elif not held and taken.civil <= day:
            net -= share.amount
    return net


def _read_partway(typed_less_figure: Decimal, lines: Iterable[Decimal]) -> bool:
    """Return whether some of the day's *lines*, not yet posted, explain what was typed.

    $0.00 typed and $30.00 owed at the day's end, a $30.00 purchase among its lines: read
    before that one posted.  $0.00 typed and $0.00 owed is explained by none.

    Args:
        typed_less_figure: What was typed less what the day would be set to, signed into
            the account.
        lines: What each of the day's lines moved the account by.

    Returns:
        Whether it is the sum of some of them, each taken back out.
    """
    sums = {ZERO}
    for amount in lines:
        sums |= {already - amount for already in sums}
    return typed_less_figure in sums


def _shown_past(record: BankRecord, anchor: CashAnchorFact) -> bool:
    """Return whether the files have read past the days money sent by *anchor*'s day can take.

    Args:
        record: The card's bank record.
        anchor: The balance.

    Returns:
        :meth:`~app.services.bank_file_coverage.SpendingShown.all_of` of its day.
    """
    shown = SpendingShown((
        tuple((run.first_day, run.last_day) for run in record.runs),
    ))
    day = anchor.observed_on.civil
    return shown.all_of(day, day)


__all__ = ["figures_the_bank_sets"]
