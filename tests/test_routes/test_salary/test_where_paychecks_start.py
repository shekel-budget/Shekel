"""Where a new salary profile's paychecks start: ruling#4132 and ruling#4245.

Plan step R7f.  A new profile's paycheck rule starts on the LATER of the day it
is created and its first pay entry's payday
(``salary.profiles._paycheck_starts_on``), which the every-paycheck cadence
resolves to the paycheck containing it.  Until R7f it started at the
schedule's opening payday and wrote a paycheck into every pay period the owner
had, closed ones included.

Today is frozen at 2026-03-20 (this package's conftest), inside the paycheck
of 2026-03-13 in ``seed_periods``: paydays every 14 days from 2026-01-02
through 2026-05-08, so five ended before today's (01-02, 01-16, 01-30, 02-13,
02-27) and the next payday is 2026-03-27, the latest first payday the create
door takes (``salary_paydays.payday_refusal_for_door``).  Each case creates a
profile through the form as the page renders it and reads the rule's stored
first occurrence and every paycheck row the create wrote, with its account.
"""

from datetime import date

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._salary_forms import create_through_the_form

#: The paydays of ``seed_periods`` from today's paycheck on: 2026-03-13 holds
#: the frozen 2026-03-20, and 2026-05-08 is the last saved payday.
_FROM_TODAYS_PAYCHECK = (
    date(2026, 3, 13), date(2026, 3, 27), date(2026, 4, 10),
    date(2026, 4, 24), date(2026, 5, 8),
)


def _created(auth_client, seed_user, first_payday):
    """Create a profile whose first pay entry is *first_payday*, and read where it starts.

    Args:
        auth_client: The signed-in test client.
        seed_user: The ``seed_user`` fixture dict.
        first_payday: The first pay entry's payday, as typed (an ISO string).

    Returns:
        ``(the rule's stored starts_on, [(occurs_on, account_id), ...])``,
        the rows sorted, for the template the profile files through.
    """
    assert display_today() == date(2026, 3, 20), (
        "this package's conftest freezes today at 2026-03-20"
    )
    profile = create_through_the_form(
        auth_client, seed_user, "2884.62", first_payday,  # $75,000.00 / 26
    )
    written = (
        db.session.query(Transaction)
        .filter_by(template_id=profile.template_id, is_deleted=False)
        .all()
    )
    return (
        profile.template.recurrence_rule.newest.starts_on,
        sorted((row.occurs_on, row.account_id) for row in written),
    )


class TestWhereANewProfilesPaychecksStart:
    """The rule starts on the later of today and the first payday typed."""

    @pytest.mark.usefixtures("seed_periods")
    def test_todays_payday_starts_at_todays_paycheck(self, app, auth_client, seed_user):
        """First payday 03-13, the form's default: paychecks from 03-13 on.

        Input: the first pay entry on 2026-03-13, the payday of the paycheck
        holding today (the create form's default, ruling R-SAL90).
        Expected: the rule starts 2026-03-13 and the profile writes one
        paycheck into each of the five periods from 03-13 to 05-08, into the
        seeded checking account, and none into the five that ended before
        today.
        Why: the later of today (03-20) and 03-13 is today, which the cadence
        resolves to 03-13 (ruling#4132).  Until plan step R7f the rule
        started at the schedule's opening and wrote all ten: five paychecks
        already received, each landed by the projection on tomorrow as
        income still to come.
        """
        with app.app_context():
            assert _created(auth_client, seed_user, "2026-03-13") == (
                date(2026, 3, 13),
                [
                    (payday, seed_user["account"].id)
                    for payday in _FROM_TODAYS_PAYCHECK
                ],
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_an_older_stubs_payday_backdates_nothing(self, app, auth_client, seed_user):
        """First payday 02-27, a paycheck that has ended: paychecks still from 03-13 on.

        Input: the first pay entry on 2026-02-27, the payday of the last
        paycheck that ended before today (an owner typing their latest stub).
        Expected: the rule starts 2026-03-13 and writes the same five
        paychecks as the form's default, none on 02-27.
        Why: the later of today (03-20) and 02-27 is today.  A rule started on
        the typed payday alone (the option ruling#4245 rejected as C)
        starts 02-27 and writes the 02-27 paycheck, one already received.
        """
        with app.app_context():
            assert _created(auth_client, seed_user, "2026-02-27") == (
                date(2026, 3, 13),
                [
                    (payday, seed_user["account"].id)
                    for payday in _FROM_TODAYS_PAYCHECK
                ],
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_the_next_payday_starts_there(self, app, auth_client, seed_user):
        """First payday 03-27, the next one: paychecks from 03-27 on, none in today's.

        Input: the first pay entry on 2026-03-27, the owner's next payday,
        which an owner starting a new job types.
        Expected: the rule starts 2026-03-27 and writes the four paychecks
        from 03-27 to 05-08, none into today's paycheck (03-13).
        Why: the later of today (03-20) and 03-27 is 03-27
        (ruling#4245).  A rule started on today alone (ruling#4132 as it
        stood) starts 03-13 and writes a 03-13 paycheck the owner said is not
        paid, priced at the first entry (ruling R-SAL59) and counted
        tomorrow: $2,884.62 gross of income that never comes.
        """
        with app.app_context():
            assert _created(auth_client, seed_user, "2026-03-27") == (
                date(2026, 3, 27),
                [
                    (payday, seed_user["account"].id)
                    for payday in _FROM_TODAYS_PAYCHECK[1:]
                ],
            )
