"""A purchase reaches the bank a day later than recorded.

The account holds its amount one day longer, so that day's figures are higher by it and every
other day's are not.  Both days are in one paycheck and one month, so no total of either moves, nor
what is held at the end of either: this speaks for every family but ``page``, whose pages it does
not read.

A purchase matched to a bank line has its day and amount from that line, so its match is undone
first.  It then reads the amount and the day bought its owner put down (step#7252), so one is
taken only where the line contradicts neither, and undoing its match moves nothing.

The purchase is one the bank's own record covers on both days, or the bank's side could not show
it, on an account the grid can show, or ``cash`` could not.  No balance was typed on either, which
would restate the books that day and hide it.  And the books are as far from the bank on both, so
once it moves they are not, and the bank comparison has no one offset that holds on every day.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

from tests.figures.names import family_of
from tests.figures.readings import of_families, put_amount, raise_by, take_amount

#: Every purchase of a paid envelope whose day and the next are in its own paycheck and in one
#: month, with no balance typed on either, alone on a line of its own amount, no earlier than it
#: was bought, where it is matched: its side, its match, its account, its bank day, its amount, its
#: category and its payday.
_PURCHASES = """
SELECT side.id, side.match_id, side.account_id, bank.day, share.amount, t.category_id,
    p.start_date
FROM budget.financial_events e
JOIN budget.financial_event_sides side ON side.event_id = e.id
JOIN budget.financial_event_shares share ON share.event_id = e.id
JOIN budget.transactions t ON t.id = share.transaction_id AND t.closed_on IS NOT NULL
JOIN ref.statuses s ON s.id = t.status_id AND s.is_settled
JOIN budget.pay_periods p ON p.id = t.pay_period_id
LEFT JOIN budget.statement_matches m ON m.id = side.match_id
LEFT JOIN budget.bank_statement_lines line ON line.id = m.bank_line_id
CROSS JOIN LATERAL (SELECT COALESCE(line.posted_on, side.stated_bank_day) AS day) bank
WHERE bank.day >= p.start_date
AND date_trunc('month', bank.day) = date_trunc('month', bank.day + 1)
AND NOT EXISTS (
    SELECT 1 FROM budget.pay_periods n WHERE n.user_id = p.user_id
    AND n.start_date > p.start_date AND n.start_date <= bank.day + 1)
AND NOT EXISTS (
    SELECT 1 FROM budget.account_anchor_history b WHERE b.account_id = side.account_id
    AND b.observed_on BETWEEN bank.day AND bank.day + 1)
AND NOT EXISTS (
    SELECT 1 FROM budget.financial_event_shares other
    WHERE other.event_id = e.id AND other.id <> share.id)
AND (m.id IS NULL OR line.amount = -share.amount AND e.occurred_on <= line.posted_on
    AND NOT EXISTS (
        SELECT 1 FROM budget.financial_event_sides beside
        WHERE beside.match_id = m.id AND beside.id <> side.id))
ORDER BY bank.day DESC, side.id DESC
"""
_A_DAY_LATER = """
UPDATE budget.financial_event_sides SET match_id = NULL, stated_bank_day = %s WHERE id = %s
"""
_NO_LONGER_MATCHED = "DELETE FROM budget.statement_matches WHERE id = %s"

#: What of a balance sheet the money is in: both sides of it, each to its total.
_ON_A_SHEET = (
    "assets/total", "equity/Retained Earnings", "equity/total", "tie_out/assets",
    "tie_out/liabilities_plus_equity",
)
#: What the bank comparison says of what moved on a day, and of what the books held at its end.
_MOVED, _HELD = ("recorded", "residue"), ("app_balance", "gap", "off_by")


class _Purchase(NamedTuple):
    """What :data:`_PURCHASES` says of one."""

    side: int
    match: int | None
    account: int
    day: date
    amount: Decimal
    category: int
    payday: date

    def lines(self, on: date) -> "list[tuple[str, Decimal]]":
        """Return its two lines of the books were it taken *on* that day, each its place and its
        amount: out of its account, and into its category."""
        return [
            (f"line/linked-Asset-{self.account}/{on}/{self.payday}", -self.amount),
            (f"line/category-Expense-{self.category}/{on}/{self.payday}", self.amount),
        ]


def planted(figures, records):
    """Move the newest such purchase's bank day a day on."""
    for purchase in map(_Purchase._make, records.execute(_PURCHASES)):
        days = purchase.day, purchase.day + timedelta(days=1)
        compared = [
            f"bank/{purchase.account}/{on}/{figure}" for on in days for figure in (*_MOVED, *_HELD)
        ]
        if (
            all(line in figures for line, _ in purchase.lines(purchase.day))
            and f"cash/{purchase.account}/each-day/{purchase.day}" in figures
            and all(figures.get(name, "None") != "None" for name in compared)
            and len({figures[f"bank/{purchase.account}/{on}/off_by"] for on in days}) == 1
        ):
            records.execute(_A_DAY_LATER, (days[1], purchase.side))
            records.execute(_NO_LONGER_MATCHED, (purchase.match,))
            return _becomes(figures, purchase, *days)
    return None


def _becomes(figures, purchase, day, later):
    """Return the reading once *purchase*, taken on *day*, is taken on *later*."""
    becomes = of_families(figures, *({family_of(name) for name in figures} - {"page"}))
    for line, amount in purchase.lines(day):
        take_amount(becomes, line, amount)
    for line, amount in purchase.lines(later):
        put_amount(becomes, line, amount)
    raise_by(
        becomes, purchase.amount, f"balance/{purchase.account}/{day}",
        f"cash/{purchase.account}/each-day/{day}",
        f"sheet/{day}/assets/linked-Asset-{purchase.account}",
        *(f"sheet/{day}/{part}" for part in _ON_A_SHEET),
        *(f"bank/{purchase.account}/{day}/{figure}" for figure in (*_MOVED, *_HELD)),
        f"past/{purchase.account}/{day - timedelta(days=1)}/next-day",
    )
    raise_by(
        becomes, -purchase.amount,
        *(f"bank/{purchase.account}/{later}/{figure}" for figure in _MOVED),
    )
    for total, sign in (("app_ahead", 1), ("bank_ahead", -1)):
        raise_by(becomes, sum(
            _ahead(reading, f"bank/{purchase.account}/{on}/residue", sign) * way
            for on in (day, later) for reading, way in ((becomes, 1), (figures, -1))
        ), f"bank/{purchase.account}/in-all/{total}")
    becomes[f"bank/{purchase.account}/in-all/constant_offset"] = "None"
    return becomes


def _ahead(figures, residue, sign):
    """Return how far one record ran ahead of the other that day: the books' where *sign* is 1,
    the bank's where it is -1, and nothing where it was the other."""
    return max(Decimal(figures[residue]) * sign, Decimal(0))
