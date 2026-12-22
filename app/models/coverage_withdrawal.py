"""
Shekel Budget App -- A day an import no longer covers (budget schema)

One table, one subject (step#1241, **ruling#5438**): one import's claim to cover
one day of its window, withdrawn because a line it showed on that day was
removed on its own (``statement_import._line_removal.remove_line``).

**Why removing a line has to break coverage.**  An import's window says every
line the bank posted on each of its days is recorded, and the bank's balance is
walked only across days some window covers
(``statement_import._balance.covered_runs``).  Removing one line leaves every
import that showed it standing, and each one's window went on saying the day
was fully described without the line.  Measured on ``card/1241`` at
``91cbfa046`` (the adversarial review's H1): one file places 34.19 on 03-04, a
second shows 03-05 -10.00 and 03-06 -5.00 and places 19.19 on 03-06; removing
the 03-05 line read 34.19 on 03-05 and 29.19 on 03-06, where the bank says
19.19.  Withdrawing more placed balances cannot close that, because a balance
whose file states its own day is never withdrawn (**ruling#5117**): the
coverage itself has to break.  Deleting the import breaks it by taking the
whole window; a row here breaks it for the one day, and the import stands.

**Per import, never per day** (ruling#5438, which chose this over withdrawing
the day from every import): a row names only an import that SHOWED the
removed line.  One whose window holds the day without showing the line still
covers it, because what it said about that day is its own evidence -- the rule
a deleted import already follows, each file counting only for what it showed.

**Until a file covering the day is imported.**  Nothing deletes a row but its
import's deletion (``fk_coverage_withdrawals_import_account``, CASCADE), which
takes the window the row narrowed.  An import recorded later covers the day
again by its own window, so the row stays and the day is covered while that
import stands.
"""

from sqlalchemy import and_

from app.extensions import db
from app.models.statement_import import StatementImport


class CoverageWithdrawal(db.Model):
    """One day one import no longer covers.

    Columns:
        account_id   -- the import's account, held equal to it by
                        ``fk_coverage_withdrawals_import_account``: a co-located
                        key rather than a copy a writer maintains, the
                        construction ``statement_line_sightings.account_id``
                        takes.
        import_id    -- the :class:`~app.models.statement_import.StatementImport`
                        whose window no longer covers the day.
        uncovered_on -- that day.  Always inside the import's window: it is the
                        day of a line the import showed, and the import door
                        refuses a file with a line outside the window it
                        declares (``statement_import._integrity``).

    **No direct key to ``budget.accounts``**, deliberately: the composite key
    reaches it through the import, which is the idiom
    :class:`~app.models.line_source_id.LineSourceId` states for its own, and a
    second single-column key would be a second path to one fact.

    **No relationship to the import**, deliberately: the one reader joins it in
    a query (``statement_import._coverage.coverage_by_import``) through
    :meth:`of_its_import`, and the one writer names the import by id.
    """

    __tablename__ = "coverage_withdrawals"
    __table_args__ = (
        # One withdrawal per import and day.  Two lines one import showed on
        # one day can each be removed, and the second removal's write is then
        # a no-op against this key (``ON CONFLICT DO NOTHING``) rather than a
        # second row saying the same thing.  It is also the index the coverage
        # read joins on and the import's CASCADE looks rows up by.
        db.UniqueConstraint(
            "import_id", "uncovered_on",
            name="uq_coverage_withdrawals_import_day",
        ),
        # This withdrawal's account IS its import's, keyed onto
        # ``uq_statement_imports_id_account``.  CASCADE: an import that goes
        # takes its whole window, so a withdrawal from it has nothing left to
        # narrow.
        db.ForeignKeyConstraint(
            ["import_id", "account_id"],
            ["budget.statement_imports.id",
             "budget.statement_imports.account_id"],
            name="fk_coverage_withdrawals_import_account",
            ondelete="CASCADE",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    # No direct single-column key: the composite above reaches the account
    # through the import and holds the two equal.
    account_id = db.Column(db.Integer, nullable=False)
    import_id = db.Column(db.Integer, nullable=False)
    uncovered_on = db.Column(db.Date, nullable=False)

    @classmethod
    def of_its_import(cls):
        """Return the join clause onto the withdrawal's import, both key columns.

        The composite join spelled once, so the account equality travels in
        the join rather than being remembered by the reader -- the rule
        :meth:`~app.models.statement_import.StatementLineSighting.of_its_import`
        states for a sighting.

        Returns:
            The ``AND`` of the two column equalities.
        """
        return and_(
            cls.import_id == StatementImport.id,
            cls.account_id == StatementImport.account_id,
        )

    def __repr__(self):
        return (
            f"<CoverageWithdrawal import={self.import_id} "
            f"day={self.uncovered_on}>"
        )
