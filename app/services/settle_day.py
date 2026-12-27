"""
Shekel Budget App -- The settle DAY and how it is known

WHEN a row's money moved and HOW that day is known, as ONE value (plan step
**X-az**, finding **N-332**).  ``settled_on`` alone carried three different
kinds of fact -- a day the bank showed, a day a balance was asserted for, and a
day the owner typed -- and nothing on the row said which, so the statement
matcher told them apart by testing whether ``reconciled_by_id`` was populated.

**It is a VALUE TYPE rather than a second parameter, and that placement is the
whole structural half of this step.**  :class:`~app.services.status_seam.Settlement`
is its twin one column over: the figure and its basis are one fact, so they
travel as one value and a door cannot build a malformed pair to hand over.  A
loose ``settled_day_basis`` parameter beside ``settled_on`` would be two facts
with a default between them -- and a default is exactly how a caller silently
records the wrong provenance.  With one value there is no default to get wrong:
a door that knows a day states how it knows it, or it passes nothing at all.

**Why a shared leaf rather than a home in either door's package.**  A payment's
day is stated by ``status_seam`` and a purchase's by ``entry_service``, so a value
type living in either would make the other import a package it has no other
business with.

**It writes nothing, and that is what lets everything read it** (step#6231).
The pair is assigned by ``money_writer``, which asks the cash ledger whether the
account's books reach the day.  It lived here until then, so
this module imported the cash ledger, and nothing the cash ledger stands on --
the reader of money that moved (:mod:`app.services.money_moved`), the loan
loaders -- could decode a stored day through :func:`settle_day_from_columns`.

Pure: a frozen value, one ``ref_cache`` lookup, and functions that read a row's
two columns.  No query, no session of its own, no commit, no Flask.
"""

from dataclasses import dataclass
from datetime import date
from typing import Optional

from app import ref_cache
from app.enums import SettledDayBasisEnum
from app.models.mixins import reject_settle_instant
from app.models.transaction_entry import TransactionEntry
from app.utils.kinds_of_day import MovedOn


@dataclass(frozen=True)
class SettleDay:
    """WHEN a row's money moved and HOW that day is known.

    Attributes:
        day: The civil day the money moved.  Never ``None`` -- a row with no
            day carries no :class:`SettleDay` at all, which is what the
            ``| None`` on every parameter typed with it means.
        basis: How that day is known
            (:class:`app.enums.SettledDayBasisEnum`).
        made_on: The day the bank says the money was sent, where a door states
            :attr:`day` from a matched bank line, whatever row it is matched to;
            ``None`` everywhere else, a stored day included.  Read only for a payment
            into a card, as its own line is matched: which typed balance it came after
            (``transfer_service._card_dates.balance_it_came_after``) and whether to ask
            (``_matched_line.line_asks``).  Never stored: the matched line keeps it
            (step#6768).

    **The ``datetime`` refusal is in the constructor**, which is one layer
    earlier than it used to be reachable.  ``datetime`` subclasses ``date``, so
    the annotation above catches nothing and PostgreSQL truncates the instant on
    the UTC session clock -- filing an 8pm-Eastern settle under tomorrow
    (finding **N-179**).  The rule itself is
    :func:`app.models.mixins.reject_settle_instant`, stated once on the
    column and reused here rather than restated: refusing at construction means
    a wrong-typed day cannot even be packaged for a door, while the ORM
    validator stays the backstop for a direct column assignment.
    """

    day: date
    basis: SettledDayBasisEnum
    made_on: date | None = None

    def __post_init__(self) -> None:
        """Refuse a value that is not a civil day.

        **Two refusals, and both are the class's own documented invariant made
        a predicate** -- a value type that states a rule and does not enforce it
        is the shape this project deletes.

        Raises:
            TypeError: When :attr:`day` is a ``datetime`` (from
                :func:`app.models.mixins.reject_settle_instant`).  A
                programming error at the call site -- no form can submit an
                instant -- so it is not a ``ValidationError``.
            ValueError: When :attr:`day` is ``None``.  A row with no settle day
                carries no :class:`SettleDay` at all -- that is what the
                ``| None`` on every parameter typed with this means -- so a
                ``None`` here is a caller that meant to pass no value and wrapped
                one instead.  Left unrefused it constructs a pair with a NULL day
                and a non-NULL basis, which every ``ck_*_settle_day_basis_pairing``
                makes unstorable, and which the refusals raise on first.
        """
        if self.day is None:
            raise ValueError(
                "A SettleDay states a day that HAPPENED, so it cannot wrap "
                "None. A row with no settle day carries no SettleDay at all: "
                "pass None in place of the whole value, which is what every "
                "door typed 'SettleDay | None' means by it."
            )
        reject_settle_instant(self.day)

    @property
    def basis_id(self) -> int:
        """Return the ``ref.settled_day_bases`` id for :attr:`basis`.

        Returns:
            int -- resolved through ``ref_cache.settled_day_basis_id``, which
            is how every ref member reaches SQL in this project.

        Raises:
            RuntimeError: If the ref cache has not been initialized.
        """
        return ref_cache.settled_day_basis_id(self.basis)


def is_evidence(day: SettleDay) -> bool:
    """Return whether *day* is its row's OWN, rather than borrowed.

    ``observed``, ``asserted`` and ``entered`` are evidence -- the bank, a
    balance assertion, or the owner said so -- and ``borrowed`` is the one
    member that is not (:class:`~app.enums.SettledDayBasisEnum`; only a
    transfer side is ever borrowed).  The ONE statement of that partition in
    ``app/`` (the REC-552 study's seam S1): a transfer side's day function
    (``transfer_service._side_days``), the popover's day boxes and the status
    seam's mirror all ask it.  It lives beside :class:`SettleDay` rather than
    in ``transfer_service`` because the seam, which ``transfer_service``
    calls, asks it too.  The relabel migration's frozen SQL states it for
    itself, because a migration may not import the application.

    Args:
        day: A stored or stated day.

    Returns:
        ``True`` unless *day* is borrowed.
    """
    return day.basis is not SettledDayBasisEnum.BORROWED


def submitted_settle_day(
    submitted_day: date, recorded: "SettleDay | None",
) -> "SettleDay":
    """Return the pair a FORM submission means -- and refuse to launder a basis.

    **The ECHO rule for the settle DAY, stated once for all three form doors**
    (the transaction PATCH, the transfer PATCH and the entry PATCH), and it is
    :func:`app.services.status_seam.figure_for_status`' own rule one column
    over: both full-edit forms and the purchase popover submit the row's WHOLE
    state on Save, so a day that arrives EQUAL to the day the row already
    records is the control coming back untouched.  It asserts nothing.

    **Without it the step re-opens the defect it closes, and the cost is
    measured.**  A submitted day was wrapped as ``entered`` unconditionally, so
    an untouched Save on a purchase the reconcile panel had ticked rewrote its
    ``asserted`` bound as the owner's own typing -- with the day unchanged, so
    nothing released the clearing link and nothing signalled the change.
    ``CandidateRow.expected_window`` then collapsed that purchase from the span
    ``(purchased_on, settled_on)`` to a POINT at the assertion day, putting it
    out of reach of its own bank line, which the merchant policy offers to
    RECORD: the ``$3,590.00`` / 50-duplicate mechanism finding **N-332** is made
    of, arriving through a different door.  Measured on production 2026-08-22:
    **59 of 66 linked purchases, ``$4,173.07``**, one innocuous save each.
    Found by two independent adversarial reviews.

    **It is not a confidence ranking.**  The members are separated by
    PROVENANCE and not by strength (:class:`app.enums.SettledDayBasisEnum`), so
    "a stronger basis wins" would be a rule the enum does not support.  What
    this says is narrower and true: a day that did not move carries no new
    evidence, so whatever evidence the row already recorded still stands.  A day
    that DID move is a fresh assertion by the person who typed it, and
    ``entered`` is exactly what that is.

    **A door with real EVIDENCE does not come through here.**  The statement
    matcher confirms a day it has a bank line for and states ``observed``
    directly (``statement_match._moving._apply_day``), which is how an
    ``asserted`` bound the bank agrees with is raised rather than frozen.  The
    difference is not the day, it is that one caller read a document and the
    other re-posted a form.

    Args:
        submitted_day: The civil day the form submitted.  Never ``None`` -- a
            submission with no day is not a statement about one, and each door
            answers that case before it gets here.
        recorded: What the row already records
            (:func:`recorded_settle_day`), or ``None`` when it records no day.

    Returns:
        *recorded* unchanged when *submitted_day* is an echo of it; otherwise a
        new :class:`SettleDay` on the ``entered`` basis.
    """
    if recorded is not None and recorded.day == submitted_day:
        return recorded
    return SettleDay(day=submitted_day, basis=SettledDayBasisEnum.ENTERED)


def settle_day_from_columns(
    settled_on: "date | None", settled_day_basis_id: "int | None",
) -> Optional[SettleDay]:
    """Return the :class:`SettleDay` a stored PAIR of values means.

    **The ONE decode, over VALUES rather than over a row.**  It had a second
    caller holding the pair as values -- the transfer PATCH, which read the
    pair off the income shadow in ONE query because a ``Transfer`` carries
    neither column, and two property reads could straddle two rows and hand
    this a half-pair (adversarial review 2026-08-22).  Plan step
    ``balance:X-bi-6-4c-3`` gave each side its own day, read off the side's
    own movement, which is a row (:func:`recorded_settle_day`); the values
    shape stays because it is where the decode and its refusals live, and
    three modules cite it as the pattern for a caller holding values.

    Args:
        settled_on: The stored day, or ``None``.
        settled_day_basis_id: The stored ``ref.settled_day_bases`` id, or
            ``None``.

    Returns:
        The :class:`SettleDay` the pair states, or ``None`` when both are
        ``None``.

    Raises:
        KeyError: When *settled_day_basis_id* names no
            :class:`~app.enums.SettledDayBasisEnum` member.  Unreachable through
            the foreign key, which admits only the seeded rows; it is how a
            member ADDED without this map being extended fails loudly rather
            than silently reading as one of the three that exist.
        ValueError: When one of the two is ``None`` and the other is not.  Both
            halves are refused by ``ck_transaction_entries_settle_day_basis_pairing``,
            so reaching either means something wrote around every door -- and
            answering ``None`` for the first would hand a caller a row it could
            not classify while claiming it had no day at all.
    """
    if settled_on is None and settled_day_basis_id is None:
        return None
    if settled_on is None or settled_day_basis_id is None:
        raise ValueError(
            f"A settle day and its basis are one fact: settled_on="
            f"{settled_on!r} beside settled_day_basis_id="
            f"{settled_day_basis_id!r} is a half-written pair that "
            "ck_transaction_entries_settle_day_basis_pairing makes "
            "unstorable. Something wrote around app.services.money_writer."
        )
    member = {
        ref_cache.settled_day_basis_id(basis): basis
        for basis in SettledDayBasisEnum
    }[settled_day_basis_id]
    return SettleDay(day=settled_on, basis=member)


def settle_day_of(bank_day: MovedOn | None) -> "SettleDay | None":
    """Return the day the reader says the bank took money, as a door states one.

    For a door that carries a recorded day forward, or compares one with what a form
    posted: the reader answers in :class:`~app.utils.kinds_of_day.MovedOn`, which no
    typed balance's day compares with, and a door states a :class:`SettleDay`.

    Args:
        bank_day: The side's own day (``money_moved.Side.bank_day``), or ``None``.

    Returns:
        The same day, known the same way.
    """
    return None if bank_day is None else SettleDay(bank_day.civil, bank_day.basis)


def recorded_settle_day(row: TransactionEntry) -> Optional[SettleDay]:
    """Return the settle day *row* records, or ``None`` when it carries none.

    **The day its bank line posted, while one is matched to it** (step#7250:
    ``TransactionEntry.line_day``), which is the bank's own word and so ``observed``;
    else the day somebody put down, off the two columns.  The one place the two are
    chosen between.

    Its callers are the ones that must carry a row's day forward without inventing
    either term: the transfer writer, which reads each side's current day and
    borrows a sibling's for a side with no evidence
    (``transfer_service._status``, ruling **R-BAL142**); the statement matcher's
    candidate construction, which needs to know whether the day it is about to
    bound a bank line against is a point or an upper bound; and the three form
    doors, which need it to tell a prefill from a retype
    (:func:`submitted_settle_day`) -- the transfer popover's per side, off each
    leg's movement.

    Args:
        row: The payment, purchase or transfer side to read.

    Returns:
        The recorded :class:`SettleDay`, or ``None`` for a row with no settle
        day.

    Raises:
        KeyError: Propagated from :func:`settle_day_from_columns`.
        ValueError: Propagated from :func:`settle_day_from_columns`.
    """
    if row.line_day is not None:
        return SettleDay(day=row.line_day, basis=SettledDayBasisEnum.OBSERVED)
    return settle_day_from_columns(row.settled_on, row.settled_day_basis_id)
