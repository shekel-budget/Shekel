"""Every family of figures, and the one read of them all."""

from collections.abc import Callable, Iterable, Mapping

from flask import Flask

from tests.figures import (
    balances,
    bank,
    cards,
    cash,
    grid_cells,
    lines,
    loan_payments,
    outstanding,
    pages,
    past_days,
    paychecks,
    plans,
    spending,
    statements,
)
from tests.figures.names import NothingMeasured, figure_name, figure_text
from tests.figures.owners import Owner, scenario_holders, signed_in_owner

#: What a family is: given an owner, each of its figures as the parts of a name
#: (:func:`.names.figure_name`) and a value (:func:`.names.figure_text`).
Family = Callable[[Owner], Iterable[tuple[tuple, object]]]

#: Every family, by the word its figures' names begin with.
FAMILIES: "Mapping[str, Family]" = {
    "balance": balances.read,
    "cash": cash.read,
    "paycheck": paychecks.read,
    "cell": grid_cells.read,
    "line": lines.read,
    "income": statements.read_income,
    "sheet": statements.read_sheets,
    "loan": loan_payments.read,
    "plan": plans.read,
    "bank": bank.read,
    "spending": spending.read,
    "past": past_days.read,
    "outstanding": outstanding.read,
    "card": cards.read,
    "page": pages.read,
}


def read_figures(app: Flask, families: "Mapping[str, Family]") -> "dict[str, str]":
    """Return every figure of every owner, by name.

    Each family is read in an app context of its own, so none reads what another left behind.
    What a family raises is raised here: a figure that cannot be read ends the run.

    Args:
        app: The application, its strong session protection and its rate limits off, which a
            forged sign-in and this many requests need (``read.py``).
        families: The families to read, by word: :data:`FAMILIES`, or a test's own.

    Raises:
        NothingMeasured: No user holds a scenario, a family found no figure for any of them,
            or two figures took one name.
    """
    holders = scenario_holders(app)
    figures = {
        figure_name("owner", user_id, "scenario"): "held" if holds else "none"
        for user_id, holds in holders.items()
    }
    owners = [signed_in_owner(app, user_id) for user_id, holds in holders.items() if holds]
    if not owners:
        raise NothingMeasured("no user holds a scenario")
    for word, read in families.items():
        before = len(figures)
        for owner in owners:
            with app.app_context():
                for parts, value in read(owner):
                    name = figure_name(word, *parts)
                    if name in figures:
                        raise NothingMeasured(f"two figures are named {name}")
                    figures[name] = figure_text(value)
        if len(figures) == before:
            raise NothingMeasured(f"the family {word} found no figure")
    return figures
