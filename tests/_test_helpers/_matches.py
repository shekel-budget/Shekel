"""Matches written straight to the tables, for the tests of those tables: each is one no act of
the app's makes.  And a count of the matches a read loads, for the tests of what a page costs.
"""

from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from tests._events import bought

from ._calendar import rows_hydrated
from ._templates import create_envelope_txn

#: One import, two bank lines it sighted (plan step ``bank_import:X-f6b-1``:
#: a line is held by its sightings, and the wording is the sighting's) and
#: one match naming BOTH, in the shape ``statement_match._accept.record_match``
#: leaves: the group's EARLIEST line posts before the row that explains it
#: settles.
#:
#: **Raw SQL, and ONE copy of it.**  It lived in three test modules
#: byte-identically until an adversarial test-quality review counted them --
#: and the query has to agree with
#: :data:`app.opening_infrastructure.MATCHED_LINE_DAYS_SQL`'s row set, so
#: three copies were three places for that to drift silently.  That is this
#: arc's own stated root cause, in its own test suite.
#:
#: It is raw because what the cases using it grade IS a database trigger and a
#: raw-SQL reader; a case grading a DOOR should build its match through
#: ``accept_match`` instead -- what the DOOR leaves is not what this
#: builds, and a case grading a door has never seen the row shape a
#: door produces if it uses this.
_A_MATCHED_GROUP = """
    WITH import_row AS (
        INSERT INTO budget.statement_imports
               (account_id, user_id, source_id, file_name, file_digest,
                declared_start, declared_end)
        SELECT :a, :u,
               (SELECT id FROM ref.statement_sources ORDER BY id LIMIT 1),
               'books-boundary-probe.csv', :digest, :early, :late
        RETURNING id
    ), line_rows AS (
        INSERT INTO budget.bank_statement_lines
               (account_id, posted_on, amount, sequence_in_group)
        SELECT :a, day.posted_on, -15.96, 0
          FROM (VALUES (:early), (:late)) AS day(posted_on)
        RETURNING id
    ), sighting_rows AS (
        INSERT INTO budget.statement_line_sightings
               (account_id, line_id, import_id, description)
        SELECT :a, line_rows.id, import_row.id, 'PROBE'
          FROM import_row, line_rows
    )
    INSERT INTO budget.statement_match_members
           (match_id, account_id, bank_statement_line_id)
    SELECT :match, :a, line_rows.id FROM line_rows
"""

#: A match, and the one record it names as taking the rest of its line.
_A_MATCH_OF_ONE_RECORD = """
    WITH match_row AS (
        INSERT INTO budget.statement_matches
               (account_id, user_id, filed_at_import, rest_entry_id)
        SELECT account_id, owner_id, :filed, id
          FROM budget.transaction_entries WHERE id = :record
        RETURNING id, account_id, rest_entry_id
    )
    INSERT INTO budget.statement_match_members
           (match_id, account_id, transaction_entry_id)
    SELECT id, account_id, rest_entry_id FROM match_row
    RETURNING match_id
"""

#: The plan every purchase of :func:`a_match_of_one_purchase` is for.
_MATCHED_SPENDING = "Matched spending"


def a_match_of(record_id, *, filed_at_import=False):
    """A match holding one record, and no bank line yet (not committed).

    Straight into the tables, for the tests of those tables: a match must name one of its own
    records as the one that takes the rest of its line (step#7250), so none is stored empty.

    Args:
        record_id: The purchase's or payment's id, on the match's own account.
        filed_at_import: Whether an import made the match with no press.

    Returns:
        The :class:`~app.models.statement_match.StatementMatch`.
    """
    return db.session.get(StatementMatch, db.session.execute(
        text(_A_MATCH_OF_ONE_RECORD), {"record": record_id, "filed": filed_at_import},
    ).scalar_one())


def a_match_of_one_purchase(seed_user, account=None, *, filed_at_import=False):
    """A match of a new $25.00 purchase (:func:`a_match_of`), for a test that needs no more of it.

    **The purchase has no bank day**, which no door leaves on a matched one, so that no rule
    about the day money moved has anything to say of it.

    Args:
        seed_user: The seeded user bundle.
        account: The account the match and its purchase are on; the seeded checking one by
            default.  The plan the purchase is for is on Checking whichever it is.
        filed_at_import: As :func:`a_match_of` takes it.

    Returns:
        The :class:`~app.models.statement_match.StatementMatch`.
    """
    owner_id = seed_user["user"].id
    # The owner's first paycheck as stored: ``seed_periods`` replaces the bundle's.
    period = db.session.query(PayPeriod).filter_by(
        user_id=owner_id,
    ).order_by(PayPeriod.start_date).first()
    plan = db.session.query(Transaction).filter_by(
        user_id=owner_id, name=_MATCHED_SPENDING,
    ).one_or_none() or create_envelope_txn(
        seed_user, db.session, period, _MATCHED_SPENDING, Decimal("100.00"),
    )
    purchase = bought(plan, Decimal("25.00"), period.start_date, description="Kroger")
    if account is not None:
        # In the table: the door takes no purchase on a loan, whose books a case may be about.
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET account_id = :account WHERE id = :id"
        ), {"account": account.id, "id": purchase.ref})
        db.session.expire_all()
    return a_match_of(purchase.ref, filed_at_import=filed_at_import)


def matches_hydrated():
    """Count the matches LOADED inside this block: :func:`~._calendar.rows_hydrated`."""
    return rows_hydrated(StatementMatch)


def match_two_lines(seed_user, account, early, late):
    """Match two bank lines on *account*, posted *early* and *late*.

    The state plan step **balance:X-f3c-2b-2b**'s matched-line bound is about:
    a group whose earliest line posts strictly before the row explaining it
    settles, which is every multi-day match.

    **What it matches them to is a purchase with no bank day**
    (:func:`a_match_of_one_purchase`), which no door leaves.  With a dated
    payment in it, the older bound, on the payment's own day, would refuse
    first, and each case here would pass with the line's bound deleted.

    Args:
        seed_user: The seeded user bundle, whose account *account* is.
        account: The :class:`~app.models.account.Account` to match on.
        early: The earlier line's posting day.
        late: The later one's.
    """
    db.session.execute(text(_A_MATCHED_GROUP), {
        "a": account.id,
        "u": seed_user["user"].id,
        "match": a_match_of_one_purchase(seed_user, account).id,
        "digest": f"probe-{account.id}-{early}",
        "early": early,
        "late": late,
    })
    db.session.commit()
