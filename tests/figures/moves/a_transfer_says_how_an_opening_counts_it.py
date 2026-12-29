"""step#7251: a transfer's page says how it counts against what an account was opened with.

By **ruling#7411** and this step's Decision that a paid transfer says so though nobody was asked,
the page of one planned by the end of the paycheck after the one an account was opened in gains two
amounts for that account, both what it was opened with: in the sentence saying what counts now, and
in the question its Change button opens.  One still to be paid, planned by the day the account was
opened, is asked instead (**ruling#7409**), and says that amount once.

No figure of a balance, a grid cell, a ledger or a report moves.

Not stated here, so a run on a dump holding one fails on that transfer's page:

* one into a credit card, whose own question it asks beside this one;
* one out of an account that holds a debt, or into one, that is no loan;
* a paid one out of a new account whose other side has its own bank line, whose page says the
  line's amount after these;
* an account opened with fewer than two paychecks saved after its day.
"""

from decimal import Decimal

from tests.figures.names import figures_text

#: Each side of a transfer that says or asks it, the account the money leaves first: whether the
#: transfer is paid, and what the account was opened with.  Only an opening its owner stated on a
#: day they also typed that same balance is asked about, and never a side somebody gave a day.
#: A paid transfer has a record a side, and one closed at $0.00 has none and says nothing.
_SAYS_IT = """
SELECT x.id, own.id IS NOT NULL, opened.equity
FROM budget.transfers x
JOIN ref.statuses s ON s.id = x.status_id
JOIN budget.pay_periods filed ON filed.id = x.pay_period_id
JOIN budget.accounts reached ON reached.id = x.to_account_id
JOIN ref.account_types reached_kind ON reached_kind.id = reached.account_type_id
    AND NOT reached_kind.has_revolving_credit
CROSS JOIN LATERAL (
    VALUES (x.from_account_id, FALSE), (x.to_account_id, TRUE)
) side (account_id, arriving)
JOIN budget.accounts a ON a.id = side.account_id
JOIN ref.account_types kind ON kind.id = a.account_type_id AND NOT kind.has_amortization
CROSS JOIN LATERAL (
    SELECT typed.observed_on AS day, typed.anchor_balance AS equity
    FROM (
        SELECT * FROM budget.account_openings
        WHERE account_id = a.id ORDER BY id DESC LIMIT 1
    ) o
    JOIN ref.account_opening_sources source
        ON source.id = o.source_id AND source.name = 'user_declared'
    JOIN budget.account_anchor_history typed ON typed.account_id = a.id
        AND typed.statement_import_id IS NULL
        AND typed.observed_on = budget.account_books_opened_on(a.id)
        AND typed.anchor_balance = coalesce(o.opening_equity, typed.anchor_balance)
    ORDER BY typed.created_at, typed.id LIMIT 1
) opened
LEFT JOIN LATERAL (
    SELECT start_date FROM budget.pay_periods
    WHERE user_id = x.user_id AND start_date > opened.day
    ORDER BY start_date OFFSET 1 LIMIT 1
) second_payday ON TRUE
LEFT JOIN budget.transaction_entries own
    ON (CASE WHEN side.arriving THEN own.income_transfer_id ELSE own.expense_transfer_id END) = x.id
WHERE NOT x.is_deleted
    AND CASE
        WHEN own.id IS NULL THEN s.name = 'Projected'
            AND coalesce(x.due_date, filed.start_date) <= opened.day
        ELSE own.settled_on IS NULL
            AND coalesce(x.due_date, filed.start_date) < second_payday.start_date
            AND NOT EXISTS (
                SELECT FROM budget.statement_match_members its
                WHERE its.transaction_entry_id = own.id
            )
    END
ORDER BY x.id, side.arriving
"""


def expected(figures, records):
    """Return *figures* with what each account was opened with on the pages that now say it."""
    becomes = dict(figures)
    for transfer, is_paid, opened_with in records.execute(_SAYS_IT):
        name = f"page/transfers/transfer-{transfer}/full-edit"
        says = [Decimal(amount) for amount in becomes[name].split(", ")]
        # A paid one's planned amount ends its page, below the days; an unpaid one's is asked last.
        planned = [says.pop()] if is_paid else []
        becomes[name] = figures_text(
            [*says, *[opened_with] * (2 if is_paid else 1), *planned])
    return becomes
