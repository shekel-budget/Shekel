"""step#6682: an unpaid card payment planned for the next paycheck asks about the balances typed.

**Ruling#7164.**  A payment may be sent before the day it is planned for, so its popup asks
whether the card's last typed balance already has it as soon as another amount is typed over it.
Until now it asked only of a payment planned by that balance's day.  Now it asks of one planned by
the end of the paycheck after the balance's (**ruling#7165** says how far ahead).  The question is
drawn beside the amount box, so each such payment's page says the card's balance, and then the last
one typed for the account that pays it, which a Yes goes on to ask about.

No figure of a balance, a grid cell, a ledger or a report moves.

Not stated here, so a run on a dump holding one fails:

* an unpaid payment planned that way on the paying account's list of what the bank has not taken,
  which asks the same: a balance typed for checking since the payment's own day, and none for the
  card;
* a balance typed for a card with fewer than two paychecks saved after its day.
"""

from decimal import Decimal

from tests.figures.names import figures_text

#: Each unpaid payment into a card planned after the day of the card's last typed balance and
#: before the second payday after it, with that balance as the card holds it, and the paying
#: account's last typed balance.  Neither is typed for the day its account's records start.  A
#: balance a bank's statement states names its import, and no question is about it.
_PLANNED_NEXT = """
SELECT x.id, typed.anchor_balance, paying.anchor_balance
FROM budget.transfers x
JOIN ref.statuses s ON s.id = x.status_id AND s.name = 'Projected'
JOIN budget.pay_periods filed ON filed.id = x.pay_period_id
JOIN budget.accounts card ON card.id = x.to_account_id
JOIN ref.account_types kind ON kind.id = card.account_type_id AND kind.has_revolving_credit
CROSS JOIN LATERAL (
    SELECT observed_on, anchor_balance FROM budget.account_anchor_history
    WHERE account_id = card.id AND statement_import_id IS NULL
    ORDER BY observed_on DESC, created_at DESC, id DESC LIMIT 1
) typed
CROSS JOIN LATERAL (
    SELECT start_date FROM budget.pay_periods
    WHERE user_id = x.user_id AND start_date > typed.observed_on
    ORDER BY start_date OFFSET 1 LIMIT 1
) second_payday
LEFT JOIN LATERAL (
    SELECT observed_on, anchor_balance FROM budget.account_anchor_history
    WHERE account_id = x.from_account_id AND statement_import_id IS NULL
    ORDER BY observed_on DESC, created_at DESC, id DESC LIMIT 1
) paying ON paying.observed_on > budget.account_books_opened_on(x.from_account_id)
WHERE NOT x.is_deleted
    AND typed.observed_on > budget.account_books_opened_on(card.id)
    AND coalesce(x.due_date, filed.start_date) > typed.observed_on
    AND coalesce(x.due_date, filed.start_date) < second_payday.start_date
"""


def expected(figures, records):
    """Return *figures* with both balances on the page of each payment that asks about them now."""
    becomes = dict(figures)
    for transfer, held, paid_from in records.execute(_PLANNED_NEXT):
        name = f"page/transfers/transfer-{transfer}/full-edit"
        # An unpaid payment's page says it and then its amount box, and the question follows.
        payment, box = (Decimal(amount) for amount in figures[name].split(", "))
        asks = [-held] if paid_from is None else [-held, paid_from]
        becomes[name] = figures_text([payment, box, *asks])
    return becomes
