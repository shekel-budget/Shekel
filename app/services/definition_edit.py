"""
Shekel Budget App -- Editing a transaction DEFINITION, and its rows following

**The ONE act that applies an edit to a ``budget.transaction_templates`` row
and brings the rows it names into line.**  A pure move (plan step
``balance:X-bi-7b``, leaf 7b-2) of two route-layer bodies into the service
tier, so that a SECOND door -- the grid popover, which lands a one-off's
name, category and flags on its definition under ruling **R-BAL23** -- can
call the same act rather than be written against the first door's body.  A
door written against another door's BODY inherits its write and none of its
refusals; :mod:`app.services.definition_delete` records that lesson for the
delete, and this module is its twin for the edit.

**Two halves, and only the second asks who wrote a row.**

1. :func:`apply_fields` writes the allowlisted fields onto the definition
   and propagates a changed NAME onto EVERY row it names -- settled,
   overridden and hidden rows included.  Moved whole from
   ``routes/templates/crud._apply_fields_and_propagate_rename``.
2. :func:`propagate_to_unruled_rows` is how a definition's other
   fields -- account, category, type --
   reach the rows NO SCHEDULE WROTE, which no pass regenerates: every row of a
   one-time item (a regeneration with no rule names no occurrence and would
   RETIRE each that holds no record, defect **D16**), and a purchase somebody
   added to one that repeats (task#8006).  Which rows are the definition's to
   speak to is decided here
   (:func:`unruled_live_rows`, moved whole from
   ``routes/templates/_instances.non_repeating_live_rows``) and what to
   write is the engine's
   (``recurrence_engine.propagate_to_unruled_definition``), the split the
   transfer twin drew after an adversarial review of plan step R10-b
   measured a route applying a definition unconditionally.  **A one-time
   item's changed CATEGORY goes to every row besides, as a changed name does**
   (:func:`_file_every_row`, step#6229).  What
   happens to money left over, the companion flag and whether the owner pays it
   by hand need no propagation at all: ``Transaction.tracks_purchases``,
   ``visible_to_companion`` and :mod:`~app.services.hand_paid_bills` read the
   definition for every row it names.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows and plain data
in, plain data out, no Flask import.  It MUTATES and does NOT commit -- the
caller owns the unit of work, and the FLASHING a door does with the retained
ids stays in the route (``routes/templates/_instances``).
"""

from app.extensions import db
from app.models.transaction import Transaction
from app.services import recurrence_engine
from app.services.definition_accounts import NO_GOALS, left_by, write_accounts
from app.utils.balance_predicates import is_projected_clause


# The definition's OWN fields an edit may write back via ``setattr``, scoped
# to exactly the keys ``TemplateUpdateSchema`` can deserialize.
#
# ``archived_on`` and ``sort_order`` are deliberately absent: neither is a field
# on the Template schema chain, so the schema's ``unknown = EXCLUDE`` can never
# surface them here.  ``archived_on`` is owned by the dedicated archive /
# unarchive routes, which pair the day with the hiding of the projected
# rows, which an edit does not perform -- allowlisting it would invite a
# future schema field to silently archive a definition without that cleanup.
#
# The amount (the form's ``amount``) is absent for the same shape of reason since plan step
# X-au-a: the amount is no longer a bare column but a dated SERIES, and
# ``template_amount_service`` holds its write doors (``open_series`` states the
# first price, ``set_amount`` a change from a day).  A setattr here would write
# an attribute no column holds (plan step X-bp dropped ``default_amount``), so
# the save would state no price and say nothing.
#
# What happens to money left over is absent because it too is dated (step#6530):
# ``leftover_setting_service.save_answer`` is its one writer, stated by a door
# before it calls :func:`apply_fields`.
#
# The account is absent because it is dated too (step#5218): :func:`apply_fields` writes it
# through ``definition_accounts.write_accounts``, its one writer.
EDITABLE_FIELDS = frozenset({
    "name", "category_id", "transaction_type_id", "companion_visible", "paid_by_hand",
    "business_day_before",
})


def apply_fields(template, data) -> None:
    """Apply allowlisted field updates to *template*, propagating a rename.

    Writes every :data:`EDITABLE_FIELDS` key present in *data* onto
    *template*, and the account *data* names for the days it says
    (:func:`~app.services.definition_accounts.left_by`), then propagates a changed name to
    EVERY existing :class:`~app.models.transaction.Transaction` that names this definition
    -- including those hidden while it is archived.

    The rename propagation is load-bearing: ``regenerate_for_template``
    only rewrites non-override rows on or after ``effective_from``, and
    :func:`propagate_to_unruled_rows` reaches only live ones, so historic
    rows, overrides and settled rows would otherwise keep the old label and
    desync every view that renders ``txn.name`` directly (calendar CSV
    export, calendar, companion card, edit form header).  Hidden rows
    are renamed too, so one its un-archive brings back has the current
    name rather than a stale one.  Neither partial unique generation index
    reads ``name``, so a bulk name update cannot trip a constraint.
    Definition ownership is verified by the caller, so ``template_id`` alone
    scopes the update to the current user.

    **The bulk UPDATE autoflushes whatever is dirty**, which is why the
    template edit door states the amount BEFORE calling this: stating it
    afterwards would leave a second dirty write for the commit and bump the
    optimistic-lock counter twice for one edit.

    Args:
        template: The :class:`~app.models.transaction_template.TransactionTemplate`
            being edited.
        data: The schema-loaded payload, by its controls' names; any
            field outside :data:`EDITABLE_FIELDS` and the account is ignored.
    """
    old_name = template.name
    write_accounts(template, left_by(template, data), NO_GOALS)
    for field, value in data.items():
        if field in EDITABLE_FIELDS:
            setattr(template, field, value)

    if template.name != old_name:
        db.session.query(Transaction).filter(
            Transaction.template_id == template.id,
        ).update({"name": template.name}, synchronize_session="fetch")


def unruled_live_rows(template) -> list[Transaction]:
    """Return the rows no schedule wrote that a definition's edit may still rewrite.

    Projected, not hand-edited, not soft-deleted -- the same three conditions
    ``_recurrence_maintain.classify_maintain_work`` uses to decide which rows a
    recurring definition's regeneration may rewrite, over the ones that pass does not
    read (``TemplateRowSelector.its_to_keep``).  A settled row is
    immutable history and an overridden one is a deliberate per-instance
    change; neither follows the definition, here or there, but in its name and
    its category (:func:`apply_fields`, :func:`_file_every_row`).  A one-time item's
    row carries no flag, whatever figure its owner typed on it, since its amount was its
    own before (step#6532); the one that does is the line carry-forward makes beside a
    repeating item's.

    Args:
        template: The :class:`~app.models.transaction_template.TransactionTemplate`,
            repeating or not.

    Returns:
        The matching :class:`~app.models.transaction.Transaction` rows,
        oldest first: a one-off's placed rows, a bank-born envelope's, what was
        added beside a repeating bill.
    """
    return db.session.query(Transaction).filter(
        Transaction.template_id == template.id,
        Transaction.first_due_on.is_(None),
        is_projected_clause(Transaction),
        Transaction.is_override.is_(False),
        Transaction.is_deleted.is_(False),
    ).order_by(Transaction.id).all()


def purchases_in(template) -> int:
    """Return how many purchases a one-time *template*'s row holds, for its rename to say.

    One hidden while it is archived counts: a rename reaches it too (:func:`apply_fields`).

    Args:
        template: The :class:`~app.models.transaction_template.TransactionTemplate`.
    """
    return db.session.query(Transaction).filter(
        Transaction.template_id == template.id,
    ).count()


def _file_every_row(template) -> None:
    """File every row of rule-less *template* under its category, whatever its state.

    **As a rename reaches them** (step#6229): the grid groups a rule-less
    definition's rows by category and name together (ruling **R-BAL34**), so a
    paid, cancelled, overridden or hidden row left behind would split one item
    into two lines, and a paid one was the row the owner had open.  No balance,
    loan or card reads a category, so no figure of money moves.  A card's Cash
    back item, whose rows are paid from birth, is filed by it like any other
    (step#1038, ruling#5812: "all cash back counts under one category he picks
    for the item").

    Through the ORM and not one bulk UPDATE, so each row's version counter
    moves and another tab's page of it, still showing the old category, is
    told it is stale rather than putting it back.

    Args:
        template: The definition, its new category already applied.
    """
    for row in db.session.query(Transaction).filter(
        Transaction.template_id == template.id,
        Transaction.category_id.is_distinct_from(template.category_id),
    ).order_by(Transaction.id):
        row.category_id = template.category_id


def propagate_to_unruled_rows(template, *, refiled: bool) -> list[int]:
    """Push a definition's edited fields onto the rows it holds that no schedule wrote.

    The counterpart of regeneration for the rows no pass regenerates, and the
    reason a definition's category, account or type
    reaches them at all: :func:`apply_fields`
    carries the NAME to every row of every definition, and nothing carried
    the rest.  The engine writes every row it is handed
    (``recurrence_engine.propagate_to_unruled_definition``; through plan step
    ``credit_card:CC-5-1`` it RETAINED a row whose account the definition
    moved and which held the owner's records, an arm ruling **R-CC36**
    retired -- a moved row leaves its purchases where their money moved) and
    answers the rows it left, empty for a transaction definition; the caller
    reports them.

    Args:
        template: The updated
            :class:`~app.models.transaction_template.TransactionTemplate`, repeating or
            not, its new field values already applied.
        refiled: Whether this edit changed the category, which then reaches
            every row of a one-time item (:func:`_file_every_row`).  The DOOR says,
            because only it holds what the owner was shown: a row filed before its item
            was re-filed keeps its category through an edit that says nothing
            about one.  A paid row of an item that repeats keeps its own, whoever wrote
            it: the pass writes no paid row.

    Returns:
        The ids the pass RETAINED, for the door to report.
    """
    retained = recurrence_engine.propagate_to_unruled_definition(
        template, unruled_live_rows(template),
    )
    if refiled and not template.recurs:
        _file_every_row(template)
    return retained


__all__ = [
    "EDITABLE_FIELDS",
    "apply_fields",
    "propagate_to_unruled_rows",
    "purchases_in",
    "unruled_live_rows",
]
