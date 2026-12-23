"""What every cell of the grid says: ``cell/<account>/<payday>/<plan>/<part>``.

Read off the page ``/grid`` draws, not off the functions behind it, so a page moved to another
function is still read.  One request draws every saved paycheck of an account.

**The plan** is ``row-<id>``, a row of ``budget.transactions``, or
``transfer-<id>-on-<account>``, one side of a transfer.  **The parts** are ``says`` (the
sentence a screen reader is given: the name, the amounts to the cent, the status and the note),
``shows`` (the words in the cell, a due date and the account it is on among them) and ``filed``
(the category and the row it is drawn in).
"""

from collections.abc import Iterator
from datetime import date, datetime

from app.extensions import db
from app.services.account_resolver import list_grid_accounts
from app.services.balance_at import BalanceContext
from app.utils.dates import display_today
from tests.figures.names import NothingMeasured
from tests.figures.owners import Owner, saved_paychecks
from tests.figures.page import Element, parsed


def read(owner: Owner) -> "Iterator[tuple[tuple[int, date, str, str], str]]":
    """Yield each part of each cell, over every saved paycheck, for each account the grid shows.

    Raises:
        NothingMeasured: A page did not draw every saved paycheck, so a cell's payday could
            not be told or a paycheck would go unread.
    """
    ctx = BalanceContext.build(owner.user_id)
    saved = saved_paychecks(ctx)
    current = ctx.calendar().period_containing(ctx.as_of)
    if current is None:
        raise NothingMeasured(f"no saved paycheck of user {owner.user_id} covers {ctx.as_of}")
    paydays = [period.start_date for period in saved]
    window = {
        "periods": len(saved),
        "offset": saved[0].period_index - current.period_index,
    }
    account_ids = [account.id for account in list_grid_accounts(owner.user_id)]
    # A request ends the transaction it finds open, so nothing read above is used below.
    db.session.rollback()
    for account_id in account_ids:
        answer = owner.client.get("/grid", query_string={"account_id": account_id, **window})
        page = parsed(answer.get_data(as_text=True))
        drawn = [_payday(header) for header in page.inside("period-header")]
        if drawn != paydays:
            raise NothingMeasured(
                f"/grid for account {account_id} answered {answer.status_code} and drew "
                f"{len(drawn)} paychecks, not the {len(paydays)} saved"
            )
        for payday, plan, part, words in _cells(page, paydays):
            yield (account_id, payday, plan, part), words


def _payday(header: Element) -> date:
    """Return the payday a column's header names: ``12/24``, or ``1/7/27`` in another year."""
    label = next(header.inside("fw-bold")).text()
    if label.count("/") == 1:
        label = f"{label}/{display_today():%y}"
    return datetime.strptime(label, "%m/%d/%y").date()


def _cells(page: Element, paydays: "list[date]") -> "Iterator[tuple[date, str, str, str]]":
    """Yield ``(payday, plan, part, words)`` for each part of each plan the grid's table draws."""
    for label, columns in _rows(page):
        filed = f"{label.attributes['title']} / {label.text()}"
        for payday, column in zip(paydays, columns, strict=True):
            for cell in column.children:
                for opener in cell.inside("txn-open"):
                    plan = _plan(opener)
                    yield payday, plan, "says", opener.attributes["aria-label"]
                    yield payday, plan, "shows", cell.text()
                    yield payday, plan, "filed", filed


def _rows(page: Element) -> "Iterator[tuple[Element, list[Element]]]":
    """Yield the label and the columns of each row of the grid's table that holds plans.

    Its other rows, headings and totals, have no column of class ``cell``.
    """
    for table in page.inside("grid-table"):
        for section in table.children:
            for row in section.children:
                columns = [child for child in row.children if "cell" in child.classes]
                if columns:
                    yield row.children[0], columns


def _plan(opener: Element) -> str:
    """Return the name of the plan a cell opens: a row's id, or a transfer's and its side's."""
    if "data-xfer-id" in opener.attributes:
        return (
            f"transfer-{opener.attributes['data-xfer-id']}"
            f"-on-{opener.attributes['data-leg-account-id']}"
        )
    return f"row-{opener.attributes['data-txn-id']}"
