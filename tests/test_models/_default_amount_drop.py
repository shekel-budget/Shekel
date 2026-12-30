"""Revision ``4d4eb9cd3850``'s first step down, for a case of an OLDER revision.

Plan step ``balance:X-bp`` (card step#1045) dropped ``default_amount`` from
``budget.transaction_templates`` and ``budget.transfer_templates``.  An older
revision's shipped SQL names that column -- ``a9d3c15e7f42``'s backfill reads
it -- so a test driving it at head meets ``UndefinedColumn`` where it used to
find the schema it expected.  The helper runs the X-bp revision's OWN
statements rather than DDL of its own (the reason
``tests._test_helpers.restore_rule_due_day_column`` gives), and does not put
the database at any particular revision: it is head's schema with the column
back.  It does not come back up; each case has a database of its own.
"""
from tests._test_helpers import (
    load_migration_module,
    number_an_older_writers_rows,
    run_migration_callable,
)

_XBP_REVISION_FILE = "4d4eb9cd3850_a_definitions_price_is_its_series_alone.py"


def readd_the_default_amount_columns(db_session):
    """Run only the first step of revision ``4d4eb9cd3850``'s downgrade.

    Both columns back, NULLABLE and EMPTY, with no restore and no CHECK: what
    ``a9d3c15e7f42``'s backfill needs, whose input is a definition with NO
    series and a stated copy (the series is what the backfill builds, and the
    whole downgrade's restore reads it).  The case states each copy itself.
    An ORM insert after it leaves the column ``NULL``, so it may run before
    the case's fixtures.

    Args:
        db_session: The test ``db.session``, in the scope that holds the
            template tables' locks.
    """
    number_an_older_writers_rows(db_session)
    run_migration_callable(
        load_migration_module(_XBP_REVISION_FILE).readd_columns, db_session,
    )
