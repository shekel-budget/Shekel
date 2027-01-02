"""Every address the app answers a GET on, for one owner: which are read, and what each is called.

They come from the app's own route table and never from the links a page draws, so two versions
read the same ones.  A route takes its ids from the owner's records (:func:`_ids`).  **A route this
file can neither fill nor find in** :data:`LEFT_OUT` **ends the run**, so a page a later step adds
is read or is left out for a reason somebody wrote.

**Every page is asked for as it opens**, with nothing chosen, and one that shows a window at a
time is then asked for in each window of :data:`WINDOWS`.  Which window a page opens on is its own
code's choice, and no window asked for by name shows it, so the two are compared (:mod:`.pages`).

An address is asked for once.  What a page draws open for one movement, one purchase's edit row
or one bank line's match list, is asked for by that movement's id, so it is not read; nor is the
same page drawn for another box or another corner of the screen.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import product

from flask import Flask
from werkzeug.routing import Rule

from app.extensions import db
from app.login_gate import PUBLIC_ENDPOINTS
from app.models.credit_card_params import CreditCardParams
from app.models.pay_stub import PayStub
from app.models.pension_profile import PensionProfile
from app.models.salary_profile import SalaryProfile
from app.models.savings_goal import SavingsGoal
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.models.user import User, UserSettings
from app.services import liability_sign
from app.services.account_resolver import list_grid_accounts, resolve_grid_account
from app.services.balance_at import BalanceContext
from app.services.how_close_report import paychecks_that_open_it
from app.services.statement_import import last_import_page
from app.utils.dates import days_in_range, display_today
from tests.figures.names import NothingMeasured, plan_name
from tests.figures.owners import accounts_of, grid_window, saved_paychecks
from tests.figures.plans import planned
from tests.figures.report_days import windows_over

#: Why a page is not read, by its route.  Those anyone may open without signing in
#: (``login_gate.PUBLIC_ENDPOINTS``) are left out too: they are the front door.
LEFT_OUT: "Mapping[str, str]" = {
    "/": "it is /dashboard",
    "/afford/unplanned": "it is /afford's own line, drawn by the same template",
    "/grid/phone": "it is /grid's own cards, totals and Plan tab, drawn by the same function",
    "/grid/table": "it is /grid's own totals and balances, drawn by the same function",
    "/grid/to-pay": "it is how many bills are to pay, and a day, and holds no amount",
    "/grid/unplanned": "it is /grid's own cells, drawn by the same function",
    "/grid/waiting-payments": "it is /grid's own note, drawn by the same function",
    "/mfa/setup": "it starts a two-factor setup",
    "/pay-periods/<int:period_id>/day": "it is the days a payday can go to, and holds no amount",
    "/reauth": "it asks for a password",
    "/templates/<int:template_id>/rename": "it is the name of a row, and holds no amount",
    "/templates/budgets-line": "it is how many budgets there are to look at, and holds no amount",
    "/templates/preview-recurrence": "it answers a repeat rule being typed, in days",
    "/transactions/add": "it is a form for a plan not made yet, and says its row's own box",
    "/transactions/add/match": "it is /transactions/add's own row, drawn by the same function",
    "/transactions/add/row": "it is /transactions/add's own row, drawn by the same function",
    "/transactions/add/rows": "it is the names of rows, and holds no amount",
    "/transactions/empty-cell": "it is a blank form for a plan not made yet",
    "/transactions/new/quick": "it is a blank form for a plan not made yet",
    "/transactions/new/unplanned": "it is a line of a blank form for a plan not made yet",
}

#: What a name calls the one version of a card's terms that has no date, as its page does.
_STARTING = "starting"
#: A part of an address's name.
_Part = int | str | date
#: What goes in an address for the ids its route takes: the ids, and what a name calls each.
_Filled = tuple[tuple[int, ...], tuple[_Part, ...]]
#: One window of a page: what a name calls it, and the query that asks for it.
_Window = tuple[str, dict[str, object]]
#: A page with nothing chosen: its path alone names it, and asks for it.
_AS_IT_OPENS: _Window = ("", {})


@dataclass(frozen=True)
class Address:
    """One address to read.

    Attributes:
        page: The parts of its page's name: the path, each id as the names allow it, and, where a
            companion asks, which.
        window: What a name calls the window asked for, nothing where the page is as it opens.
        url: The path and query to ask for.
        asked_by: The user whose browser asks.
    """

    page: "tuple[_Part, ...]"
    window: str
    url: str
    asked_by: int

    @property
    def name(self) -> "tuple[_Part, ...]":
        """The parts of its figure's name: its page's, then its window's, where it has one."""
        return (*self.page, self.window) if self.window else self.page


def addresses(app: Flask, ctx: BalanceContext) -> "list[Address]":
    """Return every address read for the owner *ctx* reads, in the route table's order by path.

    The companion's own pages are asked for by each companion of theirs that can sign in, and
    everything else by the owner.  A page's windows come straight after it as it opens.

    Raises:
        NothingMeasured: A route takes an id nothing here says how to fill.
    """
    ids, urls = _ids(ctx), app.url_map.bind("localhost")
    companions = _companions_of(ctx.user_id)
    read = []
    for rule in sorted(app.url_map.iter_rules(), key=lambda rule: rule.rule):
        if (
            "GET" not in rule.methods or rule.endpoint in PUBLIC_ENDPOINTS
            or rule.rule in LEFT_OUT
        ):
            continue
        askers = companions if rule.endpoint.startswith("companion.") else [ctx.user_id]
        for values, called in _filled(rule, ids):
            windows = WINDOWS[rule.rule](ctx, values) if rule.rule in WINDOWS else []
            for asker in askers:
                page = _named_path(rule, called)
                if asker != ctx.user_id:
                    page.append(f"as-{asker}")
                read.extend(
                    Address(
                        page=tuple(page), window=window, asked_by=asker,
                        url=urls.build(rule.endpoint, {**values, **query}),
                    )
                    for window, query in [_AS_IT_OPENS, *windows]
                )
    return read


def _companions_of(user_id: int) -> "list[int]":
    """Return the owner's companions whom the app would let in, by id."""
    linked = db.session.query(User).filter(
        User.linked_owner_id == user_id, User.is_active.is_(True),
    ).order_by(User.id)
    return [user.id for user in linked if user.has_two_factor]


# ── The ids an address takes ────────────────────────────────────────


def _ids(ctx: BalanceContext) -> "dict[tuple[str, ...], list[_Filled]]":
    """Return what fills each id, or ids that go together, by the names routes give them.

    ``template_id`` names a row of two tables, so it is told apart by its blueprint.  A route
    that is asked for some ids alone says which by its endpoint.
    """
    owner = ctx.user_id
    return {
        ("account_id",): [((row.id,), (row.id,)) for row in accounts_of(owner)],
        ("account_id", "row_id"): [
            ((row.account_id, row.id), (row.account_id, row.effective_date or _STARTING))
            for row in _owned(CreditCardParams, owner)
        ],
        ("period_id",): [
            ((period.period_id,), (period.start_date,)) for period in saved_paychecks(ctx)
        ],
        ("txn_id",): _by_plan(planned(Transaction, ctx)),
        ("transactions.get_box.txn_id",): _by_plan(_first_of_several(planned(Transaction, ctx))),
        ("xfer_id",): [((row.id,), (f"transfer-{row.id}",)) for row in planned(Transfer, ctx)],
        ("templates.template_id",): _by_id(_owned(TransactionTemplate, owner)),
        ("transfers.template_id",): _by_id(_owned(TransferTemplate, owner)),
        ("goal_id",): _by_id(_owned(SavingsGoal, owner)),
        ("pension_id",): _by_id(_owned(PensionProfile, owner)),
        ("profile_id",): _by_id(_owned(SalaryProfile, owner)),
        ("stub_id",): _by_id(
            db.session.query(PayStub).join(SalaryProfile)
            .filter(SalaryProfile.user_id == owner).order_by(PayStub.id)
        ),
    }


def _owned(model: type, owner: int) -> "list":
    """Return the owner's rows of *model*, by id."""
    return db.session.query(model).filter(model.user_id == owner).order_by(model.id).all()


def _by_plan(rows: "Iterable[Transaction]") -> "list[_Filled]":
    """Return what fills the id of each of *rows*, called what its plan is."""
    return [((row.id,), (plan_name(row.id),)) for row in rows]


def _first_of_several(rows: "list[Transaction]") -> "Iterator[Transaction]":
    """Yield the first row of each item planned more than once in one paycheck.

    The grid opens the list of what a cell holds only there, and any row in it names the list.
    """
    together = defaultdict(list)
    for row in rows:
        together[row.template_id, row.pay_period_id].append(row)
    yield from (held[0] for held in together.values() if len(held) > 1)


def _by_id(rows: "list") -> "list[_Filled]":
    """Return what fills an id whose row is called by that id."""
    return [((row.id,), (row.id,)) for row in rows]


#: One part of a route that takes an id: ``<int:account_id>``.
_TAKES_AN_ID = re.compile(r"<(?:[^:<>]+:)?([^:<>]+)>")


def _filled(
    rule: Rule, ids: "dict[tuple[str, ...], list[_Filled]]",
) -> "Iterator[tuple[dict[str, int], dict[str, _Part]]]":
    """Yield the ids of each address of *rule*, and what a name calls each, by the route's names.

    Raises:
        NothingMeasured: *ids* has nothing for one the route takes.
    """
    taken = tuple(_TAKES_AN_ID.findall(rule.rule))
    its_own = tuple(f"{rule.endpoint}.{name}" for name in taken)
    if its_own in ids or taken in ids:
        each = [ids[its_own if its_own in ids else taken]]
    else:
        blueprint = rule.endpoint.partition(".")[0]
        each = [ids.get((name,), ids.get((f"{blueprint}.{name}",))) for name in taken]
        if None in each:
            raise NothingMeasured(
                f"nothing says how to fill {rule.rule}: give its ids in "
                "tests/figures/addresses.py, or leave it out there with the reason"
            )
    for several in product(*each):
        values = [value for filled, _ in several for value in filled]
        called = [part for _, parts in several for part in parts]
        yield dict(zip(taken, values, strict=True)), dict(zip(taken, called, strict=True))


def _named_path(rule: Rule, called: "dict[str, _Part]") -> "list[_Part]":
    """Return the route's path as the parts of a name, each id as *called* has it."""
    parts = rule.rule.strip("/").split("/")
    takes = [_TAKES_AN_ID.fullmatch(part) for part in parts]
    return [
        part if taken is None else called[taken[1]]
        for part, taken in zip(parts, takes, strict=True)
    ]


# ── The windows of a page that shows one at a time ──────────────────


def _over_the_paychecks(ctx: BalanceContext, kind: str) -> "list[_Window]":
    """Return each saved paycheck, or each month or year they touch, less the kind's own field."""
    saved = saved_paychecks(ctx)
    return [
        (name, {field: value for field, value in fields.items() if field != "window_type"})
        for name, fields in windows_over(
            saved, days_in_range(saved[0].start_date, saved[-1].end_date),
        )
        if fields["window_type"] == kind
    ]


def _months(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """Each month, by ``year`` and ``month``."""
    return _over_the_paychecks(ctx, "month")


def _years(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """Each year, by ``year``."""
    return _over_the_paychecks(ctx, "year")


def _calendar(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """The calendar's month and year views."""
    return [
        (name, {"view": view, **query})
        for view in ("month", "year") for name, query in _over_the_paychecks(ctx, view)
    ]


def _income(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """The income statement of each paycheck, month and year."""
    return [
        (name, {"window": kind, **query})
        for kind in ("pay_period", "month", "year")
        for name, query in _over_the_paychecks(ctx, kind)
    ]


def _grid(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """Every saved paycheck at once, for each account the grid shows."""
    return [
        (f"on-{account.id}", {"account_id": account.id, **grid_window(ctx)})
        for account in list_grid_accounts(ctx.user_id)
    ]


def _finished(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """Each finished paycheck a forecast was written for, as the balance on ``/grid`` opens it."""
    settings = db.session.query(UserSettings).filter_by(user_id=ctx.user_id).one()
    answered = paychecks_that_open_it(
        ctx, settings, resolve_grid_account(ctx.user_id, settings),
    )
    return [
        (f"paycheck-{period.start_date}", {"period_id": period.period_id})
        for period in saved_paychecks(ctx) if period.period_id in answered
    ]


def _paydays_so_far(field: str) -> "Callable[[BalanceContext, dict[str, int]], list[_Window]]":
    """Return the windows of a page of one day, asked by *field*: each payday up to today."""
    def windows(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
        """Each payday that has come."""
        return [
            (period.start_date.isoformat(), {field: period.start_date.isoformat()})
            for period in saved_paychecks(ctx) if period.start_date <= display_today()
        ]
    return windows


def _sheet_days(ctx: BalanceContext, ids_given: "dict[str, int]") -> "list[_Window]":
    """Each payday so far of the balance sheet, the day before today and today, first to last.

    It opens on today, seldom a payday.  The page takes no later day than its own today, so a
    version whose own is a day early answers today with the day before: only the two side by side
    tell that from one that is right.
    """
    today = display_today()
    windows = dict(_paydays_so_far("as_of")(ctx, ids_given))
    for day in (today - timedelta(days=1), today):
        windows[day.isoformat()] = {"as_of": day.isoformat()}
    return sorted(windows.items())


def _import_pages(_ctx: BalanceContext, ids_given: "dict[str, int]") -> "list[_Window]":
    """Each page of the table of bank files imported."""
    last = last_import_page(ids_given["account_id"])
    return [(f"page-{page}", {"page": page}) for page in range(1, last + 1)]


def _answered(_ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """The two views of Reconcile beside the one it opens on, which lists what was answered
    since the last import: every answered line, and the skipped ones."""
    return [("everything", {"all": 1}), ("skipped", {"skipped": 1})]


def _a_typed_zero(ctx: BalanceContext, ids_given: "dict[str, int]") -> "list[_Window]":
    """A balance of ``0.00`` typed, since the preview says what the records hold only then."""
    [account] = [
        account for account in accounts_of(ctx.user_id) if account.id == ids_given["account_id"]
    ]
    owes = {"asks_owed": "true"} if liability_sign.asks_owed(account.account_type) else {}
    return [("typed-0.00", {"anchor_balance": "0.00", **owes})]


def _salary(ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """The salary page of each job at each paycheck."""
    return [
        (f"job-{job.id}-{name}", {"profile": job.id, "period": query["period_id"]})
        for job in _owned(SalaryProfile, ctx.user_id)
        for name, query in _over_the_paychecks(ctx, "pay_period")
    ]


def _settings(_ctx: BalanceContext, _ids_given: "dict[str, int]") -> "list[_Window]":
    """The sections of Settings that state an amount or a paycheck."""
    return [(section, {"section": section}) for section in ("general", "pay-periods", "tax")]


#: The windows of each page that shows one at a time, by its route.
WINDOWS: "Mapping[str, Callable[[BalanceContext, dict[str, int]], list[_Window]]]" = {
    "/accounts/<int:account_id>/anchor-difference": _a_typed_zero,
    "/accounts/<int:account_id>/statements": _import_pages,
    "/accounts/<int:account_id>/statements/agreement/day": _paydays_so_far("day"),
    "/accounts/<int:account_id>/statements/lines": _paydays_so_far("day"),
    "/accounts/<int:account_id>/statements/reconcile": _answered,
    "/analytics/balance-sheet": _sheet_days,
    "/analytics/calendar": _calendar,
    "/analytics/how-close": _finished,
    "/analytics/income-statement": _income,
    "/analytics/spending": _months,
    "/analytics/taxes": _years,
    "/grid": _grid,
    "/salary": _salary,
    "/settings": _settings,
}
