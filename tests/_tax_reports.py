"""The Taxes tab's report as a test asks for it: an owner's, for a year, read on a day."""

from app.services.balance_at import BalanceContext
from app.services.tax_report_service import compute_tax_report


def report_on(user_id, year, today):
    """Return *user_id*'s report for tax year *year*, on a read pass of its own at *today*."""
    return compute_tax_report(BalanceContext.build(user_id, as_of=today), year)
