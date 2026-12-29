"""step#7253: a matched item's page asks nothing it would refuse, and an Undo asks once pressed.

**ruling#7558, 2A.**  A bill, a paycheck or a transfer matched to a bank line can be neither
undone nor deleted until its match is undone, so its page asks neither question.  It says the
line once, above its boxes, then the amount and the plan.  A purchase matched to one has a lock
in place of its X, so its list no longer says what the X asked, or the line it shares, wherever
that list is drawn: on its own, on its envelope's page and in the grid's cards.  An envelope
holding one says the line of each such match, in place of what its Delete asked.

**ruling#7558, 1A.**  What an Undo, a Remove or a Delete on a statement page would do is asked
when it is pressed.  So the page a button is on no longer says what it would take: the settled
tabs and the import receipt for each match that made something, a day's lines for each line, and
the imports for each that alone shows a line whose match made something.

No figure of a balance, a grid cell, a plan, a ledger or a report moves.

Not stated here, so a run on a dump holding one fails on that page: a matched bill whose page asks
something else beside its boxes, a matched purchase of a deleted item, and an undo, a removal or a
delete the page said was refused.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from tests.figures.names import figures_text, plan_name

#: How many the statements page lists at a time, the newest first: the matches its import receipt
#: names, and the imports.  A settled tab is read whole.
_ON_THE_RECEIPT, _IMPORTS_A_PAGE = 20, 20
#: An amount a page says that nothing here has worked out.
_ANY = None

#: Each match, the newest first, with its account, whether an import filed it, its lines, and
#: whether it made something with money in it: a purchase, a transfer, or a row whose payment it
#: names.  An envelope it made to hold a purchase has none of its own.
_MATCHES = """
SELECT its.id, its.account_id, its.filed_at_import,
    array_agg(line.amount ORDER BY line.posted_on, line.id),
    EXISTS (
        SELECT FROM budget.statement_match_creations made
        LEFT JOIN budget.transaction_entries payment
            ON payment.transaction_id = made.transaction_id AND payment.covers_settlement
        LEFT JOIN budget.statement_match_members named
            ON named.match_id = its.id AND named.transaction_entry_id = payment.id
        WHERE made.match_id = its.id
        AND coalesce(made.transaction_entry_id, made.transfer_id, named.id) IS NOT NULL
    ) AS made_something,
    min(line.posted_on)
FROM budget.statement_matches its
JOIN budget.statement_match_members m ON m.match_id = its.id
JOIN budget.bank_statement_lines line ON line.id = m.bank_statement_line_id
GROUP BY its.id ORDER BY its.created_at DESC, its.id DESC
"""
#: Each payment and purchase, with the match it is in, whether that names another record too, and
#: what it is of.  A transfer's paying side first; purchases in the order a list says them, each on
#: the day he gave it, or where its line had posted before then the day the bank says it was made.
_RECORDS = """
SELECT entry.transaction_id, coalesce(entry.expense_transfer_id, entry.income_transfer_id),
    entry.covers_settlement, its.match_id,
    EXISTS (
        SELECT FROM budget.statement_match_members other
        WHERE other.match_id = its.match_id AND other.transaction_entry_id <> entry.id
    )
FROM budget.transaction_entries entry
LEFT JOIN budget.statement_match_members its ON its.transaction_entry_id = entry.id
LEFT JOIN LATERAL (
    SELECT min(line.posted_on) AS posted,
        least(min(coalesce(shown.made, line.posted_on)), max(line.posted_on)) AS made
    FROM budget.statement_match_members m
    JOIN budget.bank_statement_lines line ON line.id = m.bank_statement_line_id
    CROSS JOIN LATERAL (
        SELECT min(seen.transaction_on) AS made FROM budget.statement_line_sightings seen
        WHERE seen.line_id = line.id
    ) shown
    WHERE m.match_id = its.match_id
) bank ON true
ORDER BY entry.expense_transfer_id IS NULL,
    CASE WHEN bank.posted < entry.purchased_on THEN bank.made ELSE entry.purchased_on END, entry.id
"""
#: Each bank line, by its account, the day it posted and the order its page lists it in, with its
#: match.
_LINES = """
SELECT line.account_id, line.posted_on, line.amount, m.match_id
FROM budget.bank_statement_lines line
LEFT JOIN budget.statement_match_members m ON m.bank_statement_line_id = line.id
ORDER BY line.account_id, line.posted_on, line.id
"""
#: Each import, the newest first, with its account, the balance its file stated, and the matches
#: of the lines no other import shows.
_IMPORTS = """
SELECT file.account_id, file.stated_balance, array(
    SELECT m.match_id FROM budget.statement_line_sightings seen
    JOIN budget.statement_match_members m ON m.bank_statement_line_id = seen.line_id
    WHERE seen.import_id = file.id AND NOT EXISTS (
        SELECT FROM budget.statement_line_sightings elsewhere
        WHERE elsewhere.line_id = seen.line_id AND elsewhere.import_id <> file.id
    )
)
FROM budget.statement_imports file ORDER BY file.created_at DESC, file.id DESC
"""


class _Match(NamedTuple):
    """One match: its own columns of :data:`_MATCHES`."""

    match_id: int
    account_id: int
    filed_at_import: bool
    lines: "list[Decimal]"
    made_something: bool
    posted_on: date


def expected(figures, records):
    """Return *figures* with what each page says once a matched item waits for its match."""
    matches = {row[0]: _Match(*row) for row in records.execute(_MATCHES)}
    becomes = dict(figures)
    of_rows, of_transfers = defaultdict(list), defaultdict(list)
    for row, transfer, is_payment, match_id, shares in records.execute(_RECORDS):
        record = (is_payment, matches.get(match_id), shares)
        (of_transfers[transfer] if row is None else of_rows[row]).append(record)
    _the_purchase_lists(becomes, of_rows)
    _the_paid_bills(becomes, of_rows)
    _the_transfers(becomes, of_transfers)
    _the_settled_tabs(becomes, matches.values())
    _the_other_statement_pages(becomes, records, matches.values())
    return becomes


def _the_purchase_lists(becomes, of_rows):
    """Take what each matched purchase's X asked off its list, wherever that is drawn, and say
    each line on its envelope's own page in place of what the Delete there asked.
    """
    lists = []
    for row, held in of_rows.items():
        purchases = [(match, shares) for is_payment, match, shares in held if not is_payment]
        on = {match.match_id: match for match, _ in purchases if match is not None}
        name = f"page/transactions/{plan_name(row)}/entries"
        if not on or name not in becomes:
            continue
        said = _amounts(becomes[name])
        run = [part for match, shares in purchases for part in _purchase(match, shares)]
        _drop(becomes, name, run)
        # The list opens its page.  What it says there is what it says in the grid's card.
        lists.append([(amount, stays) for amount, (_, stays) in zip(said, run, strict=False)])
        _the_envelope(becomes, plan_name(row), on.values())
    for name in [name for name in becomes if name.startswith("page/grid")]:
        for run in sorted(lists, key=len, reverse=True):
            while _places(_amounts(becomes[name]), run):
                _drop(becomes, name, run)


def _the_envelope(becomes, plan, on):
    """Say each line of the matches *on* one envelope's purchases, the first posted first.

    Its Delete asked what the envelope came to, what of it a later paycheck still plans, and each
    line that would be free.  One refused in words of its own asked nothing, and does not now.
    """
    name = f"page/transactions/{plan}/full-edit"
    in_order = sorted(on, key=lambda match: (match.posted_on, match.match_id))
    lines = [line for match in in_order for line in match.lines]
    said = _amounts(becomes[name])
    if sorted(said[-len(lines):]) != sorted(lines):
        return
    opens = said[:-len(lines) - 1]
    # What it carried on is asked after what it came to, and only while it is still planned.
    if opens[-1] == Decimal(becomes[f"plan/{plan}/counts"]) and any(
        figure.endswith(f"/carried-from-{plan}") and Decimal(value)
        for figure, value in becomes.items()
    ):
        opens.pop()
    becomes[name] = _text([*opens, *lines])


def _purchase(match, shares):
    """Return what a list said of one purchase, each amount with whether it stays.

    Its amount, then what its X asked: that amount again and the line that would be free.  One
    whose line another item shares had no X, and said the line.
    """
    if match is None:
        return [(_ANY, True)]
    lines = [(line, False) for line in match.lines]
    return [(_ANY, True), *([] if shares else [(_ANY, False)]), *lines]


def _the_paid_bills(becomes, of_rows):
    """Say the line of each bill or paycheck matched alone first, then its amount and its plan,
    and ask nothing.  A page that says a line other items share asked nothing already.
    """
    alone = [
        (plan_name(row), match) for row, held in of_rows.items()
        for is_payment, match, shares in held if is_payment and match is not None and not shares
    ]
    for plan, match in alone:
        name = f"page/transactions/{plan}/full-edit"
        if name not in becomes:
            continue
        carried = [
            Decimal(value) for figure, value in becomes.items()
            if figure.startswith(f"plan/{plan}/carried-from-") and Decimal(value)
        ]
        own = Decimal(becomes[f"plan/{plan}/budgeted"]) - sum(carried)
        paid, *_ = _amounts(becomes[name])
        becomes[name] = _text([*map(abs, match.lines), paid, own, *carried])


def _the_transfers(becomes, of_transfers):
    """Say each line of a transfer first, the paying side's before the other's, then its amount,
    what is asked beside its box and its plan.
    """
    for transfer, sides in of_transfers.items():
        name = f"page/transfers/transfer-{transfer}/full-edit"
        lines = [
            abs(line) for _, match, _ in sides if match is not None for line in match.lines
        ]
        if not lines or name not in becomes:
            continue
        # The Undo asked about the amount and each line.  Then the box, what is asked beside it,
        # each line again under its own day, and the plan.
        moved, *said = _amounts(becomes[name])
        *beside, planned = said[len(lines) + 1:]
        for line in reversed(lines):
            del beside[len(beside) - 1 - beside[::-1].index(line)]
        becomes[name] = _text([*lines, moved, *beside, planned])


def _the_settled_tabs(becomes, matches):
    """Take what each undo would do off the tab of who made the match, one tab an account."""
    listed = defaultdict(list)
    for match in matches:
        tab = "filed_at_import" if match.filed_at_import else "explained"
        listed[f"page/accounts/{match.account_id}/statements/reconcile/{tab}"].append(match)
    for name, newest in listed.items():
        # Apart, since the bank's own words for a line can hold an amount too.
        _drop(becomes, name, *map(_settled, newest))


def _the_other_statement_pages(becomes, records, matches):
    """Take what each button would do off the pages of the imports and of each day's lines."""
    made_something = {match.match_id for match in matches if match.made_something}
    imports = defaultdict(list)
    for account, balance, sole in records.execute(_IMPORTS):
        imports[account].append(_an_import(balance, not made_something.isdisjoint(sole)))
    for account, files in imports.items():
        _the_imports(becomes, account, files, [
            match for match in matches if match.account_id == account and match.filed_at_import
        ])
    for (account, day), lines in groupby(records.execute(_LINES), key=itemgetter(0, 1)):
        _drop(becomes, f"page/accounts/{account}/statements/lines/{day}", [
            part for _, _, amount, match_id in lines
            for part in _a_line(amount, match_id in made_something)
        ])


def _the_imports(becomes, account, files, filed):
    """Take what each delete and each undo would do off the pages of *account*'s imports.

    *files* is what each import said, the newest first, a window of them to a page; *filed* the
    matches the imports made by themselves, the newest of which every page's receipt names.
    """
    receipt = [part for match in filed[:_ON_THE_RECEIPT] for part in _settled(match)]
    windows = [files[at:at + _IMPORTS_A_PAGE] for at in range(0, len(files), _IMPORTS_A_PAGE)]
    for page, window in [("", windows[0]), *enumerate(windows, 1)]:
        name = f"page/accounts/{account}/statements{page and f'/page-{page}'}"
        _drop(becomes, name, [part for said in window for part in said])
        _drop(becomes, name, receipt)


def _an_import(balance, asks):
    """Return what the statements page said of one import: the balance its file stated, if any,
    and what its delete would take, said and then asked, where it would take anything.
    """
    stated = [] if balance is None else [(balance, True)]
    return [*stated, *([(_ANY, False)] * 2 * asks)]


def _settled(match):
    """Return what a tab or the receipt said of *match*: its amount, what its undo would take,
    said and then asked, and its amount again, in the button's own name.
    """
    amount = sum(match.lines)
    return [(amount, True), *([(_ANY, False)] * 2 * match.made_something), (amount, True)]


def _a_line(amount, made_something):
    """Return what a day's page said of one line: its amount, what its match made, the question,
    which names the amount and what was made again, and the amount in the button's own name.
    """
    made = [(_ANY, False)] * made_something
    return [(amount, True), *made, (amount, False), *made, (amount, True)]


def _drop(becomes, name, *runs):
    """Take what does not stay of *runs*, in the order the page *name* says them, off that page,
    where it is read and says any of it.
    """
    if name not in becomes or all(stays for run in runs for _, stays in run):
        return
    said, kept = _amounts(becomes[name]), []
    for run in runs:
        places = _places(said, run)
        if not places:
            raise ValueError(f"{name} does not go on to say {run}: {said}")
        ends = places[0] + len(run)
        kept += said[:places[0]]
        kept += [
            amount for amount, (_, stays) in zip(said[places[0]:ends], run, strict=True) if stays
        ]
        said = said[ends:]
    becomes[name] = _text([*kept, *said])


def _places(said, run):
    """Return each place in *said* that reads as *run*."""
    return [
        at for at in range(len(said) - len(run) + 1)
        if all(amount is _ANY or said[at + n] == amount for n, (amount, _) in enumerate(run))
    ]


def _amounts(said):
    """Return the amounts of one page's figure, in order: none for one said in words."""
    return [Decimal(amount) for amount in said.split(", ")] if said[-1].isdigit() else []


def _text(amounts):
    """Return *amounts* as a page's figure."""
    return figures_text(amounts) or "no amount"
