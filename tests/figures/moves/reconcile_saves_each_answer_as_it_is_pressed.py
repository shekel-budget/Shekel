"""step#7759: Reconcile is drawn again, so its pages say other amounts, and in another order.

By **ruling#7756** (an answer is saved as it is pressed) and **ruling#7757** (the page as drawn).
On an account whose every bank line has an answer:

1. **The page as it opens** says how far apart the bank and the app are, on the last day both have
   a balance for: how far, where they are apart, then the bank's balance and the app's; the bank's
   alone where they agree; then what is not posted at the bank yet, where there is any.  A card's
   balance is what it owes.  Under that is each line answered since the account's last import, the
   newest answer first: its amount, and once more on its Undo.
2. **"Everything"**, a window, says the same over every line ever answered.
3. **"Skipped"**, a window, says the lines he put aside and no balance.
4. **The five tabs are gone**, and the page opens on neither window, since each says in words
   which lines it lists.

A page the app refuses for an account is refused in each window the same.

**No other figure moves**: an answer goes through the doors it went through, and nothing is
recorded by drawing a page.

Not stated here, so a run on a dump holding one fails on that account's pages: a bank line with no
answer, from his first paycheck on, which says what it could be and each envelope it could go in;
a line already counted in what the account started with, since the page names that amount; and a
name that holds an amount.
"""

from decimal import Decimal

from tests.figures.names import figures_text

#: Each account, and whether it is a card, whose own pages say what it owes.
_ACCOUNTS = """
SELECT a.id, kind.name = 'Credit Card'
FROM budget.accounts a JOIN ref.account_types kind ON kind.id = a.account_type_id
"""
#: Each answered line, the newest answer first: its account, its amount, whether he put it aside,
#: and whether it was answered since the account's last import, which answers some itself.
_ANSWERED = """
SELECT answer.account_id, line.amount, answer.aside, answer.at >= coalesce((
    SELECT max(created_at) FROM budget.statement_imports WHERE account_id = answer.account_id
), answer.at)
FROM (
    SELECT id, account_id, bank_line_id, created_at AS at, false AS aside
    FROM budget.statement_matches
    UNION ALL
    SELECT id, account_id, bank_statement_line_id, created_at, true
    FROM budget.statement_line_skips
) answer
JOIN budget.bank_statement_lines line ON line.id = answer.bank_line_id
ORDER BY answer.at DESC, answer.id DESC
"""
_NO_AMOUNT = "no amount"


def expected(figures, records):
    """Return *figures* with each account's Reconcile page, and its two windows, as it is now."""
    answered = {}
    for account, amount, aside, is_new in records.execute(_ANSWERED):
        answered.setdefault(account, []).append((abs(amount), aside, is_new))
    becomes = dict(figures)
    for account, is_a_card in records.execute(_ACCOUNTS):
        page = f"page/accounts/{account}/statements/reconcile"
        if page not in figures:
            continue
        for name in figures:
            if name.startswith(f"{page}/"):
                del becomes[name]
        if figures[page].startswith("answered "):
            becomes[f"{page}/everything"] = becomes[f"{page}/skipped"] = figures[page]
            continue
        lines, on_top = answered.get(account, []), _on_top(figures, account, is_a_card)
        becomes |= {
            page: _said(on_top, [amount for amount, _, is_new in lines if is_new]),
            f"{page}/everything": _said(on_top, [amount for amount, _, _ in lines]),
            f"{page}/skipped": _said([], [amount for amount, aside, _ in lines if aside]),
            f"{page}/opens-on": "none of its windows",
        }
    return becomes


def _on_top(figures, account, is_a_card):
    """Return the amounts of the sentence on top, none where no day has both balances."""
    days = [
        name.removesuffix("gap") for name, value in figures.items()
        if name.startswith(f"bank/{account}/") and name.endswith("/gap") and value != "None"
    ]
    if not days:
        return []
    bank, ours, apart, not_posted = (
        Decimal(figures[f"{max(days)}{figure}"])
        for figure in ("bank_balance", "app_balance", "off_by", "waiting_through")
    )
    if is_a_card:
        bank, ours = abs(bank), abs(ours)
    return [
        *([abs(apart), bank, ours] if apart else [bank]),
        *([abs(not_posted)] if not_posted else []),
    ]


def _said(on_top, lines):
    """Return a page's figure: *on_top*, then each line's amount and its Undo's."""
    return figures_text([*on_top, *(amount for amount in lines for _ in range(2))]) or _NO_AMOUNT
