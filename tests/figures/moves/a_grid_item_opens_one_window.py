"""step#7758: an item on the grid opens one small window, on a computer and on a phone.

By **ruling#7755**, **ruling#7756** and **ruling#7757**.  No balance, grid cell, total, ledger
line or report moves: what moves is which amounts an item's own window says, and in what order.

1. **A paid bill, deposit or transfer** says what was paid first, and what was planned where
   that was another amount, and at $0.00 that it was closed at that.  The question its Undo asks
   is after everything else, where the button is.
2. **An envelope's window holds its purchases**, which were asked for apart.  It says what is
   left, or what was spent and how far from the plan; how full its bar is; an example amount in
   the box that adds a purchase; what was spent and each purchase, the newest first; and what
   closing it records.  Then what it said before, with what its purchases come to in the reason
   it cannot be skipped.
3. **An amount carried in** is said after both copies of the box it is on top of, and first of
   all in an open envelope's window.
4. **One purchase a bank line is matched to** is no longer spelled out: the words lead to it.
5. **The list of purchases, asked for alone**, says what was spent and then each, the newest
   first, and no longer what is left, which the window says over it.
6. **A phone's row** no longer unfolds, so the page is without what its envelopes unfolded to: a
   bar, the box that adds a purchase and the list.
7. **What a one-time expense says of the money set aside for those** is said before the box of
   what was paid, and before what closing an envelope records.
8. **That money's own window** says where it went first, as it did, and its purchases after.

Not stated here, so a run on a dump holding one fails on it: an item paid at another amount than
its plan whose undo is refused for a reason other than its match; a one-time bill that lives on a
card, where money is set aside and the card would be in credit without it; an envelope of $0.00
that holds nothing, in the paycheck a phone's page opens on; and a name or a note that holds an
amount.
"""

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import figures_text, plan_name

#: Each row of the plan no screen has deleted, as :class:`_Row` names its columns.
_ROWS = """
SELECT t.id, s.name, answer.is_pooled,
    (
        SELECT kind.name FROM budget.card_items card
        JOIN ref.card_item_kinds kind ON kind.id = card.kind_id
        WHERE card.transaction_template_id = t.template_id
    ),
    d.takes_one_time_expenses, t.one_time_answer_id IS NOT NULL AND EXISTS (
        SELECT FROM budget.transaction_templates aside
        WHERE aside.user_id = t.user_id AND aside.takes_one_time_expenses
    ), (
        SELECT count(DISTINCT side.match_id) FROM budget.financial_event_shares share
        JOIN budget.financial_event_sides side ON side.event_id = share.event_id
        WHERE share.transaction_id = t.id
    ), later.id, later_status.name
FROM budget.transactions t
JOIN budget.pay_periods p ON p.id = t.pay_period_id
JOIN ref.statuses s ON s.id = t.status_id
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.leftover_answers answer ON answer.id = coalesce((
    SELECT change.leftover_answer_id FROM budget.leftover_answer_changes change
    WHERE change.transaction_template_id = d.id AND change.effective_date <= p.start_date
    ORDER BY change.effective_date DESC LIMIT 1
), d.leftover_answer_id)
LEFT JOIN budget.transactions later ON later.id = t.rolled_into_id
LEFT JOIN ref.statuses later_status ON later_status.id = later.status_id
WHERE NOT t.is_deleted
"""
#: Each paid transfer no screen has deleted, and how many matches hold its payment.
_TRANSFERS = """
SELECT x.id, x.from_account_id, (
    SELECT count(DISTINCT side.match_id) FROM budget.financial_events event
    JOIN budget.financial_event_sides side ON side.event_id = event.id
    WHERE event.transfer_id = x.id
)
FROM budget.transfers x
JOIN ref.statuses s ON s.id = x.status_id AND s.name IN ('Paid', 'Received')
WHERE NOT x.is_deleted
"""
#: The first payday of each account's owner, and the one *today* is in.
_PAYDAYS = """
SELECT a.id, min(p.start_date), max(p.start_date) FILTER (WHERE p.start_date <= %s)
FROM budget.accounts a JOIN budget.pay_periods p ON p.user_id = a.user_id GROUP BY a.id
"""
#: The account each owner's grid opens on.
_OPENS_ON = """
SELECT default_grid_account_id FROM auth.user_settings WHERE default_grid_account_id IS NOT NULL
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
#: An amount as the app writes one.
_AMOUNT = re.compile(r"(-?)\$([\d,]+(?:\.\d+)?)")
_NO_AMOUNT = "no amount"
#: What the box that adds a purchase shows until an amount is typed.
_EXAMPLE = Decimal("0.00")
_CENT = Decimal("0.01")
_WHOLE = Decimal(100)
#: What the question a bill's or a deposit's Undo asks names: what was paid, and the plan it goes
#: back to.  A transfer's names what was moved.
_A_BILLS_QUESTION, _A_TRANSFERS_QUESTION = 2, 1
#: Where a paid bill's window said what a card would hold in credit a second time: after the
#: question that named what was paid, the plan and the credit, and the box of what was paid.
_A_CREDITS_NOTE = 4


class _Row(NamedTuple):
    """One item, as the records say it.

    Attributes:
        id: Its row's id, or its transfer's.
        status: Its status's name.
        pooled: Whether it takes purchases in its paycheck.
        of_a_card: Which of a card's own items it is, its Cash back, Interest or Fees, or None.
        set_aside: Whether it is the money set aside for one-time expenses.
        asked: Whether it is a one-time expense of an owner who sets such money aside.
        matches: How many matches hold money recorded under it.
        into: The row of a later paycheck it was carried into, or None.
        became: That one's status, or None.
    """

    id: int
    status: str
    pooled: bool
    of_a_card: "str | None"
    set_aside: bool
    asked: bool
    matches: int
    into: "int | None"
    became: "str | None"

    @property
    def is_open(self):
        """Whether it is still planned."""
        return self.status == "Projected"


class _Plan(NamedTuple):
    """What the figures say of one item.

    Attributes:
        row: The item.
        carried_on: What it left a later paycheck that still holds it, or nothing.
        budgeted: Its plan, with what was carried into it.
        counts: What it counts for, which is what was recorded once it is paid.
        spent: What its purchases come to, or None where it holds none.
        left: What is left of it, below zero past its plan.
        carried: Each amount carried into it.
    """

    row: _Row
    carried_on: Decimal
    budgeted: Decimal
    counts: Decimal
    spent: "Decimal | None"
    left: Decimal
    carried: "list[Decimal]"

    @property
    def is_open(self):
        """Whether it is still planned."""
        return self.row.is_open

    @property
    def filled(self):
        """How full its bar is, of a hundred; nothing where nothing is planned to fill."""
        if self.budgeted <= 0:
            return []
        used = (self.budgeted - self.left) / self.budgeted * _WHOLE
        return [min(max(used, Decimal(0)), _WHOLE).quantize(_CENT, rounding=ROUND_HALF_UP)]

    @property
    def takes_back(self):
        """What undoing or deleting it takes out of a later paycheck: nothing once that is paid."""
        return Decimal(0) if self.row.became in ("Paid", "Received") else self.carried_on

    @property
    def takes_a_purchase(self):
        """Whether an envelope's window has the box that adds one: not where a payment closed it.

        A card's Cash back is recorded on the card's page.
        """
        if self.row.of_a_card == "cash_back":
            return False
        return self.is_open or self.spent is not None or not self.counts

    @property
    def reopening_names(self):
        """How many amounts the question an envelope's Reopen asks names.

        What it would hold back again, and what it would take back out of a later paycheck.
        None is asked where that one is paid, or where a bank line is matched to its payment.
        One paid in one amount is asked what a bill is.
        """
        if self.carried_on != self.takes_back or (self.row.matches and self.spent is None):
            return 0
        if self.spent is None and self.counts:
            return _A_BILLS_QUESTION
        held_back = self.left if self.row.set_aside else self.budgeted - (self.spent or 0)
        return (held_back > 0) + (self.takes_back > 0)


def expected(figures, records):
    """Return *figures* with what each item's window, list and phone row say now."""
    becomes = dict(figures)
    unfolded = {}
    for row in map(_Row._make, records.execute(_ROWS)):
        name = plan_name(row.id)
        page = f"page/transactions/{name}"
        plan = _plan(figures, name, row)
        listed = _amounts(figures[f"{page}/entries"])
        bought = listed if row.of_a_card else listed[:-1]
        becomes[f"{page}/entries"] = _text(_list(plan, bought))
        window = f"{page}/full-edit"
        becomes[window] = _text(_window(plan, bought, _amounts(figures[window])))
        if row.pooled and not row.set_aside and row.status != "Cancelled":
            unfolded[name] = [*_old_bar(plan), *_adding(plan), *listed]
    for transfer, account, matches in records.execute(_TRANSFERS):
        window = f"page/transfers/transfer-{transfer}/full-edit"
        plan = _plan(figures, plan_name((transfer, account)), _Row(
            transfer, "Paid", pooled=False, of_a_card=None, set_aside=False, asked=False,
            matches=matches, into=None, became=None,
        ))
        becomes[window] = _text(_paid(plan, _amounts(figures[window]), _A_TRANSFERS_QUESTION))
    return becomes | _folded(figures, records, unfolded)


def _plan(figures, name, row):
    """Return the plan *name* names, which is *row*.

    One carried into a row that was cancelled since left it nothing: the money went out of the
    plan with it.
    """
    plan = f"plan/{name}/"
    spent = figures.get(f"{plan}spent")
    carried_on = 0
    if row.into is not None and row.became != "Cancelled":
        carried_on = figures.get(f"plan/{plan_name(row.into)}/carried-from-{name}", 0)
    budgeted, counts = (Decimal(figures[f"{plan}{word}"]) for word in ("budgeted", "counts"))
    counts = abs(counts) if spent is None else counts
    left = figures.get(f"{plan}left", budgeted if row.is_open else budgeted - counts)
    return _Plan(
        row, Decimal(carried_on), budgeted, counts, None if spent is None else Decimal(spent),
        Decimal(left),
        [Decimal(value) for figure, value in figures.items()
         if figure.startswith(f"{plan}carried-from-") and Decimal(value)],
    )


def _list(plan, bought):
    """Return what the list of purchases says: what was spent, then each, the newest first."""
    if not bought:
        return []
    return [*([] if plan.row.of_a_card else [plan.spent]), *reversed(bought)]


def _adding(plan):
    """Return what the box that adds a purchase shows, where there is one."""
    return [_EXAMPLE] if plan.takes_a_purchase else []


def _window(plan, bought, was):
    """Return what the window of a row says now, *was* what it said before."""
    row = plan.row
    if row.of_a_card:
        return [*_adding(plan), *_list(plan, bought), *_said_before(plan, was, 0)]
    if row.pooled and row.status == "Cancelled":
        return [*_list(plan, bought), *was]
    if row.set_aside:
        return _set_aside(plan, bought, was)
    if row.pooled:
        return _envelope(plan, bought, was)
    return _paid(plan, was, _A_BILLS_QUESTION) if row.status in ("Paid", "Received") else was


def _paid(plan, was, question):
    """Return a paid item's window, whose Undo asks a question that names *question* amounts.

    One a bank line is matched to asks none: its match is undone first.  It says the line's
    amount before the box of what was paid.
    """
    matched = bool(plan.row.matches)
    in_credit = not matched and _names_a_credit(was)
    said = _said_before(plan, was, 0 if matched else question + in_credit)
    boxes = 1 + (matched or in_credit)
    answers = _answers(plan, said[boxes:])
    return [
        plan.counts, *([] if plan.counts == plan.budgeted else [plan.budgeted]),
        *([] if plan.counts else [plan.counts]), *answers, *said[:boxes],
        *said[boxes + len(answers):],
    ]


def _names_a_credit(was):
    """Whether a paid bill said what the card it was put on would hold in credit without it.

    It did twice: at the end of the question its Undo asks, and under the box of what was paid.
    """
    return len(was) > _A_CREDITS_NOTE and (was[2], was[3]) == (was[_A_CREDITS_NOTE], was[0])


def _envelope(plan, bought, was):
    """Return an envelope's window: its figure and bar, its purchases, and what it said before."""
    left = [abs(plan.left)] if plan.left else []
    if plan.is_open:
        closes = [max(plan.left, 0)] if plan.left > 0 or not bought else []
        said = _said_before(plan, was, 0)
        boxes = 2 + len(plan.carried)
        answers = _answers(plan, said[boxes:])
        return [
            *plan.carried, abs(plan.left), plan.budgeted, *plan.filled, _EXAMPLE,
            *_list(plan, bought), *answers, *closes, *said[:boxes],
            *([plan.spent] if bought else []), *said[boxes + len(answers):],
        ]
    return [
        plan.counts, *left, *plan.filled, *_adding(plan),
        *_list(plan, bought), *_said_before(plan, was, plan.reopening_names),
    ]


def _set_aside(plan, bought, was):
    """Return the window of the money set aside for one-time expenses.

    It said where the money went before its boxes.  Those are the last it said while it is open,
    but for why it cannot be deleted: each matched purchase, or what deleting it takes away, from
    its paycheck and from the one it was carried into.
    """
    question = 0 if plan.is_open else plan.reopening_names
    boxes = 2 + len(plan.carried) if plan.is_open else 0
    reasons = plan.row.matches or 1 + (plan.takes_back > 0)
    at = len(was) - boxes - reasons
    said = _said_before(plan, was[at:], 0)
    return [
        *(plan.carried if plan.is_open else []), *was[question:at], _EXAMPLE,
        *_list(plan, bought), *said[:boxes],
        *([plan.spent] if plan.is_open and bought else []), *said[boxes:], *was[:question],
    ]


def _answers(plan, said):
    """Return what *said* begins with of the money set aside for one-time expenses.

    What each answer comes to is said twice, in a line of words and beside its button.
    """
    if not plan.row.asked:
        return []
    twice = range(len(said) // 2, 0, -1)
    return next((said[:2 * each] for each in twice if said[:each] == said[each:2 * each]), [])


def _said_before(plan, was, question):
    """Return what a window said before, in the order it says it now.

    Its first *question* amounts, the Undo's, are last.  An amount carried in follows both
    copies of the box it is on top of, and one match alone is no longer spelled out where it was
    the reason the item cannot be deleted.
    """
    asked, said = was[:question], was[question:]
    boxes = 0 if plan.row.set_aside and not plan.is_open else 1 + plan.is_open + len(plan.carried)
    if plan.is_open and plan.carried:
        box, *rest = said
        carried, rest = rest[:len(plan.carried)], rest[len(plan.carried):]
        said = [box, rest[0], *carried, *rest[1:]]
    if plan.row.matches == 1 and plan.spent is not None and len(said) > boxes:
        said = said[:-1]
    return [*said, *asked]


# ── A phone's page ──────────────────────────────────────────────────


def _old_bar(plan):
    """Return what an open envelope's bar on a phone said: how full, and the dollars left."""
    if not plan.is_open or plan.spent is None:
        return []
    return [*plan.filled, Decimal(f"{abs(plan.left):.0f}")]


def _folded(figures, records, unfolded):
    """Return each page of the grid without what the rows of its first paycheck unfolded to.

    It opens on the paycheck today is in, and on the owner's first where the whole schedule is
    asked for.
    """
    today = datetime.now(_OWNERS_CLOCK).date()
    paydays = {account: days for account, *days in records.execute(_PAYDAYS, [today])}
    shown = {
        f"page/grid/on-{account}": (account, first) for account, (first, _) in paydays.items()
    } | {
        "page/grid": (account, paydays[account][1]) for account, in records.execute(_OPENS_ON)
    }
    pages = {}
    for page, (account, payday) in shown.items():
        if page not in figures:
            continue
        said = _amounts(figures[page])
        for plan, rows in unfolded.items():
            cell = f"cell/{account}/{payday}/{plan}/shows"
            if cell in figures:
                said = _without(said, _written(figures[cell])[-1:], rows)
        pages[page] = _text(said)
    return pages


def _without(said, before, rows):
    """Return *said* without the last *rows* in it that follow the amount *before*.

    A row says its own amount, in dollars, just before what it unfolded to, and the phone's
    list is drawn after the table.  Where they are not found nothing is taken out, for the run
    to name.
    """
    drawn = [*before, *rows]
    for start in range(len(said) - len(drawn), -1, -1):
        if said[start:start + len(drawn)] == drawn:
            kept = start + len(before)
            return [*said[:kept], *said[kept + len(rows):]]
    return said


def _written(words):
    """Return the amounts written in *words*, in order."""
    return [Decimal(sign + digits.replace(",", "")) for sign, digits in _AMOUNT.findall(words)]


def _amounts(said):
    """Return the amounts of one page's figure, in order."""
    return [] if said == _NO_AMOUNT else [Decimal(amount) for amount in said.split(", ")]


def _text(amounts):
    """Return *amounts* as a page's figure."""
    return figures_text(amounts) or _NO_AMOUNT
