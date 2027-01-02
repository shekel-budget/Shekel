"""
Shekel Budget App -- Recurring route package: renaming a whole row of one-time purchases

A name or category typed on one purchase moves that purchase alone (step#6532), so the row it is
in is renamed here: every purchase in it, paid ones too, and whatever is added to it later.  **A
name another row has asks whether to join them** (:mod:`app.routes.templates._join`).  A
row that repeats is renamed on its own edit form
(:func:`~app.routes.templates.crud.edit_template`), which this page sends it to, and a card's own
Cash back, Interest or Fees from one of its rows on the grid
(:func:`~app.routes.templates._edit.card_item_refusal`).
"""

import logging
from dataclasses import replace

from flask import Response, abort, flash, redirect, render_template, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user

from app.models.category import Category
from app.models.transaction_template import TransactionTemplate
from app.routes._commit_helpers import (
    STALE_EDITING_MESSAGE,
    StaleConflictContext,
    commit_or_handle_stale,
    handle_stale_form_conflict,
)
from app.routes._form_errors import load_form_or_redirect
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._bp import templates_bp
from app.routes.templates._edit import card_item_refusal
from app.routes.templates._join import join_asked_for, join_or_ask
from app.schemas.validation import RowRenameSchema
from app.services import category_service, definition_edit
from app.services.item_join import Join
from app.services.item_of_a_name import ItemName
from app.services.money_writer import HandEdit
from app.utils.auth_helpers import get_or_404, require_owner

logger = logging.getLogger(__name__)

_rename_schema = RowRenameSchema()


def _the_row(template_id: int) -> TransactionTemplate | ResponseReturnValue:
    """Return the one-time item to rename, or where its name is changed instead.

    Args:
        template_id: The item's id.  One that is not the owner's is a 404.
    """
    item = get_or_404(TransactionTemplate, template_id)
    if item is None:
        abort(404)
    if item.recurs:
        return redirect(url_for("templates.edit_template", template_id=template_id))
    return card_item_refusal(item) or item


def _join_the_row(
    join: Join, name: str, stale: StaleConflictContext,
) -> ResponseReturnValue:
    """Put a renamed row's purchases in the row that has the name, or ask first.

    Args:
        join: The two rows.
        name: The name typed.
        stale: What to answer where another save got there first.
    """
    was, now = join.saved.name, join.there.name
    asked = join_or_ask(join, name, cancel=url_for("grid.index"))
    if asked is not None:
        return asked
    conflict = commit_or_handle_stale(stale)
    if conflict is not None:
        return conflict
    logger.info("user_id=%d joined a row of purchases to another", current_user.id)
    flash(f"'{was}' is now in the '{now}' row.", "success")
    return redirect(url_for("grid.index"))


@templates_bp.route("/templates/<int:template_id>/rename", methods=["GET"])
@require_owner
def rename_row_form(template_id: int) -> ResponseReturnValue:
    """Display the form that renames a whole row of one-time purchases."""
    item = _the_row(template_id)
    if not isinstance(item, TransactionTemplate):
        return item
    return render_template(
        "templates/whole_row_form.html",
        item=item,
        purchases=definition_edit.purchases_in(item),
        categories=category_service.list_categories_for_edit(
            current_user.id, item.category,
        ),
    )


@templates_bp.route("/templates/<int:template_id>/rename", methods=["POST"])
@require_owner
def rename_row(template_id: int) -> ResponseReturnValue:
    """Give a row of one-time purchases another name or category, each of them with it."""
    item = _the_row(template_id)
    if not isinstance(item, TransactionTemplate):
        return item
    form = RedirectTarget("templates.rename_row_form", {"template_id": template_id})
    data = load_form_or_redirect(_rename_schema, form)
    if isinstance(data, Response):
        return data
    stale = StaleConflictContext(
        logger=logger, log_label="rename_row", log_id=template_id,
        flash_message=STALE_EDITING_MESSAGE.format(noun="row"), redirect=form,
    )
    drawn_at = data.pop("version_id")
    if item.changed_since(drawn_at):
        return handle_stale_form_conflict(
            stale, submitted=drawn_at, current=item.version_id,
        )
    category_id = data.get("category_id", item.category_id)
    if category_id is not None and get_or_404(Category, category_id) is None:
        abort(404)
    join = join_asked_for(
        item, replace(ItemName.of(item), category_id=category_id, name=data["name"]),
    )
    if join is not None:
        return _join_the_row(join, data["name"], stale)
    was = item.name
    by_hand = HandEdit.before(item)
    refiled = category_id != item.category_id
    definition_edit.apply_fields(item, data)
    definition_edit.propagate_to_unruled_rows(item, refiled=refiled)
    by_hand.record()
    conflict = commit_or_handle_stale(stale)
    if conflict is not None:
        return conflict
    logger.info("user_id=%d renamed the row of item %d", current_user.id, template_id)
    flash(
        f"'{was}' is now '{item.name}'." if was != item.name else f"'{item.name}' is saved.",
        "success",
    )
    return redirect(url_for("grid.index"))
