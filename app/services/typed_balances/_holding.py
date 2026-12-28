"""The ONE rule for WHICH statement cleared a line -- ruling R-FL.

*Is this movement already reflected in the balance the user declared?* is the
question the whole balance arc turns on, and until plan step X-f3a it was
answered by comparing two of the app's own dates:
``settled_on <= the latest assertion's observed_on``
(:meth:`~app.services.cash_ledger.ReconciledThrough.covers`).  The developer's own bank exports
measured that guess -- of 55 Checking assertions only 17 equal the bank's
closing balance for their day, and of 110 movements matched to bank lines on
exact amount only 33 carry the day the bank posted them -- and
``ReconciledThrough``'s own docstring had already named the remedy: *"what
removes it is an OBSERVATION, not a second derived date"*.

**The observation is a LINK**, on the side of the money it is about
(:attr:`app.services.money_moved.Side.balance_id`): the ``account_anchor_history``
row whose statement showed it, under a composite foreign key that makes a link to
another account's statement unrepresentable (migration ``d5b8e2c74a19``).

**Three states, not two** (developer ruling, 2026-08-14).  A line is

* **CLEARED** -- it names a statement;
* **UNKNOWN** -- it names none, and no statement has been recorded as walked
  line by line over its date, so the app does not know.  The date rule answers
  here, exactly as it always has;
* **NOT CLEARED** -- a statement covering its date WAS walked line by line and
  did not show it, so it is genuinely outstanding.

**The third state exists for one kind of line, a purchase on a card**, recorded in
an envelope or put there by Credit (ruling#5060 and ruling#5061): one nobody has
seen post is NOT CLEARED by any balance typed for the card until it is ticked, and
ticked it is cleared by the statement it names,
that one exactly (:meth:`StatementCoverage.named_anchor_id`).  A posting day, the
bank line's or for a purchase the owner's, ends the state, and the date rule answers
(task#5094).  Which lines those
are is the fold's to say (``balance_at._assertions``), which reads what a card counts
beside its movements.

**Everywhere else it does not exist yet, and its absence is what made plan step
X-f3a-1 balance-neutral.**  Recording that a statement was walked is X-f3a-2's
fact.  Until it exists every other unlinked line is UNKNOWN, the date rule answers
it, and :meth:`StatementCoverage.anchor_holding` reproduces ``covers``' answer
for every row in the database -- which is why nothing was backfilled: writing the
guess into the link column would launder it into an observation nobody made.

**What a CLEARED line's record may DECIDE is bounded, and the bound is a
theorem** (:meth:`StatementCoverage._index_holding`).  While an assertion RESETS
the ledger, a balance reads the figure typed for its day only where every line it
holds counts from that day or before.  So a line held by an EARLIER balance than
its bank day's own counts from that balance's day
(:meth:`StatementCoverage.counted_from`, step#6768), and one naming a LATER balance
goes by the date rule: between the two days stands a balance that would have to
read its typed figure plus the line.  Measured: honouring one such link made a
production clone render ``$2,246.58`` on a day its owner had asserted
``$2,746.58``.  A purchase on a card is outside
the bound by ruling: a day its owner typed a balance for reads that balance PLUS
the purchases not yet in it, so there is no equality to break.

**On an account a typed balance only checks, nothing resets** (step#1226,
ruling#5020).  There this rule answers only which typed balance a line is in, for
what that balance is compared with (``balance_at._assertions.held_by_then``): no day
money counts from is its to say
(:meth:`~app.services.cash_ledger.CashLedgerWalk.counted_from`).

**The date rule is therefore not a fallback bolted on** -- it is the answer for
UNKNOWN and the answer wherever the reset denies the record its say, and it
lives HERE rather than at any call site.  Ruling R-FL's own amendment required
that much: a link cannot simply REPLACE it, because
:func:`~app.services.cash_ledger.dated_deltas` emits every source and only the
assertion's correction cancels the ones it absorbed.

**Assignment, not a prefix scan.**  Both balance walks advanced a monotonic
pointer through day-sorted sources, which is correct only while "cleared by this
assertion" is monotone in the day.  It is today, in the day a line counts from -- the
bound above is what makes it so -- and it stopped being something the money may REST on:
the walks now ask
per LINE and GROUP by the answer, so the loaders' ordering is a reproducibility
contract rather than a precondition of the balance.

**This module imports NOTHING from its own package**, so the loaders beside it may
ask the rule.  What it needs of an assertion is the protocol
below, and what it needs of money that moved is one
:class:`~app.services.money_moved.Side`, never a database row.

Services-boundary discipline: plain data in, plain data out; no Flask import, no
query, no write.  :func:`~._facts.coverage_for` is the one convenience that
READS, and it lives beside the loader it wraps.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Iterable, Protocol

from app.utils.kinds_of_day import ObservedOn

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.money_moved import Side


class AssertedStatement(Protocol):
    """What :func:`statement_coverage` needs to know about one assertion.

    Its identity and its day, which is all the rule reads:
    :class:`~._facts.CashAnchorFact` satisfies it, and stating it here is what
    lets this module import nothing from its own package.

    Attributes:
        anchor_id: The ``budget.account_anchor_history`` row's own id -- the
            value a cleared line names.
        observed_on: The day the asserted balance was true for.
    """

    anchor_id: int
    observed_on: ObservedOn


@dataclass(frozen=True)
class StatementCoverage:
    """An account's assertions, and which of them holds a given line.

    Built once per account from its assertion facts
    (:func:`statement_coverage`) and asked per line.  It is the ONE
    implementation of ruling R-FL's rule, for money that moved
    (:meth:`anchor_holding`) and for money planned (:meth:`planned_anchor_holding`).

    **It answers WHICH assertion, not merely WHETHER**: an assertion's correction
    is ``asserted balance - the sum of what it cleared``, so a line assigned to
    the wrong assertion moves two corrections even when the day-level balance
    survives.

    Attributes:
        anchor_ids: The account's assertion ids in walk order -- the order
            :func:`~._facts.cash_anchor_facts` loads,
            ``(observed_on, created_at, id)`` ascending.
        observed_days: Each assertion's day, parallel to
            :attr:`anchor_ids` and therefore ASCENDING, which is what lets the
            UNKNOWN arm bisect instead of scan.
    """

    anchor_ids: tuple[int, ...]
    observed_days: tuple[ObservedOn, ...]

    def anchor_holding(self, side: Side) -> "int | None":
        """Return the assertion that holds money that moved, or ``None`` where none does.

        Ruling **R-FL**, whole:

        * a side naming no statement is UNKNOWN, and the date rule answers: the
          EARLIEST assertion on or after the first day a balance has it
          (:attr:`~app.services.money_moved.Side.in_balances_from`,
          :meth:`_closing_over`), because an assertion is the closing balance for its
          civil day (ruling R-DH (a));
        * a side naming one is held by it, unless the date rule finds an earlier day
          (:meth:`_index_holding`);
        * a payment into a card known NOT to be in a balance, on either account, is
          held by none up to it (task#5093, step#6528), unless the card's own line says
          it was sent before that balance's day (:meth:`_first_allowed`).

        A side dated after every assertion, or never observed to have moved, is held
        by nothing and rides on top of the ledger.  Asked by the fold's replay
        (``balance_at._assertions``) and by the card's list of payments already marked
        paid (``reconcile_service._marked``), so what the list shows ticked is what the
        balance holds.

        Args:
            side: The side of the money that moved.

        Returns:
            The assertion's ``account_anchor_history`` id, or ``None``.

        Raises:
            RuntimeError: When *side* names a statement this account has not made
                (:meth:`named_anchor_id`).
        """
        return self._id_at(self._index_holding(side))

    def counted_from(self, side: Side) -> date:
        """Return the day the account counts *side*'s money from.

        **The bank's day, or the day of the balance that holds it where that is
        earlier** (step#6768).  $200.00 sent to a card and off the $800.00 typed for Jan
        17, then posted Jan 18: the $800.00 had it, so the card counts it from Jan 17 and
        owes $800.00 on both days.  Counted from Jan 18 while the $800.00 holds it, Jan 17
        would read $1,000.00, the day $800.00 was typed for.

        For every other side the two are one day: the date rule picks a balance typed
        before the bank took the money only for a payment into a card, whose line says it
        was sent by then.

        Args:
            side: A side the bank was seen to take.

        Returns:
            The civil day.
        """
        taken = side.bank_day.civil
        index = self._index_holding(side)
        if index == len(self.anchor_ids):
            return taken
        return min(taken, self.observed_days[index].civil)

    def _index_holding(self, side: Side) -> int:
        """Return where the assertion holding *side* stands, past the end where none does.

        The first one its day and its "not in" balance allow
        (:meth:`_first_allowed`), or the one it names where that is no later.

        **A LATER one named loses to the date rule, and that is a theorem rather
        than a policy, while an assertion is a RESET.**  A balance at date D is the
        prefix sum of :func:`~app.services.cash_ledger.dated_deltas`, which emits each
        source at the day it counts from and each correction at its assertion's day.
        Writing ``P(d)`` for that prefix and ``A_j`` for the assertions in day order,
        the corrections telescope, so

            ``P(A_j.day) = A_j.asserted``
              + (sources counted on or before A_j.day)
              - (sources held by A_1..A_j)

        and the reset's whole promise -- ruling **R-S**, "an assertion always
        wins" -- is that those two sets are equal for EVERY j.  A source held by an
        assertion on or after its bank day counts from that bank day; one held by an
        EARLIER assertion counts from that one's day
        (:meth:`counted_from`): both are in both sets from the holding assertion on
        and in neither before it.  A source held by a LATER one would be counted by
        the date rule's assertion and held by none yet, so that day would read the
        typed figure plus the source.

        **Measured on a production clone rather than argued**: honouring one
        such link made the fold render ``$2,246.58`` on 2026-03-27 for an
        account whose owner had asserted ``$2,746.58`` that day.

        **Between assertions of ONE day the name decides**, which is what the
        reconcile panel writes off a card: it names the GOVERNING assertion while the
        date rule takes the first of that day, and production carries three such days on
        Checking.  That choice decides which correction the worked-out ledger books the
        line under, and no BALANCE shows it, because the fold reads a day's boundary
        after every step on it.  On a card the panel dates a tick by the item's own day
        (task#2958), so for a bill a true-up between that day and the linked one answers
        by the date rule, as it did for the bill unticked (ruling#2926); a purchase
        there is :meth:`named_anchor_id`'s.

        **It does not raise for a later one.**  Assertions are not immutable in effect:
        a user may record a BACK-DATED one
        (``anchor_service.resolve_observation_day`` bounds it only at
        ``earliest_recordable_day``), which re-points the date rule and strands a link
        that was consistent when written, so a raise here would be a 500 on every
        screen showing that account, reached by an ordinary act.  The balance the user
        asserted is rendered either way, and the record stays on the row for the reader
        that wants it.

        Args:
            side: The side of the money that moved.

        Returns:
            Its index in :attr:`anchor_ids`, past the end for none.
        """
        if side.bank_day is None:
            return len(self.anchor_ids)
        earliest = self._first_allowed(side)
        dated = max(earliest, self._closing_over(side.in_balances_from))
        if side.balance_id is None:
            return dated
        named = self.anchor_ids.index(self.named_anchor_id(side))
        if named < earliest:
            return dated
        if dated < len(self.anchor_ids) and (
            self.observed_days[dated].civil < self.observed_days[named].civil
        ):
            return dated
        return named

    def _first_allowed(self, side: Side) -> int:
        """Return where the first assertion that may hold *side* stands.

        Past the one it is known not to be in (:meth:`_first_past`), and **never past one
        typed for a day after the card's own line says it was sent** (step#6768): the
        card's website had dropped by then (ruling#6700), whatever was said or planned.
        On an assertion's own day the line does not say the hour, so what was known of
        that one stands.  $200.00 said not to be in the $800.00 typed for Jan 17, and its
        line then says Jan 16: the $800.00 had it.  Jan 17: it did not.

        Read each time and erasing nothing, so a line matched by mistake and undone
        leaves what was known as it was.

        Args:
            side: The side of the money that moved.

        Returns:
            Its index in :attr:`anchor_ids`, past the end for none.
        """
        past = self._first_past(side.after_balance_id)
        if side.sent_on is None:
            return past
        return min(past, bisect_right(
            self.observed_days, side.sent_on, key=lambda observed: observed.civil,
        ))

    def _closing_over(self, day: date) -> int:
        """Return where the first assertion closing on or after *day* stands.

        The DATE rule (ruling R-DH (a)): the first balance to close over money that
        moved is the one that would have shown it.

        **The one expression a balance, the ledger and a card's plan order
        money's day against a balance's by** (finding#1338), on the plain dates of
        both: a bisect over the ascending ``observed_days``.  Saving a card payment
        still compares a balance's day with the day a payment would move by its dates alone
        (``transfer_service._card_dates`` and ``_balance_question``), to ask whether that
        balance is one to name; which balance holds it is asked here.

        Args:
            day: The day the money moved, or is planned to.

        Returns:
            Its index in :attr:`anchor_ids`, past the end where none does.
        """
        return bisect_left(
            self.observed_days, day, key=lambda observed: observed.civil,
        )

    def _first_past(self, after_balance_id: "int | None") -> int:
        """Return where the first assertion that may hold money not in *after_balance_id* stands.

        The rule of money known NOT to be in one assertion: a payment into
        a card marked paid after the card's balance was typed (task#5093;
        :attr:`~app.models.transfer.Transfer.after_balance_id`), or one the paying
        account's bank had yet to take when that account's was (step#6528;
        :attr:`~app.models.transaction_entry.TransactionEntry.after_balance_id`).  An
        assertion closes
        its own day, so the date rule alone puts a payment made on that day inside
        it: $800.00 typed Jan 17 and the $800.00 payment marked paid that day, and
        the card went on owing $800.00.  Past the named assertion it is the date
        rule, unchanged, so a second balance typed for Jan 17 holds the payment.

        Args:
            after_balance_id: The assertion the money came after, or ``None``.

        Returns:
            The index after it, the first of all for ``None``.

        Raises:
            ValueError: When *after_balance_id* is no assertion of this account, which
                ``fk_transfers_after_balance`` makes unwritable.
        """
        if after_balance_id is None:
            return 0
        return self.anchor_ids.index(after_balance_id) + 1

    def _id_at(self, index: int) -> "int | None":
        """Return the id of the assertion at *index*, or ``None`` past the end."""
        return self.anchor_ids[index] if index < len(self.anchor_ids) else None

    def planned_anchor_holding(
        self, day: date, after_balance_id: "int | None",
    ) -> "int | None":
        """Return the assertion that holds money a card counts from *day* with no record.

        A bill on a card not marked paid (ruling#2926), and a payment into one that nobody
        gave a day, whose day follows from the answer
        (``money_moved._worked_out``).  No statement can have been recorded as
        showing either's day, so the day answers, by the two rules a recorded side's day is
        asked: marking the bill paid on that day moves it into no balance and out of
        none.  Never asked of a payment nobody is marking: that is in no typed balance
        (ruling#6503).

        Args:
            day: The day the card counts it from.
            after_balance_id: The last assertion the money is known not to be in,
                or ``None``.

        Returns:
            The assertion's id, or ``None``.
        """
        return self._id_at(
            max(self._first_past(after_balance_id), self._closing_over(day)),
        )

    def named_anchor_id(self, side: Side) -> int:
        """Return the assertion *side* names, whatever day it closes.

        For every other side it is one of the two :meth:`_index_holding` chooses from,
        and the whole clearing rule of a line only a tick puts inside a balance: a purchase
        on a card (ruling#5060 and ruling#5061).  Bought Jan 20, $250.00 typed for that day
        and $305.00 typed Jan 22 and ticked there: the Jan 22 balance holds it, and
        Jan 20 and 21 read $250.00 plus the $55.00.  The date rule would put it in
        Jan 20's, and a tick would lower two days the owner had not ticked it on.

        Args:
            side: A side whose ``balance_id`` is set.

        Returns:
            Its ``balance_id``.

        Raises:
            RuntimeError: When the named assertion is not one this account made.
                Unwritable through the schema -- the composite foreign keys scope
                a link to the row's own account -- so it means this coverage was
                built for a DIFFERENT account than the line it was asked about,
                which is a programming error and not a data era.
        """
        if side.balance_id not in self.anchor_ids:
            raise RuntimeError(
                f"clearing link {side.balance_id} names an assertion "
                f"this account has not made.  The composite foreign key "
                f"fk_transaction_entries_reconciled_by makes a cross-account "
                f"link unwritable, so this is a coverage built for a DIFFERENT "
                f"account than the line it was asked about."
            )
        return side.balance_id

    def day_of(self, anchor_id: int) -> ObservedOn:
        """Return the day one of this account's assertions was true for.

        Args:
            anchor_id: An id in :attr:`anchor_ids`.

        Returns:
            Its day, from :attr:`observed_days`.
        """
        return self.observed_days[self.anchor_ids.index(anchor_id)]


def statement_coverage(
    anchors: "Iterable[AssertedStatement]",
) -> StatementCoverage:
    """Return the clearing rule for an account, from its assertion facts.

    Takes the facts rather than an account id, so a caller already holding them
    -- a :class:`~app.services.cash_ledger.CashLedgerWalk`, whose ``coverage`` this is -- pays no
    second query, and a caller that
    does not (:func:`~._facts.coverage_for`) has exactly one place that turns
    an id into them.

    Args:
        anchors: The account's assertions in walk order
            (:func:`~._facts.cash_anchor_facts`, ``(observed_on, created_at,
            id)`` ascending).  **The day order is this function's precondition
            and its only one**: :meth:`StatementCoverage.anchor_holding`
            bisects ``observed_days``, so a list not ascending in
            ``observed_on`` would answer the UNKNOWN arm wrongly.  It is stated
            once at the loader (finding N-133 / R1) rather than re-sorted here.
            An empty list is legal and yields a coverage that clears nothing,
            which is the honest answer for an account whose owner has never
            declared a balance -- production-unreachable (migration
            ``cfb15e782f86`` plus ``account_service.create_account`` guarantee
            an opening row) and answered rather than raised, exactly as the walk
            answers it.

    Returns:
        The account's :class:`StatementCoverage`.
    """
    ordered = list(anchors)
    return StatementCoverage(
        anchor_ids=tuple(anchor.anchor_id for anchor in ordered),
        observed_days=tuple(anchor.observed_on for anchor in ordered),
    )
