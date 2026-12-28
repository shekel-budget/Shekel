"""
Shekel Budget App -- Recurring-definition amount versions (budget schema)

The effective-dated price history of a recurring definition's amount.  A
transaction template and a transfer template each carried ONE stated amount
(``default_amount``), a scalar with no time dimension: when a subscription's
price rose the old figure was overwritten, so the app could not say what the
definition cost last March and a price change retroactively rewrote every
past projection.  :class:`TemplateAmountVersion` is that amount as a dated
SERIES instead, and since plan step X-bp dropped the scalar (rulings R-IY,
R-BAL16) the only place a price is stated -- rule 1 of ruling **R-FI**,
"every financial quantity that varies over time is a dated series resolved
as-of".

**Supersession, not ranges.**  A version is in effect from its
``effective_date`` until the NEXT version of the same series supersedes it,
so there is no ``end_date`` and two versions of one series can never
overlap -- the same model :class:`~app.models.escrow_line.EscrowComponentVersion`
uses for an escrow line, and for the same reason: an overlapping-range state
that has to be checked is a state that can exist, while an unrepresentable one
cannot.

**The date a version is compared against is the ROW's own due date**, not the
pay period that funds it (developer, 2026-08-11), which is the rule ruling D5
already applies to a loan payment's escrow: a bill's price is a fact about the
day the bill is due.  A recurring definition therefore prices a bill due
2026-09-12 at the version in effect on 2026-09-12, even when the paycheck
funding it runs past a later version's date.

**The first price has no date, and every dated version is a change somebody
stated** (step#5313).  The first price is in effect on every day before the
first change, so a definition is priced on every day: it generates rows into
historical pay periods as readily as into future ones.  Until then it carried a
date nobody had stated, the day the item was made or its row was due, and the
series held flat before it; a price stated from an earlier day then lost to that
date on every row due from it.  See
:func:`app.services.template_amount_service.amount_as_of`.

**A definition can hold several series, one for each rhythm it has had** (step#5216's
task#6205).  A price belongs to one schedule: $1,200.00 a month is not $1,200.00 a
paycheck.  A change of how often a bill repeats leaves the old schedule's unpaid bill due
(**ruling#5684**) and starts the new schedule after it, and the two can fall on
interleaved dates, so no date says which price a bill has.  ``series_number`` says it, on
each price here and on each row a definition placed (``Transaction.series_number``,
``Transfer.series_number``).  The definition's CURRENT series is the highest number among
its prices, worked out and never stored
(:func:`app.services.template_amount_service.current_series`).

**Which definitions have a series, and which must not.**  A version records an
amount somebody STATED.  A template whose amount is DERIVED gets no series at
all, because building a price history over a derived quantity manufactures a
history nobody ever stated: a salary-linked transaction template (the paycheck
calculator prices each row) and a derive-mode loan-payment transfer template
(amount rule 4 computes its P&I plus escrow from the loan) are both excluded.
:func:`app.services.template_amount_service.owns_its_amount` is the single
predicate, and that module holds every write door.

**This table PRICES every generated transaction row, as of plan step
X-au-e.**  It was additive at X-au-a -- ``default_amount`` was authoritative
and nothing read this table -- then X-au-b built the resolver over it, and
X-au-e cut generated rows onto it: such a row stores no figure and is worth
what its own series here states on its own due date (amount rule 3,
``template_amount_service.amount_as_of``).  **Two consequences a reader needs.**
A definition with NO version here generates rows nothing can price, which is
why every create door calls ``open_series`` and why
the cutover migration refuses rather than declaring such a row.  And taking a
version out of a series re-prices every row it answered, unless the version
before it states the same amount: the write doors drop those
(``template_amount_service._keep_only_changes``).  One door removes others, from a
series its own save has just opened, which no saved row reads yet: the changes stated for
the old schedule, where the new one's amount is stated
(``template_amount_service.state_an_edits_amount``).

A generated TRANSFER still stores its own amount; plan step X-au-f is what puts
that half onto this table too.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt, UpdatedAt


class TemplateAmountVersion(db.Model):
    """One effective-dated version of a recurring definition's stated amount.

    A child of EXACTLY ONE of :class:`~app.models.transaction_template.TransactionTemplate`
    or :class:`~app.models.transfer_template.TransferTemplate`, through an
    exclusive arc of two nullable typed foreign keys with a CHECK that exactly
    one is set (developer, 2026-08-11).  One table rather than two: the two
    template kinds are parallel by construction, so a version table per kind
    would duplicate the model, the resolver, the write door and their tests --
    the duplication this codebase already carries several one-sided
    ``duplicate-code`` disables for.  The arc is EXACTLY-one rather than
    at-most-one (which is what ruling R-DY chose for ``journal_entries``): a
    version with no owner is not a state this table has, because an amount
    nobody stated for anything is not an amount.

    ``uq_template_amount_versions_transaction_effective`` and its transfer twin
    are PARTIAL unique indexes -- at most one version per template, series and date,
    so a same-day correction edits that row rather than appending a second, and
    ``NULLS NOT DISTINCT``, so at most one with no date, a series' first price -- and
    each doubles as the index a definition's versions are loaded by
    (``WHERE <fk> = ?``).  The as-of answer is worked out over the loaded
    versions (``template_amount_service.amount_as_of``), never in SQL: a
    comparison on ``effective_date`` skips the first price, whose date is NULL.
    Partial rather than plain: half this table's rows carry ``NULL`` in either
    key, and an index over those NULLs answers no query.

    The two amount CHECKs mirror the owning tables' own rules rather than
    restating a looser one: ``ck_transaction_templates_nonneg_amount`` allows
    zero, ``ck_transfer_templates_positive_amount`` does not, so a transfer
    version is pinned strictly positive and a transaction version merely
    non-negative.  Stating it here as well as there is what stops a version
    from carrying a figure its own template could not.
    """

    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __tablename__ = "template_amount_versions"
    __table_args__ = (
        # The exclusive arc: exactly one owner.  ``<>`` on two NULL tests is
        # XOR, so both-set and neither-set are equally refused.
        db.CheckConstraint(
            "(transaction_template_id IS NULL) <> (transfer_template_id IS NULL)",
            name="ck_template_amount_versions_one_owner",
        ),
        # A stated amount is never negative (the transaction template's own
        # floor); the storage-tier guard for raw-SQL writers.
        db.CheckConstraint(
            "amount >= 0",
            name="ck_template_amount_versions_nonneg_amount",
        ),
        # ...and a TRANSFER's is strictly positive, matching
        # ``ck_transfer_templates_positive_amount``: a transfer of $0.00 moves
        # no money and would produce two shadow legs that net to zero.
        db.CheckConstraint(
            "transfer_template_id IS NULL OR amount > 0",
            name="ck_template_amount_versions_transfer_positive_amount",
        ),
        # The window a stated date may fall in, mirroring the schema bound
        # (``schemas/validation/_helpers.EFFECTIVE_DATE_MIN`` / ``_MAX``) at the
        # storage tier.  An HTML date input accepts a four-digit-year typo, and
        # a stray ``0202`` would be a change in effect on every day the app
        # prices, with the first price behind it answering none.  A first price
        # has no date, and a NULL passes this check.
        db.CheckConstraint(
            "effective_date >= DATE '2000-01-01' "
            "AND effective_date <= DATE '2100-12-31'",
            name="ck_template_amount_versions_effective_date_range",
        ),
        # The first series is number 1
        # (``template_amount_service.FIRST_SERIES``) and each after it the next.
        db.CheckConstraint(
            "series_number >= 1",
            name="ck_template_amount_versions_positive_series_number",
        ),
        # At most one version per template, series and date, and at most one with
        # no date (NULLS NOT DISTINCT), per arm; also the load index.  Partial so
        # the half of the table carrying NULL in one key is not indexed under
        # it.
        db.Index(
            "uq_template_amount_versions_transaction_effective",
            "transaction_template_id", "series_number", "effective_date",
            unique=True,
            postgresql_where=db.text("transaction_template_id IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        ),
        db.Index(
            "uq_template_amount_versions_transfer_effective",
            "transfer_template_id", "series_number", "effective_date",
            unique=True,
            postgresql_where=db.text("transfer_template_id IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    transaction_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transaction_templates.id", ondelete="CASCADE",
            name="fk_template_amount_versions_transaction_template_id",
        ),
        nullable=True,
    )
    transfer_template_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.transfer_templates.id", ondelete="CASCADE",
            name="fk_template_amount_versions_transfer_template_id",
        ),
        nullable=True,
    )
    # Which of the definition's series this price is in (the module docstring).  No
    # default: a writer that forgets it is refused at the flush.
    series_number = db.Column(db.Integer, nullable=False)
    # NULL is the series' FIRST price, which names no day it began: it
    # answers every day before the first dated version, so a date on it would
    # say nothing until a price stated from an earlier day turned that date into
    # a price change nobody stated (step#5313).
    effective_date = db.Column(db.Date, nullable=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)

    # Relationships
    transaction_template = db.relationship(
        "TransactionTemplate", back_populates="amount_versions",
    )
    transfer_template = db.relationship(
        "TransferTemplate", back_populates="amount_versions",
    )

    def __repr__(self):
        owner = (
            f"txn_template_id={self.transaction_template_id}"
            if self.transaction_template_id is not None
            else f"transfer_template_id={self.transfer_template_id}"
        )
        return (
            f"<TemplateAmountVersion id={self.id} {owner} "
            f"series={self.series_number} effective={self.effective_date} amount={self.amount}>"
        )
