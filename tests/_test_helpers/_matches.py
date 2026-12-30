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

#: One import and the bank line it sighted, on account ``:a``.
#:
#: Raw because what the cases using it grade IS a table, a database trigger or a raw-SQL reader.
#: A case grading a DOOR builds its match through ``accept_match`` instead
#: (:func:`tests._events.matched`), and has never seen the state a door leaves if it uses this.
_A_LINE = """
    WITH import_row AS (
        INSERT INTO budget.statement_imports
               (account_id, user_id, source_id, file_name, file_digest,
                declared_start, declared_end)
        SELECT :a, :u,
               (SELECT id FROM ref.statement_sources ORDER BY id LIMIT 1),
               'matched-line-probe.csv', md5(random()::text || clock_timestamp()::text),
               :on, :on
        RETURNING id
    ), line_row AS (
        INSERT INTO budget.bank_statement_lines
               (account_id, posted_on, amount, sequence_in_group)
        SELECT :a, :on, :amount, count(*)
          FROM budget.bank_statement_lines
         WHERE account_id = :a AND posted_on = :on AND amount = :amount
        RETURNING id
    )
    INSERT INTO budget.statement_line_sightings (account_id, line_id, import_id, description)
    SELECT :a, line_row.id, import_row.id, 'PROBE' FROM import_row, line_row
    RETURNING line_id
"""

#: A match of line ``:line``, whose amount goes to the one share of the record ``:record``.
_A_MATCH = """
    INSERT INTO budget.statement_matches
           (account_id, user_id, filed_at_import, bank_line_id, rest_share_id, rest_event_id)
    SELECT side.account_id, side.owner_id, :filed, :line, share.id, share.event_id
      FROM budget.financial_event_sides side
      JOIN budget.financial_event_shares share ON share.event_id = side.event_id
     WHERE side.id = :record
    RETURNING id
"""

#: The plan every purchase of :func:`a_match_of_one_purchase` is for.
_MATCHED_SPENDING = "Matched spending"


def a_match_of(record_id, *, on, filed_at_import=False):
    """A new bank line for exactly what one record moved, matched to it (not committed).

    Straight into the tables, for the tests of those tables.

    Args:
        record_id: The purchase's or payment's id, on the match's own account.
        on: The day the line posted.
        filed_at_import: Whether an import made the match with no press.

    Returns:
        The :class:`~app.models.statement_match.StatementMatch`.
    """
    db.session.flush()
    side = db.session.execute(text(
        "SELECT account_id, owner_id, (SELECT coalesce(sum(amount), 0) "
        "FROM budget.financial_event_shares h WHERE h.event_id = side.event_id) AS moved "
        "FROM budget.financial_event_sides side WHERE id = :record"
    ), {"record": record_id}).one()
    line_id = db.session.execute(text(_A_LINE), {
        "a": side.account_id, "u": side.owner_id, "on": on, "amount": -side.moved,
    }).scalar_one()
    match_id = db.session.execute(
        text(_A_MATCH), {"record": record_id, "line": line_id, "filed": filed_at_import},
    ).scalar_one()
    db.session.execute(text(
        "UPDATE budget.financial_event_sides SET match_id = :match WHERE id = :record"
    ), {"match": match_id, "record": record_id})
    db.session.expire_all()
    return db.session.get(StatementMatch, match_id)


def a_match_of_one_purchase(seed_user, account=None, *, on=None, filed_at_import=False):
    """A match of a new $25.00 purchase (:func:`a_match_of`), for a test that needs no more of it.

    **Nobody said when the bank took the purchase**: its line alone says it.

    Args:
        seed_user: The seeded user bundle.
        account: The account the match and its purchase are on; the seeded checking one by
            default.  The plan the purchase is for is on Checking whichever it is.
        on: The day the line posted; the day of the purchase by default.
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
            "UPDATE budget.financial_event_sides SET account_id = :account WHERE id = :id"
        ), {"account": account.id, "id": purchase.ref})
        db.session.expire_all()
    return a_match_of(
        purchase.ref, on=period.start_date if on is None else on,
        filed_at_import=filed_at_import,
    )


def matches_hydrated():
    """Count the matches LOADED inside this block: :func:`~._calendar.rows_hydrated`."""
    return rows_hydrated(StatementMatch)


def match_a_line(seed_user, account, on):
    """Match a bank line on *account*, posted *on*, to a purchase he gave no bank day; commit.

    The state the matched-line bound is about: money whose day only a bank line gives, so no
    day anybody said can refuse first and each case here would fail with the line's bound
    deleted.

    Args:
        seed_user: The seeded user bundle, whose account *account* is.
        account: The :class:`~app.models.account.Account` to match on.
        on: The line's posting day.
    """
    a_match_of_one_purchase(seed_user, account, on=on)
    db.session.commit()
