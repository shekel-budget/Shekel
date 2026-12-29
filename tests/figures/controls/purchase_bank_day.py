"""A purchase reaches the bank a day later than recorded.

The account holds its amount one day longer, so that day's figures are higher by it and every
other day's are not.  Both days are in one paycheck and one month, so no total of either moves, nor
what is held at the end of either: this speaks for every family but ``page``, whose pages it does
not read.

A purchase matched to a bank line has its day from that line (step#7250), so its match is undone
first.  That gives it back the day and amount its owner entered (step#7252), so one is taken only
where those are what its line says, and undoing its match moves nothing.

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
#: month, with no balance typed on either, and matched to nothing but one line of its own day and
#: amount where it is matched: its id, its account, its bank day, its amount, its category and its
#: payday.
_PURCHASES = """
SELECT e.id, e.account_id, e.settled_on, e.amount, t.category_id, p.start_date
FROM budget.transaction_entries e
JOIN budget.transactions t ON t.id = e.transaction_id
JOIN ref.statuses s ON s.id = t.status_id AND s.is_settled
JOIN budget.pay_periods p ON p.id = t.pay_period_id
WHERE NOT e.covers_settlement AND e.settled_on >= p.start_date
AND date_trunc('month', e.settled_on) = date_trunc('month', e.settled_on + 1)
AND NOT EXISTS (
    SELECT 1 FROM budget.pay_periods n WHERE n.user_id = p.user_id
    AND n.start_date > p.start_date AND n.start_date <= e.settled_on + 1)
AND NOT EXISTS (
    SELECT 1 FROM budget.account_anchor_history b WHERE b.account_id = e.account_id
    AND b.observed_on BETWEEN e.settled_on AND e.settled_on + 1)
AND NOT EXISTS (
    SELECT 1 FROM budget.statement_match_members its
    JOIN budget.statement_match_members beside
      ON beside.match_id = its.match_id AND beside.id <> its.id
    LEFT JOIN budget.bank_statement_lines line ON line.id = beside.bank_statement_line_id
    WHERE its.transaction_entry_id = e.id
    AND (line.posted_on, line.amount) IS DISTINCT FROM (e.settled_on, -e.amount))
ORDER BY e.settled_on DESC, e.id DESC
"""
_LET_GO_OF_ITS_LINE = """
DELETE FROM budget.statement_matches WHERE id IN (
    SELECT match_id FROM budget.statement_match_members WHERE transaction_entry_id = %s)
"""
_A_DAY_LATER = "UPDATE budget.transaction_entries SET settled_on = settled_on + 1 WHERE id = %s"

#: What of a balance sheet the money is in: both sides of it, each to its total.
_ON_A_SHEET = (
    "assets/total", "equity/Retained Earnings", "equity/total", "tie_out/assets",
    "tie_out/liabilities_plus_equity",
)
#: What the bank comparison says of what moved on a day, and of what the books held at its end.
_MOVED, _HELD = ("recorded", "residue"), ("app_balance", "gap", "off_by")


class _Purchase(NamedTuple):
    """What :data:`_PURCHASES` says of one."""

    id: int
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
            records.execute(_LET_GO_OF_ITS_LINE, (purchase.id,))
            records.execute(_A_DAY_LATER, (purchase.id,))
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
