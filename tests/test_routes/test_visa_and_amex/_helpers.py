"""How the cards here are added and paid, for the set-up and the tests alike."""

from datetime import date

from app.extensions import db
from app.services import transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_services.test_due_date_repeat_read_pass import _card, _payment

_JAN_3 = date(2026, 1, 3)
_JAN_27 = date(2026, 1, 27)


def _another(client, seed_user, name, due_day):
    """A card of *seed_user*'s added on Jan 3, due on *due_day*."""
    with _later(client, _JAN_3):
        card = _card(seed_user, name, due_day=due_day)
        db.session.commit()
    return card


def _paying(client, seed_user, card, starts_on=_JAN_27):
    """$200.00 to *card* on each due date from *starts_on*, set up on Jan 3."""
    with _later(client, _JAN_3):
        template = _payment(seed_user, card, starts_on=starts_on)
        transfer_recurrence.generate_for_template(
            template,
            GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id)),
            seed_user["scenario"].id,
        )
        db.session.commit()
    return template
