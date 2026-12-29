"""The owner changes something by hand, below the page that saves it.

Undoing a match keeps what it made where he has changed it (step#7253), and the page is what
says so: a service called alone is the app's own write.  A case whose subject is the undo, and
not the page, makes his change with this.
"""

from app.extensions import db
from app.services import transfer_service
from app.services.money_writer import HandEdit


def saved_by_hand(transfer, **fields):
    """Save *fields* on *transfer* as its popup does, and commit."""
    with HandEdit.before(transfer):
        transfer_service.update_transfer(transfer.id, transfer.user_id, **fields)
    db.session.commit()
