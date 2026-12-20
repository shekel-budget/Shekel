"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_match/test_filing.py``, moved verbatim by ``tools/split``.
"""

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.statement_match import file_new_swipes

from tests.test_services.test_statement_match._builders import a_bank_line, a_scope, a_transaction


MERCHANT = "Food Lion"


def _groceries(seed_user, *, name="Groceries", amount="500.00", **kwargs):
    """Stage the recurring envelope a template rule files into."""
    return a_transaction(
        seed_user, name=name, amount=amount, is_envelope=True, **kwargs,
    )


def _swipe(seed_user, statement, *, amount="-10.89", merchant=MERCHANT, **kw):
    """Stage one recorded card swipe under *statement*."""
    return a_bank_line(
        seed_user, statement, amount=amount, merchant=merchant,
        description=f"POINT OF SALE DEBIT L340 ({merchant})", **kw,
    )


def _file(seed_user, statement):
    """Run the filing door for *statement*, exactly as the import route does."""
    return file_new_swipes(a_scope(seed_user), statement.id)


def _balance_on(seed_user, day):
    """Return the checking account's balance as of *day*."""
    return balance_at.balance_at(
        seed_user["account"],
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _purchases_in(envelope):
    """Return the purchases filed under *envelope*, oldest id first."""
    return (
        db.session.query(TransactionEntry)
        .filter(TransactionEntry.transaction_id == envelope.id)
        .order_by(TransactionEntry.id)
        .all()
    )


def _story(filing):
    """Return the whole outcome, so a failed count says WHY rather than what.

    A bare ``filed_count == 1`` failing prints ``0 != 1`` and names nothing;
    this puts the refusals and the withheld reasons in the same assertion, so
    a case that breaks reports the sentence the door gave.
    """
    return {
        "filed": filing.filed_count,
        "withheld": [item.reason for item in filing.withheld],
        "refused": [item.reason for item in filing.outcome.refused],
    }
