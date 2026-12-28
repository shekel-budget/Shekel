"""step#7082: a companion's page says what is left of each envelope, and lists what is coming.

No balance, ledger line, grid cell or report moves, and none of the owner's pages but by the
second of these:

1. **Each paycheck of a companion's page** (ruling#7349, 3A and 4B, and ruling#7345):

   * an open envelope bought from says what is left, over its plan, where it said what was spent,
     its plan and what was left, twice, with what was spent on cards;
   * one that takes a purchase draws the phone's add form, whose empty amount box says ``0.00``,
     above its purchases;
   * what remained is no longer said again under the purchases;
   * an open envelope asks before it is closed: what is left goes back, or the whole plan is
     recorded where nothing was bought, and it posts the plan and what was spent.

2. **The grid's own phone list** (ruling#7345, 7A): the same form on each envelope that takes a
   purchase, of the first paycheck a page draws.
3. **"Coming up" is a page** (ruling#7349, 1B and 2B): each unpaid item she can see of the twelve
   months after this paycheck, by paycheck, what comes round less than monthly first.

Not stated here, so a run on a dump holding one fails on that page: an item or a purchase whose
name holds an amount; an item whose repeat was changed from more than monthly to less, or back; and
two items side by side on the phone's list of the grid that say the same amounts.
"""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from itertools import chain
from operator import attrgetter
from zoneinfo import ZoneInfo

from psycopg.rows import namedtuple_row

from tests.figures.names import BETWEEN, figures_text, plan_name

#: Each item of the plan that is not deleted or cancelled, by its name, as her page reads them.
#: ``every`` is how many units apart it comes round, ``unit`` its unit and ``months`` how many
#: months that is, none for one that comes once.
_ITEMS = """
SELECT t.id, p.start_date AS payday, k.name <> 'Income' AS is_expense,
    s.name = 'Projected' AS is_open, d.companion_visible AS is_hers,
    coalesce(changed.is_pooled, began.is_pooled) AS is_envelope,
    (SELECT count(*) FROM budget.transaction_entries e
     WHERE e.transaction_id = t.id AND NOT e.covers_settlement) AS purchases,
    EXISTS (SELECT FROM budget.transaction_entries e
            WHERE e.transaction_id = t.id AND e.covers_settlement) AS is_fixed,
    EXISTS (SELECT FROM budget.card_items o JOIN ref.card_item_kinds w ON w.id = o.kind_id
            WHERE o.transaction_template_id = d.id AND w.name = 'cash_back') AS is_cash_back,
    coalesce(c.group_name, 'Uncategorized') AS category, coalesce(c.item_name, '') AS item,
    CASE WHEN r.id IS NULL THEN t.name ELSE d.name END AS label, t.name, r.id AS rule,
    terms.interval_n AS every, terms.unit, terms.months_per_unit AS months
FROM budget.transactions t
JOIN budget.pay_periods p ON p.id = t.pay_period_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.leftover_answers began ON began.id = d.leftover_answer_id
LEFT JOIN budget.categories c ON c.id = t.category_id
LEFT JOIN budget.recurrence_rules r ON r.transaction_template_id = d.id
LEFT JOIN LATERAL (
    SELECT a.is_pooled FROM budget.leftover_answer_changes h
    JOIN ref.leftover_answers a ON a.id = h.leftover_answer_id
    WHERE h.transaction_template_id = d.id AND h.effective_date <= p.start_date
    ORDER BY h.effective_date DESC LIMIT 1
) changed ON true
LEFT JOIN LATERAL (
    SELECT x.interval_n, u.name AS unit, u.months_per_unit FROM budget.recurrence_stretches x
    JOIN ref.recurrence_units u ON u.id = x.unit_id
    WHERE x.rule_id = r.id ORDER BY x.from_place DESC LIMIT 1
) terms ON true
WHERE NOT t.is_deleted AND s.name <> 'Cancelled' ORDER BY t.name, t.id
"""
#: The account the owner's grid opens on, and how many paychecks it draws.
_OWNER = """
SELECT default_grid_account_id AS account, grid_default_periods AS paychecks
FROM auth.user_settings WHERE default_grid_account_id IS NOT NULL
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
_COMPANION, _ON = "page/companion/as-", "page/grid/on-"
#: What an empty amount box says.
_EMPTY_BOX = Decimal("0.00")
_DAYS_IN_A_YEAR, _DAYS_IN_A_WEEK, _LONGEST_MONTH = Decimal("365.2425"), 7, 31


def expected(figures, records):
    """Return *figures* with a companion's pages redrawn and the form on the grid's phone list."""
    ask = records.cursor(row_factory=namedtuple_row).execute
    owner = ask(_OWNER).fetchone()
    paydays = sorted({
        date.fromisoformat(name.split("/")[2]) for name in figures
        if name.startswith(f"paycheck/{owner.account}/")
    })
    items = [item for item in ask(_ITEMS) if f"{_plan(item)}/budgeted" in figures]
    today = datetime.now(_OWNERS_CLOCK).date()
    now = max(at for at, payday in enumerate(paydays) if payday <= today)
    becomes = dict(figures)
    for name in figures:
        if name.startswith(_COMPANION):
            asker = name.rpartition("/")[2]
            for payday in paydays:
                page = f"page/companion/period/{payday}/{asker}"
                becomes[page] = _her_paycheck(figures, page, items, payday)
            becomes[name] = _her_paycheck(figures, name, items, paydays[now])
            becomes[f"page/companion/coming-up/{asker}"] = _coming_up(
                figures, items, paydays[now:])
        elif name.startswith(_ON):
            becomes[name] = _with_the_form(
                figures, name, items, name.removeprefix(_ON), paydays)
    becomes["page/grid"] = _with_the_form(
        figures, "page/grid", items, owner.account, paydays[now:now + owner.paychecks])
    return becomes


def _plan(item):
    """Return how the names of *item*'s own figures begin."""
    return f"plan/{plan_name(item.id)}"


# ── One item ────────────────────────────────────────────────────────


def _takes_a_purchase(item):
    """Return whether the list of *item*'s purchases has an add form.

    One closed at a single figure has none, nor has a card's cash back, which its page records.
    """
    return item.is_envelope and not item.is_cash_back and (item.is_open or not item.is_fixed)


def _opening(figures, item, *, is_hers_now=False):
    """Return what *item*'s card says above its purchases: its label, its figure and its bar."""
    plan = _plan(item)
    if not (item.is_open and item.purchases):
        figure = Decimal(figures[f"{plan}/{'budgeted' if item.is_open else 'counts'}"])
        return [figure, _whole(figure)]
    planned, spent, on_cards, left = (
        Decimal(figures[f"{plan}/{of}"])
        for of in ("budgeted", "spent", "spent-on-cards", "left")
    )
    left_or_over, filled = abs(left), _filled(spent, planned)
    if is_hers_now:
        return [left_or_over, planned, _whole(left_or_over), _whole(planned), *filled]
    return [
        spent, planned, left_or_over, *([on_cards] if on_cards > 0 else []),
        _whole(spent), _whole(planned), *filled, _whole(left_or_over),
    ]


def _filled(spent, planned):
    """Return how full an envelope's bar is, a whole one at most; a bare 0 is no amount."""
    if planned <= 0 or spent < 0:
        return []
    return [min(
        (spent / planned * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), Decimal(100),
    )]


def _whole(amount):
    """Return *amount* as a phone's card draws it, in whole dollars."""
    return Decimal(f"{amount:.0f}")


def _question(figures, item):
    """Return what closing *item* asks, then what its answer posts."""
    if not (item.is_open and item.is_envelope):
        return []
    planned = Decimal(figures[f"{_plan(item)}/budgeted"])
    if not item.purchases:
        return [planned, planned]
    spent, left = (Decimal(figures[f"{_plan(item)}/{of}"]) for of in ("spent", "left"))
    return [*([left] if left > 0 else []), planned, spent]


# ── Her pages ───────────────────────────────────────────────────────


def _her_paycheck(figures, page, items, payday):
    """Return what her *page* of *payday*'s paycheck says, its purchases as it said them.

    Raises:
        ValueError: The page did not say what its cards were drawn with, so what it is redrawn
            as cannot be told.
    """
    said, at, redrawn = _amounts(figures[page]), 0, []
    for item in _as_drawn(item for item in items if item.is_hers and item.payday == payday):
        opening = _opening(figures, item)
        if _found(said, opening, page, at) != at:
            raise ValueError(f"{page} does not say {opening} right after its first {at} amounts")
        at += len(opening)
        bought = said[at:at + item.purchases]
        # What remained was the last thing an envelope's list said.
        at += item.purchases + item.is_envelope
        redrawn += [
            *_opening(figures, item, is_hers_now=True),
            *([_EMPTY_BOX] if _takes_a_purchase(item) else []),
            *bought, *_question(figures, item),
        ]
    if at != len(said):
        raise ValueError(f"{page} says {len(said)} amounts, and its cards were drawn with {at}")
    return figures_text(redrawn) or "no amount"


def _coming_up(figures, items, paydays):
    """Return what "Coming up" says of the year after the first of *paydays*, today's."""
    apart = (paydays[1] - paydays[0]).days
    says = []
    for payday in paydays[1:1 + int(_DAYS_IN_A_YEAR / apart)]:
        coming = [
            item for item in items if item.is_hers and item.is_open and item.payday == payday
        ]
        for item in sorted(coming, key=lambda item: not _is_occasional(item, apart)):
            opening = _opening(figures, item, is_hers_now=True)
            says += opening[2:4] if item.purchases else opening[1:]
    return figures_text(says) or "no amount"


def _is_occasional(item, apart):
    """Return whether *item* comes once, or less than once a month, on paydays *apart* days."""
    if item.every is None:
        return True
    if item.months is not None:
        return item.every * item.months > 1
    return item.every * {"period": apart, "week": _DAYS_IN_A_WEEK}[item.unit] > _LONGEST_MONTH


# ── The grid's phone list ───────────────────────────────────────────


def _with_the_form(figures, page, items, account, paydays):
    """Return what *page*, *account*'s grid over *paydays*, says with the form on its phone list.

    The list is of the first paycheck and stands below the table, which ends with each paycheck's
    expenses and then each one's net.  What an envelope says there of its purchases is what their
    list says asked for alone.
    """
    said = _amounts(figures[page])
    totals = [
        _whole(Decimal(figures[f"paycheck/{account}/{payday}/{total}"]))
        for total in ("expense", "net") for payday in paydays
    ]
    at = _found(said, totals, page, 0) + len(totals)
    # The list says its paycheck's expenses once more, above the envelopes.
    at = _found(said, totals[:1], page, at) + 1
    cells = f"cell/{account}/{paydays[0]}/"
    for item in _as_drawn(
        item for item in items if f"{cells}{plan_name(item.id)}/says" in figures
    ):
        if _takes_a_purchase(item):
            opening = _opening(figures, item)
            bought = _amounts(figures[f"page/transactions/{plan_name(item.id)}/entries"])
            at = _found(said, opening + bought, page, at) + len(opening)
            said.insert(at, _EMPTY_BOX)
            at += 1 + len(bought)
    return figures_text(said)


# ── What both are read with ─────────────────────────────────────────


def _as_drawn(items):
    """Return *items* in the order their cards are drawn, those of one row side by side."""
    rows = {}
    for item in items:
        row = (item.category, item.item, item.rule, None if item.rule else item.name)
        rows.setdefault((item.is_expense, *row), []).append(item)
    return chain.from_iterable(sorted(
        rows.values(), key=lambda row: attrgetter(
            "is_expense", "category", "item", "label")(row[0]),
    ))


def _found(said, amounts, page, at):
    """Return where *page* first says *amounts*, in a row, after its first *at*.

    Raises:
        ValueError: It does not, so where anything goes on it cannot be told.
    """
    for start in range(at, len(said) - len(amounts) + 1):
        if said[start:start + len(amounts)] == amounts:
            return start
    raise ValueError(f"{page} does not say {amounts} after its first {at} amounts")


def _amounts(said):
    """Return the amounts of one page's figure, in order."""
    return [] if said == "no amount" else [Decimal(amount) for amount in said.split(BETWEEN)]
