"""The ONE rule for WHICH statement cleared a line -- ruling R-FL.

*Is this movement already reflected in the balance the user declared?* is the
question the whole balance arc turns on, and until plan step X-f3a it was
answered by comparing two of the app's own dates:
``settled_on <= the latest assertion's observed_on``
(:meth:`~._amounts.ReconciledThrough.covers`).  The developer's own bank exports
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
are is the fold's to say (``balance_at._assertions``), because this package asks
no account's kind (ruling **R-J**).

**Everywhere else it does not exist yet, and its absence is what made plan step
X-f3a-1 balance-neutral.**  Recording that a statement was walked is X-f3a-2's
fact.  Until it exists every other unlinked line is UNKNOWN, the date rule answers
it, and :meth:`StatementCoverage.clearing_anchor_id` reproduces ``covers``' answer
for every row in the database -- which is why nothing was backfilled: writing the
guess into the link column would launder it into an observation nobody made.

**What a CLEARED line's record may DECIDE is bounded, and the bound is a
theorem** (:meth:`StatementCoverage._recorded_anchor_id`).  While an assertion
RESETS the ledger, the fold can only render a line under a statement closing on
the day the date rule picks -- so the record decides between statements SHARING
a day, which is exactly what the reconcile panel writes, and elsewhere it is
kept on the row while the date rule answers.  Measured: honouring one
disagreeing link made a production clone render ``$2,246.58`` on a day its owner
had asserted ``$2,746.58``.  **Plan step X-f3c is what frees it**, because an
assertion stops resetting anything there.  A purchase on a card is outside
the bound by ruling: a day its owner typed a balance for reads that balance PLUS
the purchases not yet in it, so there is no equality to break.

**The date rule is therefore not a fallback bolted on** -- it is the answer for
UNKNOWN and the answer wherever the reset denies the record its say, and it
lives HERE rather than at any call site.  Ruling R-FL's own amendment required
that much: a link cannot simply REPLACE it, because
:func:`~._walk.dated_deltas` emits every source at its own day and only the
assertion's correction cancels the ones it absorbed.  Plan step X-f4 deletes it
when the cutover makes ``balance(T)`` a sum of postings.

**Assignment, not a prefix scan.**  Both balance walks advanced a monotonic
pointer through day-sorted sources, which is correct only while "cleared by this
assertion" is monotone in the day.  It is today -- the bound above is what makes
it so -- and it stopped being something the money may REST on: the walks now ask
per LINE and GROUP by the answer, so the loaders' ordering is a reproducibility
contract rather than a precondition of the balance, and X-f3c frees the record
without touching either walk again.

**This module imports NOTHING from its own package**: every other module of the
cash ledger may ask the rule.  What it needs of an assertion is the protocol
below, and what it needs of money that moved is one
:class:`~app.services.money_moved.Side`, never a database row.

Services-boundary discipline: plain data in, plain data out; no Flask import, no
query, no write.  :func:`~._events.coverage_for` is the one convenience that
READS, and it lives beside the loader it wraps.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Protocol

from app.services.money_moved import Side
from app.utils.kinds_of_day import ObservedOn


class AssertedStatement(Protocol):
    """What :func:`statement_coverage` needs to know about one assertion.

    Its identity and its day, which is all the rule reads:
    :class:`~._events.CashAnchorFact` satisfies it, and stating it here is what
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
            :func:`~._events.cash_anchor_facts` loads,
            ``(observed_on, created_at, id)`` ascending.
        observed_days: Each assertion's day, parallel to
            :attr:`anchor_ids` and therefore ASCENDING, which is what lets the
            UNKNOWN arm bisect instead of scan.
    """

    anchor_ids: tuple[int, ...]
    observed_days: tuple[ObservedOn, ...]

    def clearing_anchor_id(self, side: Side) -> "int | None":
        """Return the id of the assertion that cleared *side*, or ``None``.

        Ruling **R-FL**, whole:

        * a side naming a statement is cleared by it where the RESET admits
          that -- see :meth:`_recorded_anchor_id`, which bounds the record to
          statements sharing the date rule's day and answers the date rule
          elsewhere;
        * a side naming none is UNKNOWN, and the date rule answers: the
          EARLIEST assertion whose day is on or after its own, because an
          assertion is the closing balance for its civil day (ruling R-DH (a))
          and the first one to close over a movement is the one that would have
          shown it.

        **That default reproduces the monotonic-pointer scan it replaces,
        exactly.**  Both walks absorbed sources in day order while the current
        assertion ``covers`` them, so a source landed at the first assertion
        dated on or after it -- which is what :meth:`_first_covering` returns.
        The difference is that this answer does not depend on any list being
        sorted the way a docstring says it is.

        A side the account has no assertion for at all -- dated after every one,
        or never observed to have moved -- is cleared by nothing and rides on
        top of the ledger, which is the honest answer and the one the app
        already gives.

        Args:
            side: The side of the money that moved.

        Returns:
            The clearing assertion's ``account_anchor_history`` id, or ``None``
            when no assertion cleared it.

        Raises:
            RuntimeError: When *side* names a statement this account has not
                made -- a coverage built for the wrong account, which the schema
                makes otherwise unwritable (:meth:`_recorded_anchor_id`).
        """
        if side.balance_id is not None:
            return self._recorded_anchor_id(side)
        return self._first_covering(_day_taken(side))

    def _closing_over(self, day: date) -> int:
        """Return where the first assertion closing on or after *day* stands.

        **The one expression a balance, the ledger and a card's plan order
        money's day against a balance's by** (finding#1338), on the plain dates of
        both: a bisect over the ascending ``observed_days``.  Saving a card payment
        still compares the days itself (``transfer_service._card_dates``,
        ``_side_days`` and ``_balance_question``), until step#6237 (finding#6793).

        Args:
            day: The day the money moved, or is planned to.

        Returns:
            Its index in :attr:`anchor_ids`, past the end where none does.
        """
        return bisect_left(
            self.observed_days, day, key=lambda observed: observed.civil,
        )

    def _first_covering(self, day: "date | None") -> "int | None":
        """Return the earliest assertion closing on or after *day*.

        The DATE rule -- ruling R-DH (a).

        Args:
            day: The day the money moved, or ``None`` when nothing has
                been observed to move.

        Returns:
            The assertion's id, or ``None`` when no assertion closes over it.
        """
        if day is None:
            return None
        index = self._closing_over(day)
        if index == len(self.anchor_ids):
            return None
        return self.anchor_ids[index]

    def _first_after(self, anchor_id: int, day: date) -> "int | None":
        """Return the first assertion after *anchor_id* closing on or after *day*.

        The clearing rule of money known NOT to be in one assertion: a payment into
        a card marked paid after the card's balance was typed (task#5093;
        :attr:`~app.models.transfer.Transfer.after_balance_id`), or one the paying
        account's bank had yet to take when that account's was (step#6528;
        :attr:`~app.models.transaction_entry.TransactionEntry.after_balance_id`).  An
        assertion closes
        its own day, so the date rule alone puts a payment made on that day inside
        it: $800.00 typed Jan 17 and the $800.00 payment marked paid that day, and
        the card went on owing $800.00.  From the named assertion on it is the date
        rule, unchanged, so a second balance typed for Jan 17 holds the payment.

        Args:
            anchor_id: The assertion the money came after.
            day: The day the money moved, or is planned to.

        Returns:
            The assertion's id, or ``None`` when none made since closes over it.

        Raises:
            ValueError: When *anchor_id* is no assertion of this account, which
                ``fk_transfers_after_balance`` makes unwritable.
        """
        index = max(
            self.anchor_ids.index(anchor_id) + 1,
            self._closing_over(day),
        )
        return self.anchor_ids[index] if index < len(self.anchor_ids) else None

    def anchor_holding(self, side: Side) -> "int | None":
        """Return the assertion that holds money that moved, or ``None`` where none does.

        The clearing rule (:meth:`clearing_anchor_id`), but a payment into a card
        known not to be in a balance, on either account, is held by none up to it
        (:meth:`_first_after`, task#5093).  Asked by the fold's replay
        (``balance_at._assertions``) and by the card's list of payments already marked paid
        (``reconcile_service._marked``), so what the list shows ticked is what the
        balance holds.

        Args:
            side: The side of the money that moved.

        Returns:
            The assertion's id, or ``None``.
        """
        if side.after_balance_id is not None:
            return self._first_after(side.after_balance_id, _day_taken(side))
        return self.clearing_anchor_id(side)

    def planned_anchor_holding(
        self, day: date, after_balance_id: "int | None",
    ) -> "int | None":
        """Return the assertion that holds money a card counts from *day* with no record.

        A bill on a card not marked paid (ruling#2926), and a payment into one as it
        is being marked, whose day follows from the answer
        (``transfer_service._card_dates``).  No statement can have been recorded as
        showing either, so the day answers, by the two rules a recorded side's day is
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
        if after_balance_id is not None:
            return self._first_after(after_balance_id, day)
        return self._first_covering(day)

    def _recorded_anchor_id(self, side: Side) -> "int | None":
        """Return *side*'s recorded clearing assertion where the RESET admits it.

        **While an assertion is a RESET, the fold cannot render a link that
        disagrees with the date about the DAY**, and that is a theorem rather
        than a policy.  A balance at date D is the prefix sum of
        :func:`~._walk.dated_deltas`, which emits each source at its OWN
        bank day and each correction at its assertion's day.  Writing
        ``P(d)`` for that prefix and ``A_j`` for the assertions in day order,
        the corrections telescope, so

            ``P(A_j.day) = A_j.asserted``
              + (sources dated on or before A_j.day)
              - (sources cleared by A_1..A_j)

        and the reset's whole promise -- ruling **R-S**, "an assertion always
        wins" -- is that those two sets are equal for EVERY j.  Under the date
        rule they are, by construction.  A link that moved a source across an
        assertion boundary would break the equality at every j between the two
        days, by the source's whole delta.

        **Measured on a production clone rather than argued**: honouring one
        such link made the fold render ``$2,246.58`` on 2026-03-27 for an
        account whose owner had asserted ``$2,746.58`` that day.  The mirror
        direction reads ``anchor + X``, which is the ``$4,001.42`` class the day
        partition exists to make unspellable.

        So the record is honoured where it only chooses between assertions
        SHARING a day -- which is what the reconcile panel writes off a card,
        because it names the GOVERNING assertion while the date rule takes the
        first of that day, and production carries three such days on Checking.
        On a card the panel dates a tick by the item's own day (task#2958), so for
        a bill a true-up between that day and the linked one answers by the date
        rule, as it did for the bill unticked (ruling#2926); a purchase there
        is :meth:`named_anchor_id`'s.  That
        choice is real: it decides which correction the posted ledger books the
        line under.  It is invisible to every BALANCE, because the fold reads a
        day's boundary after every step on it.

        **Anywhere else the DATE rule answers, and it does not raise.**  A
        refusal was written first and an adversarial review's own question
        killed it: assertions are not immutable in effect, because a user may
        record a BACK-DATED one (``anchor_service.resolve_observation_day``
        bounds it only at ``earliest_recordable_day``).  Inserting one between a
        line's settle day and its statement's re-points the date rule and
        strands a link that was consistent when written -- so a raise here would
        be a 500 on every screen showing that account, reached by an ordinary
        act, with no in-app repair.  Falling back is not silence about a wrong
        answer: BOTH branches render the balance the user asserted, the record
        stays on the row for the reader that wants it, and what the reset denies
        it is only the power to move money.

        **The CUTOVER is what lifts the restriction**, not a wider rule here.
        Plan step X-f3c makes ``balance(T)`` opening equity plus the sum of
        postings; an assertion stops resetting anything, and a line may then
        clear on whatever day the bank says.

        Args:
            side: A side whose ``balance_id`` is set.

        Returns:
            The recorded assertion id where the reset admits it, else the date
            rule's own answer (possibly ``None``).

        Raises:
            RuntimeError: When the named assertion is not one this account made.
                Unwritable through the schema -- the composite foreign keys scope
                a link to the row's own account -- so it means this coverage was
                built for a DIFFERENT account than the line it was asked about,
                which is a programming error and not a data era.
        """
        covering = self._first_covering(_day_taken(side))
        named = self.named_anchor_id(side)
        if covering is None:
            return None
        if self.day_of(named) != self.day_of(covering):
            return covering
        return named

    def named_anchor_id(self, side: Side) -> int:
        """Return the assertion *side* names, whatever day it closes.

        The clearing rule of a line only a tick puts inside a balance: a purchase
        on a card (ruling#5060 and ruling#5061).  Bought Jan 20, $250.00 typed for that day
        and $305.00 typed Jan 22 and ticked there: the Jan 22 balance holds it, and
        Jan 20 and 21 read $250.00 plus the $55.00.  The date rule would put it in
        Jan 20's, and a tick would lower two days the owner had not ticked it on.

        Args:
            side: A side whose ``balance_id`` is set.

        Returns:
            Its ``balance_id``.

        Raises:
            RuntimeError: When the named assertion is not one this account made
                (:meth:`_recorded_anchor_id`).
        """
        if side.balance_id not in self.anchor_ids:
            raise RuntimeError(
                f"clearing link {side.balance_id} names an assertion "
                f"this account has not made.  The composite foreign keys "
                f"fk_transactions_reconciled_by / "
                f"fk_transaction_entries_reconciled_by make a cross-account "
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


def _day_taken(side: Side) -> "date | None":
    """Return the day the bank took *side*'s money, or ``None`` while it has not been seen to."""
    return None if side.bank_day is None else side.bank_day.civil


def statement_coverage(
    anchors: "Iterable[AssertedStatement]",
) -> StatementCoverage:
    """Return the clearing rule for an account, from its assertion facts.

    Takes the facts rather than an account id, so a caller already holding them
    -- a :class:`~._walk.CashLedgerWalk`, whose ``coverage`` this is -- pays no
    second query, and a caller that
    does not (:func:`~._events.coverage_for`) has exactly one place that turns
    an id into them.

    Args:
        anchors: The account's assertions in walk order
            (:func:`~._events.cash_anchor_facts`, ``(observed_on, created_at,
            id)`` ascending).  **The day order is this function's precondition
            and its only one**: :meth:`StatementCoverage.clearing_anchor_id`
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
