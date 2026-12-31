"""step#6239: a page says what was already recorded, where a save would count on top of it.

**The step's Decisions of 2026-12-30.**  A bill may be paid in parts now, though no page records
one yet, and an envelope closed at one amount takes a purchase beside it.  So:

* the purchase list of whatever holds a payment says the amount twice in a note above its add
  form, and once more unseen in the form, which sends it back.  A bill's list is read here, and
  no page opens it;
* a companion's card of an envelope closed at one amount says the same, and then its add form's
  empty amount box, ``0.00``.  The note says the amount once where only the owner may undo it: a
  bank line or a typed balance has it, another account paid it, or it is not what was planned;
* each row to tick on a list of what the bank has not taken holds unseen what it shows, which
  the save sends back.

No balance, plan, grid cell, ledger or report moves.

Not stated here, so a run on a dump holding one fails:

* an envelope closed at one amount in a paycheck the Budget page draws for a phone, which gains
  what a companion's card does, or two closed at the same one in one paycheck;
* a card's Cash back closed by a payment, whose list takes no purchase and says why;
* a purchase to tick for the amount of a row above it on the same list.
"""

from decimal import ROUND_HALF_UP, Decimal

from tests.figures.names import BETWEEN, figures_text

#: Each row paid by a payment and not by its purchases, its paycheck's first day, whether its
#: item is an envelope then, and whether the payment is as a companion's Paid leaves one, its
#: amount aside.  An item is an envelope by the last answer given from a day up to that one, or
#: by its own where there is none.
_PAID_AT_ONE_AMOUNT = """
SELECT plan.id, filed.start_date, answer.is_pooled,
    side.account_id = plan.account_id AND side.match_id IS NULL AND side.in_balance_id IS NULL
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
WHERE plan.closed_on IS NULL AND NOT plan.is_deleted
"""
_DOLLAR = Decimal("1")
#: What an empty amount box shows.
_EMPTY_BOX = "0.00"


def expected(figures, records):
    """Return *figures* with what each such page says was already recorded."""
    becomes = dict(figures)
    for row, payday, is_envelope, is_plain in records.execute(_PAID_AT_ONE_AMOUNT):
        paid = figures[f"plan/row-{row}/counts"]
        becomes[f"page/transactions/row-{row}/entries"] += BETWEEN + BETWEEN.join([paid] * 3)
        if is_envelope:
            theirs_to_undo = is_plain and paid == figures[f"plan/row-{row}/budgeted"]
            gains = [paid] * (3 if theirs_to_undo else 2) + [_EMPTY_BOX]
            _on_a_companions_card(becomes, f"page/companion/period/{payday}/", paid, gains)
    for account, ticks in _ticks(figures).items():
        _on_a_list_to_tick(becomes, account, ticks)
    return becomes


def _on_a_companions_card(becomes, paycheck, paid, gains):
    """Add what the card of an envelope closed at *paid* *gains*, on each page that draws it.

    A card says its amount and then that to the dollar.  A companion's first page is this one
    again while its paycheck is today's.
    """
    dollars = figures_text([Decimal(paid).quantize(_DOLLAR, rounding=ROUND_HALF_UP)])
    card = BETWEEN.join([paid, dollars])
    for name in [name for name in becomes if name.startswith(paycheck)]:
        said = becomes[name]
        now = _in_place(said, card, BETWEEN.join([card, *gains]))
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
