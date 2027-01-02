"""
Shekel Budget App -- Category Service

Shared queries over ``budget.categories``, and the one act that makes a category
nobody asked for (:func:`category_named`).  Flask-isolated per the
project architecture rule (``CLAUDE.md`` Architecture section): takes
plain data (a user id), returns plain SQLAlchemy objects, never imports
``request``/``session``.  The caller owns the surrounding transaction.
"""

from app.extensions import db
from app.models.category import Category


def list_active_categories(user_id: int) -> list[Category]:
    """Return a user's active categories, in no order.

    Read by the routes that render a category picker, directly or through
    :func:`list_categories_for_edit` (the grid's Add Transaction modal is the
    exception: ``grid.page`` filters its own list of every category).  Each
    loop that draws them sorts them, as every dropdown of names is sorted
    (``tests/test_arch/test_every_dropdown_is_drawn_a_to_z.py``): the database
    compares text by byte, so no order it gave would be A to Z.
    Archived categories (``is_active = False``) are excluded because
    they are not selectable targets for new rows.

    Args:
        user_id: ``auth.users.id`` of the owner whose categories to list.

    Returns:
        The owner's active :class:`Category` rows.
    """
    return (
        db.session.query(Category)
        .filter_by(user_id=user_id, is_active=True)
        .all()
    )


def list_categories_for_edit(
    user_id: int, own: Category | None,
) -> list[Category]:
    """Return what an EDIT form's category picker offers: active, plus its own.

    The owner's active categories (:func:`list_active_categories`), with the
    edited record's OWN category appended when it is not among them, which
    for a category the owner holds means it is archived.  A ``<select>``
    whose stored value is missing submits its FIRST option, so a form built
    from the active list alone re-files a record whose category was archived
    under whichever category is listed first on an untouched save, or under none
    where the first option is "None", as a transfer's is.  The archived
    category is offered only to keep: it is not a target a new record can
    pick, so the create forms still read :func:`list_active_categories`.

    One producer for the four edit pages that offer it: the recurring bill's
    (``templates.edit_template``, task#3267), a placed row's popover
    (``transactions.forms.render_full_edit``), and, since step#5160 and
    step#6229, a transfer's popover (``transfers.forms.render_full_edit``) and
    its recurring form (``transfers.templates.edit_transfer_template``).

    Args:
        user_id: ``auth.users.id`` of the owner whose categories to list.
        own: The edited record's category, or ``None`` for a record that has
            none yet.

    Returns:
        The active categories, and *own* when it is not among them.
    """
    categories = list_active_categories(user_id)
    if own is not None and own not in categories:
        categories.append(own)
    return categories


def held_category(user_id: int, group_name: str, item_name: str) -> Category | None:
    """Return *user_id*'s ``group_name: item_name`` category, or ``None`` where they have none.

    For a page that says what :func:`category_named` would file under, and makes nothing.  One
    they archived is returned too.

    Args:
        user_id: The owner.
        group_name: The category's group.
        item_name: Its name within the group.
    """
    return (
        db.session.query(Category)
        .filter_by(user_id=user_id, group_name=group_name, item_name=item_name)
        .one_or_none()
    )


def category_named(user_id: int, group_name: str, item_name: str) -> Category:
    """Return *user_id*'s ``group_name: item_name`` category, made where they have none.

    For an act that files what it makes under a category of its own and asks for none: a new
    salary's paycheck (``Income: Salary``), and the refunds counted from the Taxes tab
    (step#7648).  One they archived is used as it stands.

    Args:
        user_id: The owner.
        group_name: The category's group.
        item_name: Its name within the group.

    Returns:
        The :class:`Category`, flushed where it was made, so it has an id to file under.
    """
    existing = held_category(user_id, group_name, item_name)
    if existing is not None:
        return existing
    category = Category(user_id=user_id, group_name=group_name, item_name=item_name)
    db.session.add(category)
    db.session.flush()
    return category
