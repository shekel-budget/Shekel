"""
Shekel Budget App -- Recurring route package: a definition's rows NO SCHEDULE WROTE

What happens to the ``budget.transactions`` rows somebody added to a
:class:`~app.models.transaction_template.TransactionTemplate`
when the definition is edited.  The sibling module
:mod:`app.routes.templates.crud` owns the definition itself, and the rows its
schedule wrote are reached through the maintain pass
(``regenerate_or_conflict_chooser``).  That pass reads none of these
(``TemplateRowSelector.its_to_keep``, task#8006) and never runs for a
definition with no rule, which names no occurrence and would have it RETIRE every
record-free row (defect **D16**).  This module is the other way its rows are brought into
line: the transaction twin of :mod:`app.routes.transfers._instances`'s
propagation half (plan step ``balance:X-bi-7a``, ruling **R-BAL20**).

**The act itself is :mod:`app.services.definition_edit`'s since plan step
``balance:X-bi-7b``** -- which rows are the definition's to speak to
(``unruled_live_rows``) and the engine's write
(``recurrence_engine.propagate_to_unruled_definition``) -- so the grid
popover, the second door that lands an edit on a one-off's definition
(ruling **R-BAL23**), calls the same body.  What stays here is the
FLASHING, which is a route's job.

Route-layer module (leading underscore = route-internal) rather than a
service because it consumes Flask ``flash``; ``CLAUDE.md::Architecture`` keeps
services isolated from Flask globals.
"""

from app.services import definition_edit
from app.routes._retained_notice import flash_retained_notice


def propagate_to_non_repeating_rows(template, *, refiled: bool) -> None:
    """Push a definition's edited fields onto the rows no schedule wrote, and say what stayed.

    :func:`app.services.definition_edit.propagate_to_unruled_rows` with this
    door's report: the rows the engine RETAINED are named in a flash, exactly
    as the maintain pass reports its own.  For a TRANSACTION definition that
    set is empty since plan step ``credit_card:CC-5-2`` (ruling **R-CC36**:
    a row holding records follows its definition's account move and its
    purchases stay on their own accounts); the report is kept in the shape
    the transfer twin's door still fills.

    Args:
        template: The updated ``TransactionTemplate``, its new field values
            already applied.
        refiled: Whether the edit changed its category.
    """
    flash_retained_notice(
        definition_edit.propagate_to_unruled_rows(template, refiled=refiled),
    )


__all__ = [
    "propagate_to_non_repeating_rows",
]
