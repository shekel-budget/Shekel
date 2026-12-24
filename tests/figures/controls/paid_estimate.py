"""What is already paid had been planned a dollar further from what it cost.

The spending report lists it among the plans that came out different, in its paycheck, its month
and its year, and adds the dollar to what they come to.  No amount spent moves: stating the
shares and averages a spent cent moves would be writing the report a second time.
"""

from decimal import Decimal

from tests.figures.names import plan_name
from tests.figures.readings import of_families, raise_by

_DOLLAR = Decimal(1)

#: Every row nothing was carried into or out of: what an envelope is left by an earlier one is in
#: its plan, and what it leaves is in the next one's, so that one's would move too.
_ON_ITS_OWN = """
SELECT t.id FROM budget.transactions t WHERE t.rolled_into_id IS NULL
AND NOT EXISTS (SELECT 1 FROM budget.transactions l WHERE l.rolled_into_id = t.id)
ORDER BY t.id DESC
"""
_PLANNED = """
UPDATE budget.transactions SET estimated_amount = %s, amount_source_id = NULL WHERE id = %s
"""


def planted(figures, records):
    """Move the plan of the newest such row its month lists a dollar away from its cost."""
    listed = _listed(figures)
    for (row,) in records.execute(_ON_ITS_OWN):
        plan = plan_name(row)
        shown_in = [window for window, rows in listed.items() if plan in rows]
        months = [window for window in shown_in if window.startswith("month-")]
        if not months:
            continue
        surprise = f"spending/{months[0]}/surprises/{plan}"
        planned, over = Decimal(figures[f"{surprise}/estimated"]), listed[months[0]][plan]
        away = -_DOLLAR if over > 0 else _DOLLAR
        # A report lists the few that differ most, and adds up all of them.  Further from its
        # cost the row stays where it is listed, and must not enter its year's few.
        year = f"year-{months[0].split('-')[1]}"
        enters = plan not in listed[year] and (
            abs(over - away) >= min(map(abs, listed[year].values())))
        if planned + away < 0 or enters:
            continue
        becomes = of_families(figures, "spending")
        for window in shown_in:
            raise_by(becomes, away, f"spending/{window}/surprises/{plan}/estimated")
            raise_by(becomes, -away, f"spending/{window}/surprises/{plan}/delta")
        for window in {*shown_in, year}:
            raise_by(becomes, -away, f"spending/{window}/surprises/net")
        records.execute(_PLANNED, (planned + away, row))
        return becomes
    return None


def _listed(figures):
    """Return how far each plan the report of each window lists came from what it cost."""
    listed = {}
    for name, value in figures.items():
        family, window, *rest = name.split("/")
        if family == "spending" and rest[0] == "surprises" and rest[-1] == "delta":
            listed.setdefault(window, {})[rest[1]] = Decimal(value)
    return listed
