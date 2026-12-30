"""Where a figure comes from: an amount's owner, a statement's source, a day's basis, evidence.

Split out of the flat ``app/enums.py`` at plan step **credit_card:CC-6** (see
:mod:`app.enums` for why), a pure move of every class below and of the
evidence ladder beside the last.
"""

import enum


class AmountSourceEnum(enum.Enum):
    """WHICH RELATION states a row's amount, when the row does not state it itself.

    Ruling **R-FI**'s discriminator (plan step **X-au-c1**): a row's amount is
    either its OWN -- a human authored the figure, or the money moved -- or it
    is DERIVED, and a derived amount is not stored at all.  A row that owns its
    amount carries ``amount_source_id IS NULL`` and a figure; a derived row
    names one of these and carries no figure.  The pairing is the CHECK
    ``ck_transactions_amount_ownership`` / ``ck_transfers_amount_ownership``, so
    a stale derived figure is unrepresentable rather than merely unlikely.

        template -- the recurring DEFINITION that generated this row states
                    its price: ``Transaction.template_id`` ->
                    ``budget.transaction_templates``, or
                    ``Transfer.transfer_template_id`` ->
                    ``budget.transfer_templates``.

    ``parent_transfer`` named a transfer SHADOW's parent, the shadow worth
    what its transfer was (the TRANSFER amount rule); plan step ``balance:X-bi-6-4d-2``
    deleted the shadows, and ``balance:X-bi-6-5`` the member, its reference
    row and the rule (migration ``c956c1d83108``).

    **These name the RELATION that prices the row, not the RULE that computes
    the figure, and the difference is a developer ruling (2026-08-12) amending
    R-FI's own enumeration.**  R-FI listed five values naming the five
    producers -- own / salary / template / loan payment / transfer -- and two of
    those are refinements a DEFINITION carries, not facts about a row: a
    template is salary-linked when an active
    :class:`~app.models.salary_profile.SalaryProfile` names it
    (``template_amount_service.is_salary_linked_template``), and a transfer
    template is a loan payment when it holds a
    :class:`~app.models.loan_payment_settings.LoanPaymentSettings` row
    (``recurring_transfer_query.loan_payment_config``).  Storing the refinement on
    every generated row copies a definition-level fact onto each of its
    instances, and two LIVE routes then falsify the copy:

    * ``routes/loan/payment_transfer.py`` ``track_payment`` -- the loan
      dashboard's one-click "auto-track the contract" sets
      ``derive_from_loan = True``.  A legacy manual payment has no settings row,
      so its shadows would have been stamped with the plain-transfer rule; after
      the flip the definition's price series is dormant
      (``template_amount_service.owns_its_amount`` is False) and every stamped
      shadow becomes unpriceable.
    * ``routes/salary/profiles.py`` ``delete_profile`` -- archiving a profile is
      the moment a template stops being salary-linked and starts owning its own
      amount, which X-au-a already handles by stating a price through the write
      door in the same unit of work (58 production rows).  Rows stamped with the
      salary rule would keep naming a producer that no longer answers.

    Both are repairable only by a writer that rewrites every affected row -- a
    second maintainer of a derived value, which is the shape this arc exists to
    delete.  Naming the relation instead leaves the refinement where it is a
    fact: the row says *my definition prices me*, and the definition says how.
    ``credit_card:CC4b``'s card payment needs no new value here -- it prices
    through its transfer template's satellite, the same shape as a loan payment
    -- and neither does a card's cash back or its interest, which are worked out
    and are no row (step#1247's Decision, which answers finding#1436).

    Application code resolves these via ``ref_cache.amount_source_id`` and
    compares against the integer ID -- never the string ``name`` -- matching the
    project-wide ``ref-table: IDs for logic, strings for display only``
    invariant.  The OWN state is deliberately NOT a member: it is the ABSENCE of
    a source, which is what lets the ownership CHECK be written as
    ``(amount_source_id IS NULL) = (estimated_amount IS NOT NULL)`` -- a
    constraint over two NULL-nesses, with no ref-table id literal frozen into
    the schema.
    """

    TEMPLATE = "template"


class StatementSourceEnum(enum.Enum):
    """WHERE a recorded statement line came from -- ruling **R-FP**'s adapter.

    A statement importer is a SOURCE ADAPTER over one normalized line shape
    (plan step ``bank_import:X-f6a``), so matching, review and fact-writing stay
    source-independent: a new way for a statement to arrive is a new member here
    and a new parser, never a second path through the importer.

        secu_checking_csv    -- State Employees' Credit Union's own
                                transaction export, as CSV.
        capital_one_card_ofx -- the Capital One credit card's transaction
                                download, as OFX (**ruling#5045**).

    **A member names a FORMAT at an INSTITUTION, not an institution**, because
    one bank publishes one statement several ways and the ways do not carry the
    same facts.  Measured on the developer's own exports 2026-08-16: SECU's OFX
    -- and its QFX and QBO twins, which are the same statement content plus two
    Intuit routing tags -- carries a ``FITID`` and truncates the description to
    the OFX ``NAME`` limit, 326 of 361 lines landing at exactly 32 characters;
    the CSV carries the merchant, the bank's own category and a per-line running
    balance, and carries no ``FITID`` at all.  The CSV description STARTS WITH
    the OFX name on 306 of 306 shared lines, so the two really are one statement
    with one of them cut short.

    **Losing ``FITID`` costs nothing, and that is measured rather than
    assumed.**  A line's identity is
    ``(account, posted_on, amount, sequence within that group)``
    (``uq_bank_statement_lines_identity``), which every source
    can compute including one carrying no id of its own.  Compared across two
    SECU exports twelve days apart, that key reproduced the ``FITID`` key
    exactly: 0 keys present in only one export, 0 lines whose ``FITID``
    disagreed, over 342 shared lines.  So an external id is stored as a
    CORROBORATING fact (``budget.line_source_ids``) rather than as the
    thing identity rests on, and the importer has ONE identity rule instead of
    one per format -- which is what lets a second source join
    without re-opening the question.

    Application code resolves these via ``ref_cache.statement_source_id`` and
    compares against the integer ID -- never the string ``name`` -- matching the
    project-wide ``ref-table: IDs for logic, strings for display only``
    invariant.
    """

    SECU_CHECKING_CSV = "secu_checking_csv"
    CAPITAL_ONE_CARD_OFX = "capital_one_card_ofx"


class SettledDayBasisEnum(enum.Enum):
    """HOW the day money reached or left an account is known (plan step **X-az**).

    A word for a reader, stored nowhere (step#7254): which of these a day is follows from what
    gave it, a bank line, a typed balance or the owner (:mod:`app.services.money_moved`).

        observed  -- a bank statement showed the money posting on this day.  It is a POINT.
        asserted  -- the owner said a BALANCE typed for this day had the money, so it moved on
                     or before it: an UPPER BOUND, and the true day may be days earlier.  A
                     purchase ticked on a CARD's list is known the same way and reads the day
                     it was made instead (task#2958), which is no posting day: the money
                     posted between the two.
        entered   -- the owner's own word: they typed the day, or it is the day they marked a
                     plain row paid.  A POINT.

    **A day nobody gave has no member** (step#7250).  One side of a TRANSFER often has none: it
    is worked out as the money is read (``money_moved._worked_out``), and ``None`` stands where
    a member would.

    **It exists because the difference decides a WINDOW** (finding **N-332**).
    ``statement_match._subjects.CandidateRow.expected_window`` pins a purchase to a point, and
    looks for one known by a bound anywhere from the day it was made to that bound.  Reading
    the bound as an observation had cost 50 duplicate purchases before ``f633d46a``.
    """

    OBSERVED = "observed"
    ASSERTED = "asserted"
    ENTERED = "entered"


class StatementBalanceEvidenceEnum(enum.Enum):
    """How firmly a balance a bank statement stated is held.

    A statement states a balance (``Balance as of 08/22/2026,2459.600000``) and
    a list of lines.  What the app needs from it is an ANCHOR -- the account
    held this much at the end of this day -- and what this says is how much
    that anchor can be trusted:

        file_chain     -- the file states a balance beside EVERY line, so it
                          proves itself and needs nothing outside.  The only
                          level that rests on this file alone.
        corroborated   -- another statement agrees with it to the cent once the
                          lines between their two days are counted, and either
                          that one proves itself or at least one line lies
                          between them.
        uncorroborated -- nothing confirms it.  The figure is taken at face
                          value, which is what a FIRST import is.

    **It is worked out from the balances that stand, each time it is asked**
    (**ruling#5086**), by :mod:`app.services.statement_import._evidence`, which
    holds the rule and its reasons.  So it changes with them in both
    directions: a first import becomes corroborated when a second statement
    agrees with it, and stops being so when that one is deleted.

    **A day worked out is not a balance confirmed.**  An anchor's day is often
    SOLVED rather than stated -- ``stated - sum(lines up to d) == opening``
    picks the day out of the file's own lines -- and that says which day the
    figure is for, not that anything else agrees with it.  The two are asked
    separately.

    **The partition is over EVIDENCE, which is what makes it exhaustive.**  A
    figure is evidenced by its own file, by other files, or by nothing; there
    is no fourth kind, so every statement's balance lands in exactly one
    member.  An owner's typed balance is none of them: no statement stated it.

    **There is deliberately no member meaning "this file states no balance"**,
    for the reason :class:`SettledDayBasisEnum` has none meaning *not settled*:
    that is the ABSENCE of a member rather than one of them.  An import whose
    figure was placed on no day owns no level row, so it carries no evidence
    at all rather than a member saying so.

    **It has no ``ref`` table**, unlike its three siblings here, because
    nothing stores it (**ruling#5086**).
    """

    FILE_CHAIN = "file_chain"
    CORROBORATED = "corroborated"
    UNCORROBORATED = "uncorroborated"

    @property
    def strength(self) -> int:
        """Return where this member sits on the evidence ladder, 0 the weakest.

        **Declared once, here, because the ORDER is the meaning.**  A caller
        that compared members by writing its own mapping would be a second
        statement of the ladder, and the two would drift.  Its reader is
        :func:`app.services.statement_import._balance.walk_rank`, which picks the
        balance a run of recorded days is walked from.
        """
        return _EVIDENCE_STRENGTH[self]


#: The evidence ladder, weakest first.  A module-level map rather than a body
#: inside :attr:`StatementBalanceEvidenceEnum.strength` so the ORDER is
#: readable as a list at a glance, which is what a ladder is.
_EVIDENCE_STRENGTH = {
    StatementBalanceEvidenceEnum.UNCORROBORATED: 0,
    StatementBalanceEvidenceEnum.CORROBORATED: 1,
    StatementBalanceEvidenceEnum.FILE_CHAIN: 2,
}
