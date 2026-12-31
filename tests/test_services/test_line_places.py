"""An item's places: which of them an end typed today may stop (step#5218, step#1253)."""

from datetime import date

import pytest

from app.services.balance_at import BalanceContext
from app.services.line_places import DefinitionLine
from tests._definition_edits import delete_by_its_popover
from tests._held_clock import signed_in_on
from tests._recurring_items import monthly_item, row_answering
from tests._test_helpers import rebuild_calendar

_JAN_19 = date(2026, 1, 19)


@pytest.mark.parametrize("kind", ["bill", "transfer"])
@pytest.mark.parametrize("due", [date(2026, 1, 18), _JAN_19])
@pytest.mark.parametrize("going", [(True, 2), (False, 1)])
def test_a_deleted_month_is_judged_by_the_paycheck_that_would_pay_it(
    auth_client, seed_user, kind, due, going,
):
    """**None whose paycheck has ended**, asked on Jan 19, a payday and a bank holiday.

    Paid each Monday, January's is deleted.  Due that day or on the Sunday before it, it would
    leave Jan 12's paycheck on Friday, Jan 16, which has ended, so February's is the first an end
    may stop.  Going the day after, it would leave Jan 19's on Tuesday, so it is the first itself.
    """
    before, first = going
    rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), 9, 7)
    with signed_in_on(auth_client, _JAN_19):
        item = monthly_item(seed_user, kind, due, before=before)
        delete_by_its_popover(auth_client, row_answering(item, due))
        line = DefinitionLine.of(item, BalanceContext.build(item.user_id), _JAN_19)
        assert line.end_may_stop_from() == first
