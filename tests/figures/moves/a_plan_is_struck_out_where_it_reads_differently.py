"""step#7761: a plan is struck out beside what was paid only where a reader sees two figures.

By **ruling#7757**.  No balance, total, ledger line or report moves.  A cell of the grid paid at
another amount than its plan drew the plan struck out and then what was paid, each in whole
dollars, even where the two read alike ("$5 $5") or nothing was planned ("$0 $45").  Such a plan
is no longer drawn:

1. **Its cell** says what was paid, once.  Its label keeps the two to the cent.
2. **A page that draws the cell**, the grid or the cell asked for alone, is without that amount.
   It stood before what was paid, after the label's amounts, which a hover says again.

The rest of that step moves words and buttons, and no amount.

Not stated here, so a run on a dump holding one fails on it: such a cell whose item's name holds an
amount, or whose note holds a number with a point and no dollar sign.
"""

import re
from decimal import Decimal

from tests.figures.names import BETWEEN, figures_text

#: An amount as the app writes one.
_AMOUNT = re.compile(r"(-?)\$([\d,]+(?:\.\d+)?)")
#: What the label of an item paid at another amount than its plan says of the two.
_APART = re.compile(r": (-?\$[\d,]+\.\d\d) \(est: (-?\$[\d,]+\.\d\d)\)")
#: What a plan of nothing is drawn as.
_NOTHING = "$0"
#: The pages of the grid, and a cell asked for alone.
_DRAWS_CELLS = re.compile(r"page/grid(/on-\d+)?|page/transactions/row-\d+/cell")


def expected(figures, _records):
    """Return *figures* without each struck-out plan that is drawn no longer."""
    becomes, gone = dict(figures), []
    for name, says in figures.items():
        if not name.startswith("cell/") or not name.endswith("/says"):
            continue
        if (apart := _APART.search(says)) is None:
            continue
        [paid], [plan] = map(_amounts, apart.groups())
        if _drawn(plan) not in (_drawn(paid), _NOTHING):
            continue
        cell = f"{name.removesuffix('says')}shows"
        becomes[cell] = figures[cell].removeprefix(f"{_drawn(plan)} ")
        gone.append([*_amounts(says) * 2, *_amounts(_drawn(plan)), *_amounts(_drawn(paid))])
    runs = {tuple(figures_text(run).split(BETWEEN)) for run in gone}
    return becomes | {
        name: BETWEEN.join(_without(said.split(BETWEEN), runs))
        for name, said in figures.items() if _DRAWS_CELLS.fullmatch(name)
    }


def _amounts(words):
    """Return the amounts written in *words*, in order."""
    return [Decimal(sign + digits.replace(",", "")) for sign, digits in _AMOUNT.findall(words)]


def _drawn(amount):
    """Return *amount* as a cell draws it, in whole dollars."""
    return f"{'-' if amount < 0 else ''}${abs(amount):,.0f}"


def _without(said, runs):
    """Return the amounts *said* without the plan in each of *runs*, the one before its last."""
    for run in runs:
        kept, at = [], 0
        while at < len(said):
            if tuple(said[at:at + len(run)]) == run:
                kept += [*run[:-2], run[-1]]
                at += len(run)
            else:
                kept.append(said[at])
                at += 1
        said = kept
    return said
