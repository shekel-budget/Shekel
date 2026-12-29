"""Does every unpaid saved row say what its schedule says?  Asked of a copy of production.

step#5219's own measurement, and the ground step#5221 stands on: that step stops saving an unpaid
row nobody touched and works it out from its schedule instead, so a balance or a screen stays as
it is only where the two agree.  ``tests/test_services/test_balance_at/agreement.py`` compares
them and says which rows it leaves out and why; this runs it for every owner.

**It prints how many and which fields, never a figure, a name or a date**, so what it prints may
be quoted in a commit.  Each difference is named by its item's key.

Usage, on a copy nothing else uses, deployed at this tree's version::

    DATABASE_URL=postgresql://.../<a copy> PYTHONPATH=. \\
        python tests/manual/verify_unpaid_rows_agree.py [--at 2026-12-28T19:46:00-05:00]

``--at`` pins the clock at the instant the copy was taken, so the paychecks and the prices are
those of that day.

Exit status, the rehearsal kit's (``tools/ci/exit_status.py``): 0 nothing differs, 3 something
does, 2 no row was compared.  A crash is 1 and says nothing of the rows.  Reads only.
"""

import argparse
import sys
from contextlib import nullcontext
from datetime import datetime

import time_machine

from app import create_app
from app.extensions import db
from app.models.user import User
from app.services.balance_at import BalanceContext, unpaid
from app.services.scenario_resolver import get_baseline_scenario
from tests.test_services.test_balance_at.agreement import disagreements
from tools.ci.exit_status import DIFFERS, NOTHING_MEASURED


def _compare(user_id: int) -> tuple[int, int]:
    """Print one owner's comparison, and return how many rows it compared and how many differ."""
    ctx = BalanceContext.build(user_id)
    compared = disagreements(ctx)
    print(
        f"owner {user_id}: {len(unpaid(ctx).items)} unpaid, {compared.rows} compared, "
        f"{compared.prices} of them on price; {len(compared.disagreements)} difference(s)"
    )
    for one in compared.disagreements:
        print(f"  {one.key}: {one.what}")
    return compared.rows, len(compared.disagreements)


def main() -> int:
    """Compare every owner who has a plan, and return the exit status (the module docstring's)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--at", type=datetime.fromisoformat, default=None,
        help="the instant to pin the clock at (ISO 8601, with its offset)",
    )
    at = parser.parse_args().at
    with nullcontext() if at is None else time_machine.travel(at, tick=False):
        with create_app().app_context():
            answers = [
                _compare(user_id)
                for (user_id,) in db.session.query(User.id).order_by(User.id)
                if get_baseline_scenario(user_id) is not None
            ]
    if not sum(rows for rows, _differ in answers):
        print("no row was compared: nothing was measured")
        return NOTHING_MEASURED
    return DIFFERS if any(differ for _rows, differ in answers) else 0


if __name__ == "__main__":
    sys.exit(main())
