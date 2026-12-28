"""step#6528: a paid card payment's own page asks about the balances typed for both accounts.

**The step's Decision of 2026-12-24**, "Any paid card payment dated by the card's last balance
shows the question in its popup", under ruling#6698.  Only a payoff made each payday asked until
now.  The question names that balance beside the amount box, so each such payment's page says
what the card owed on that day, once more than it did.

**Under its Yes, ruling#6763**: whether the payment was already out of the last balance typed for
the account that paid it, where that balance could hold it.  The page says that balance too, just
after the card's, on a payoff's page that asked already as well.

No figure of a balance, a grid cell, a ledger or a report moves.

Not stated here, so a run on a dump holding one fails:

* an unpaid payment into a card with an amount of its own, dated by the card's last balance.
  That balance no longer holds it (ruling#6516), so real figures move, and the step's release
  kit names it;
* an unpaid payoff dated by a balance typed for the day the card's records start, which no longer
  asks.
"""

from decimal import Decimal

from tests.figures.names import figures_text

#: Each paid payment into a card that the card counts by the day of its last balance, with that
#: balance as the card holds it, and the paying account's last balance where the payment's own day
#: there leaves open whether that one held it: sent by its day, and no bank's line of a day before.
#: A balance is one the owner typed: a statement's own names its import, and no question is about
#: it.
_BY_THE_LAST_BALANCE = """
SELECT x.id, typed.anchor_balance, paying.anchor_balance
FROM budget.transfers x
JOIN ref.statuses s ON s.id = x.status_id AND s.is_settled
JOIN budget.accounts card ON card.id = x.to_account_id
JOIN ref.account_types kind ON kind.id = card.account_type_id AND kind.has_revolving_credit
JOIN budget.transaction_entries payment
    ON payment.income_transfer_id = x.id AND payment.covers_settlement
CROSS JOIN LATERAL (
    SELECT observed_on, anchor_balance FROM budget.account_anchor_history
    WHERE account_id = card.id AND statement_import_id IS NULL
    ORDER BY observed_on DESC, created_at DESC, id DESC LIMIT 1
) typed
LEFT JOIN budget.transaction_entries sent
    ON sent.expense_transfer_id = x.id AND sent.covers_settlement
LEFT JOIN ref.settled_day_bases known ON known.id = sent.settled_day_basis_id
LEFT JOIN LATERAL (
    SELECT observed_on, anchor_balance FROM budget.account_anchor_history
    WHERE account_id = x.from_account_id AND statement_import_id IS NULL
    ORDER BY observed_on DESC, created_at DESC, id DESC LIMIT 1
) paying
    ON sent.settled_on <= paying.observed_on
    AND NOT (known.name = 'observed' AND sent.settled_on < paying.observed_on)
    AND paying.observed_on > budget.account_books_opened_on(x.from_account_id)
WHERE NOT x.is_deleted AND payment.settled_on <= typed.observed_on
"""


def expected(figures, records):
    """Return *figures* with both balances on the page of each payment that asks about them."""
    becomes = dict(figures)
    for transfer, held, paid_from in records.execute(_BY_THE_LAST_BALANCE):
        name = f"page/transfers/transfer-{transfer}/full-edit"
        said = [Decimal(amount) for amount in figures[name].split(", ")]
        lines, asked = _bank_lines(len(said))
        # After what Undo asks, the payment and its bank lines, and the amount box.
        at = lines + 2
        if not asked:
            said.insert(at, -held)
        if paid_from is not None:
            said.insert(at + 1, paid_from)
        becomes[name] = figures_text(said)
    return becomes


def _bank_lines(amounts):
    """Return how many bank lines a paid transfer's page of *amounts* names, and if it asked
    before.

    The page says the payment and each line, the amount box, each line again and the $0.00 that
    unmatches them, then the plan: 3 amounts with no line, 6 with one, 8 with two.  One that asked
    already says one more: 4, 7 or 9.
    """
    return {
        3: (0, False), 6: (1, False), 8: (2, False),
        4: (0, True), 7: (1, True), 9: (2, True),
    }[amounts]
