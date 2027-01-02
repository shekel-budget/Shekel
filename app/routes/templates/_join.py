"""
Shekel Budget App -- Recurring route package: the page that asks before joining two rows

ruling#8003 ("4B").  A save that gives an item a name its owner has already is asked about on a
page of its own (a Decision on step#6532): what each row is, what the joined one says, a button
that joins them, and a box for another name.  Nothing is saved as it is drawn.  Everything typed
goes back with either button, so the same save is made again with the answer, by the door that
asked.  Where the two cannot be joined (:meth:`~app.services.item_join.Join.refusal`) the page
says why, links to the other row, and keeps the box.

Three doors ask: the form that adds a recurring item (:mod:`app.routes.templates._create`), the
one that edits it (:mod:`app.routes.templates._edit`) and the page that renames a whole row of
one-time purchases (:mod:`app.routes.templates.whole_row`).

Route-layer module (leading underscore = route-internal): it reads the request and renders.
"""

from dataclasses import dataclass
from datetime import date

from flask import render_template, request, url_for

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.routes._leftover_answer import current_payday
from app.routes._recurrence_conflict_chooser import what_was_sent
from app.services import definition_edit
from app.services.balance_at import BalanceContext
from app.services.item_join import Join, join_for
from app.services.item_of_a_name import ItemName
from app.services.money_writer import HandEdit
from app.services.recurrence import RecurrenceDescription
from app.services.recurring_definition import resolved_definition
from app.services.recurring_view import described
from app.utils.dates import display_today

#: What the page's Join button sends: the id of the item it asked about, so that a yes to one
#: row is never a yes to another that has taken the name since.
JOIN_WITH = "join_with"


@dataclass(frozen=True)
class _RowShown:
    """One of the two rows, as the page describes it.

    Attributes:
        item: The item.
        repeats: How it repeats, or ``None`` for one that does not.
        purchases: How many rows a one-time one holds, paid ones too; 0 for one that repeats.
    """

    item: TransactionTemplate
    repeats: RecurrenceDescription | None
    purchases: int

    @classmethod
    def of(cls, item: TransactionTemplate, ctx: BalanceContext) -> "_RowShown":
        """Return *item* as the page describes it."""
        return cls(
            item=item,
            repeats=described(item.recurrence_rule, resolved_definition(item, ctx)),
            purchases=0 if item.recurs else definition_edit.purchases_in(item),
        )


@dataclass(frozen=True)
class _JoinedShown:
    """What the joined row will say, as the page lists it.

    Attributes:
        row: The one that stays, whose schedule and companion answer it keeps.
        answer_id: What it will say happens to money left over, a ``ref.leftover_answers`` id.
        answer_from: The first paycheck it says so in, where earlier ones keep another answer.
        purchases: How many rows it takes from the other.
    """

    row: _RowShown
    answer_id: int
    answer_from: date | None
    purchases: int

    @classmethod
    def of(cls, join: Join, row: _RowShown, this_payday: date) -> "_JoinedShown":
        """Return what *join* makes of *row*, the one that stays."""
        kept, setting = join.stays.leftover_setting, join.setting
        return cls(
            row=row,
            answer_id=kept.answer_on(max(join.since, this_payday)),
            answer_from=None if setting == kept else join.since,
            purchases=len(join.purchases),
        )


def join_asked_for(saved: TransactionTemplate, called: ItemName) -> Join | None:
    """Return the join a save of *saved* asks for, or ``None`` where the name is free.

    Args:
        saved: The owner's item, as the save leaves it but for a name not written yet.
        called: What makes it the one of its name once saved.
    """
    return join_for(
        saved, called,
        this_payday=current_payday(
            BalanceContext.build(saved.user_id).calendar(), display_today(),
        ),
    )


def join_or_ask(join: Join, name: str, *, cancel: str) -> str | None:
    """Make *join* where its owner has said yes to it, or return the page that asks.

    Args:
        join: The two items.
        name: The name the save gives its item, which the box opens on.
        cancel: Where Cancel goes: nothing has been saved.

    Returns:
        ``None`` once the two are one row, for the door to commit.  Otherwise the page, the
        whole save rolled back.
    """
    refusal = join.refusal()
    if refusal is None and request.form.get(JOIN_WITH) == str(join.there.id):
        with HandEdit.before(join.goes):
            join.make()
        return None
    ctx = BalanceContext.build(join.saved.user_id)
    this_payday = current_payday(ctx.calendar(), display_today())
    there, saved = _RowShown.of(join.there, ctx), _RowShown.of(join.saved, ctx)
    sent = what_was_sent(request.form)
    sent.pop(JOIN_WITH, None)
    sent.pop("name", None)
    page = render_template(
        "templates/join_rows.html",
        name=name, there=there, saved=saved, refusal=refusal,
        joined=None if refusal is not None else _JoinedShown.of(
            join, there if join.stays is join.there else saved, this_payday,
        ),
        sent=sent, join_with=JOIN_WITH, action_url=request.path, cancel_url=cancel,
        there_url=url_for(
            "templates.edit_template" if join.there.recurs else "templates.rename_row_form",
            template_id=join.there.id,
        ),
    )
    db.session.rollback()
    return page


def settle_the_name(saved: TransactionTemplate) -> str | None:
    """Join a recurring item to the one that has its name, or ask, once the save has written it.

    The last act of a save before its commit, so the page says what the whole save leaves.

    Args:
        saved: The item, written and its rows with it.

    Returns:
        ``None`` where the save may be committed; otherwise the page, nothing saved.
    """
    join = join_asked_for(saved, ItemName.of(saved))
    if join is None:
        return None
    return join_or_ask(join, saved.name, cancel=url_for("templates.list_templates"))


__all__ = ["JOIN_WITH", "join_asked_for", "join_or_ask", "settle_the_name"]
