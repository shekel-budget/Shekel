"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_loan_recurrence_sync.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

from datetime import date

from app.services.recurrence import (
    EMPTY,
    INDEFINITE,
    ClosesOn,
    DerivedStop,
    Empty,
    Indefinite,
    resolved_recurrence,
)
from app.services.loan_recurrence_sync import loan_payment_window


def _window(template, ctx):
    """Ask the resolver about *template*, the way the composed door does.

    :func:`~app.services.loan_recurrence_sync.loan_payment_window` takes the
    definition's RESOLVED recurrence since plan step R7d-d rather than
    resolving the rule itself -- the door resolves it once to build the value
    and hands that down, so the EMPTY comparison reads the walk's first
    occurrence and never the stored column.  This is the same two-line
    composition ``recurring_definition.resolved_definition`` makes, held here
    so every case below asks the production question in the production shape.

    Args:
        template: A definition that carries a rule.  One that does not is the
            door's ``None`` ("does not repeat") and never reaches the resolver;
            ``test_recurring_definition`` holds that.
        ctx: The read pass.

    Returns:
        The resolver's answer.
    """
    return loan_payment_window(
        template,
        resolved_recurrence(template.recurrence_rule, ctx.calendar()),
        ctx,
    )


#: One instance of each window shape, so immutability is asserted over the
#: WHOLE set rather than over three hand-written examples.  Held total by
#: ``TestTheWindowShapesAreValues.test_every_concrete_shape_is_sampled``.
_WINDOW_SAMPLES: dict[type[DerivedStop], DerivedStop] = {
    ClosesOn: ClosesOn(on=date(2029, 2, 22)),
    Indefinite: INDEFINITE,
    Empty: EMPTY,
}
