"""
Shekel Budget App -- Transfer Service: an item's transfers when its repeat starts or stops

A transfer nobody gave a day is known by its item and its paycheck, and one its repeat
dated by the date it answers (step#6536).  So the edit that starts a repeat, and the one
that stops it, says of the transfers already there which of the two they are.  The day
each one shows is the same before and after.

Flask-isolated like the rest of the package: ORM rows in, no ``request`` / ``session``.
Does not flush or commit; the caller owns the transaction.
"""

from sqlalchemy.orm import Query

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.one_off import PlacedDates, state_the_days_shown


def _transfers_of(template: TransferTemplate) -> "Query[Transfer]":
    """Return every transfer of *template*, whatever its state."""
    return (
        db.session.query(Transfer)
        .filter(Transfer.transfer_template_id == template.id)
        .order_by(Transfer.id)
    )


def date_transfers_of_a_new_repeat(template: TransferTemplate) -> None:
    """Give every transfer of *template*, which now repeats, the day it shows.

    :func:`~app.services.one_off.state_the_days_shown` says why.  The bill's twin is
    ``definition_edit.date_rows_of_a_new_repeat``.

    Args:
        template: The definition a repeat was just authored onto, its transfers not yet
            read by the pass that follows.
    """
    state_the_days_shown(_transfers_of(template))


def undate_transfers_of_a_stopped_repeat(template: TransferTemplate) -> None:
    """Let each transfer of *template* due on its payday follow its paycheck again.

    **The repeat gave it that day, not its owner** (a Decision on step#6536), so once
    nothing repeats a later move takes it to its new paycheck's first day.  $100 due Dec
    18 is left behind for its note; moved to the paycheck starting Jan 1 it is due Jan 1,
    at the price of that day.  A payday typed on it before it repeated cannot be told
    from that, and goes too.

    **The occurrence it answered stays** until it moves, so a repeat added back does not
    plan a paid transfer again.  One answering none was dated by no repeat, and one due
    on any other day would show another day without it: both keep theirs.

    Args:
        template: The definition whose repeat was removed, the pass that follows done: it
            writes back the day each transfer it keeps shows.
    """
    for xfer in _transfers_of(template).filter(Transfer.occurs_on.is_not(None)):
        shown_without_it = PlacedDates(None, xfer.on_card_from).shown_in(xfer.payday)
        if xfer.stated_due_date == xfer.payday == shown_without_it:
            xfer.stated_due_date = None
