"""One bank line that is several bills together."""

from app.services.balance_at import BalanceContext
from app.services.statement_match import ReviewScope, RowKind, accept_match
from tests._ledger_rows import a_transaction
from tests._match_submission import a_submission
from tests._statement_rows import a_bank_line, an_import


def bills_on_one_line(seed_user, amount, count, *, difference=None, lands_on=None):
    """Match one bank line to *count* new $100.00 bills.

    Args:
        seed_user: The seeded user bundle.
        amount: What the line says, signed.
        count: How many bills.
        difference: What the line says less what the bills come to, where they differ.
        lands_on: Which bill takes *difference*, counted from 0; ``None`` for none of them.

    Returns:
        ``(line, bills)``, the bills oldest first.
    """
    line = a_bank_line(seed_user, an_import(seed_user), amount=amount)
    bills = [
        a_transaction(seed_user, name=f"Bill {n}", amount="100.00", template=False)
        for n in range(count)
    ]
    scope = ReviewScope.build(
        BalanceContext.build(seed_user["user"].id), seed_user["account"].id,
    )
    accept_match(a_submission(
        scope, line=line, transactions=bills,
        residual=difference,
        attributed=None if lands_on is None else (RowKind.TRANSACTION, bills[lands_on]),
    ), scope, filed_at_import=False)
    return line, bills
