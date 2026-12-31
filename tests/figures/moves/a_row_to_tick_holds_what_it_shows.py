"""step#6239: what two pages gain, a row to tick and a companion's card of a closed envelope.

**The step's Decisions of 2026-12-30.**

* Each row to tick on a list of what the bank has not taken holds unseen what it shows, which
  the save sends back.  A bill may be paid in parts now, so the amount can change between.
* A purchase added to an envelope closed at one amount takes that amount's place, so a
  companion's card of one draws its add form, whose empty amount box says ``0.00``.  Not where
  the amount is only the owner's to undo: a bank line or a typed balance has it, another account
  paid it, or it is not what was planned.

No balance, plan, grid cell, ledger or report moves.

Not stated here, so a run on a dump holding one fails:

* an envelope closed at one amount in a paycheck the Budget page draws for a phone, which gains
  what a companion's card does, or two closed at the same one in one paycheck;
* a purchase to tick for the amount of a row above it on the same list.
"""

from decimal import ROUND_HALF_UP, Decimal

from tests.figures.names import BETWEEN, figures_text

#: Each envelope paid by one payment and not by its purchases, as a companion's own Paid leaves
#: one, its amount aside, and its paycheck's first day.  An item is an envelope by the last answer
#: given from a day up to that one, or by its own where there is none.
_CLOSED_AT_ONE_AMOUNT = """
SELECT plan.id, filed.start_date
FROM budget.transactions plan
JOIN budget.financial_event_shares share ON share.transaction_id = plan.id
JOIN budget.financial_event_sides side ON side.event_id = share.event_id
JOIN ref.statuses status ON status.id = plan.status_id AND status.is_settled
JOIN budget.pay_periods filed ON filed.id = plan.pay_period_id
JOIN budget.transaction_templates item ON item.id = plan.template_id
LEFT JOIN LATERAL (
    SELECT leftover_answer_id FROM budget.leftover_answer_changes
    WHERE transaction_template_id = item.id AND effective_date <= filed.start_date
    ORDER BY effective_date DESC LIMIT 1
) since ON true
JOIN ref.leftover_answers answer
    ON answer.id = coalesce(since.leftover_answer_id, item.leftover_answer_id)
WHERE plan.closed_on IS NULL AND NOT plan.is_deleted AND answer.is_pooled
    AND side.account_id = plan.account_id AND side.match_id IS NULL AND side.in_balance_id IS NULL
"""
_DOLLAR = Decimal("1")
#: What an empty amount box shows.
_EMPTY_BOX = "0.00"


def expected(figures, records):
    """Return *figures* with what each such page holds beside what it held."""
    becomes = dict(figures)
    for row, payday in records.execute(_CLOSED_AT_ONE_AMOUNT):
        paid = figures[f"plan/row-{row}/counts"]
        if paid == figures[f"plan/row-{row}/budgeted"]:
            _on_a_companions_card(becomes, f"page/companion/period/{payday}/", paid)
    for account, ticks in _ticks(figures).items():
        _on_a_list_to_tick(becomes, account, ticks)
    return becomes


def _on_a_companions_card(becomes, paycheck, paid):
    """Add the empty box to the card of an envelope closed at *paid*, on each page that draws it.

    A card says its amount and then that to the dollar.  A companion's first page is this one
    again while its paycheck is today's.
    """
    dollars = figures_text([Decimal(paid).quantize(_DOLLAR, rounding=ROUND_HALF_UP)])
    card = BETWEEN.join([paid, dollars])
    for name in [name for name in becomes if name.startswith(paycheck)]:
        said = becomes[name]
        now = _in_place(said, card, BETWEEN.join([card, _EMPTY_BOX]))
        for page in (name, f"page/companion/{name.removeprefix(paycheck)}"):
            if becomes.get(page) == said:
                becomes[page] = now


def _ticks(figures):
    """What each plan to tick says on each account's list that has a row to tick, the last first.

    ``{account: [(amounts, whether it is a row's)]}``.  A transfer's come last on the list.
    What an envelope's tick takes from the account is said before what it books, where the two
    differ.
    """
    found = {}
    for name, books in figures.items():
        family, account, *plan = name.split("/")
        if family == "outstanding" and plan[1:] == ["settle", "amount"]:
            leaves = figures[f"outstanding/{account}/{plan[0]}/settle/cash_amount"]
            says = [books] if leaves == "None" else [leaves, books]
            found.setdefault(account, []).append((says, plan[0].startswith("row-")))
    return {
        account: sorted(ticks, key=lambda tick: tick[1]) for account, ticks in found.items()
        if any(is_a_row for _, is_a_row in ticks)
    }


def _on_a_list_to_tick(becomes, account, ticks):
    """Add what each row of *ticks* holds to *account*'s list, there and on its account's page."""
    a_list, page = (f"page/accounts/{account}/{part}" for part in ("reconcile", "details"))
    said = becomes[a_list]
    becomes[a_list] = _with_what_each_holds(said, ticks)
    becomes[page] = _in_place(becomes[page], said, becomes[a_list])


def _with_what_each_holds(said, ticks):
    """Return the list *said* with each row's amount once more before what its tick says.

    Read from the end, where the ticks are: a total above them can say the same amount.
    """
    left, now = said.split(BETWEEN), []
    while left:
        tick = next((tick for tick in ticks if left[-len(tick[0]):] == tick[0]), None)
        if tick is None:
            now.insert(0, left.pop())
            continue
        ticks.remove(tick)
        says, is_a_row = tick
        now[:0] = [says[-1], *says] if is_a_row else says
        del left[-len(says):]
    return BETWEEN.join(now)


def _in_place(page, said, now):
    """Return *page* with the run of amounts *said* in it, the first there, replaced by *now*."""
    whole, said, now = (f"{BETWEEN}{run}{BETWEEN}" for run in (page, said, now))
    return whole.replace(said, now, 1).removeprefix(BETWEEN).removesuffix(BETWEEN)
