"""An envelope whose account changes on a later day, asked about by a statement line.

Step#5218, its task#7044 (a Decision on the card).  A line of Checking's statement is offered an
envelope while it is on Checking today or later, and a purchase put in a paycheck takes the
account the envelope is on then.  Before, the account typed for a later day was read at once.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from app.services.definition_accounts import NO_GOALS, accounts_of, moved, write_accounts
from app.services.statement_match import PurchaseCreation
from app.services.statement_match._offerable import offerable_templates
from app.utils.dates import display_today
from tests._filed_lines import a_one_off_envelope, add_purchase
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_later_period, create_account_of_type, restate_account_opening


_ONE_DAY = timedelta(days=1)


def _another_account(seed_user, opened_on):
    """A second checking account, "Joint", its books opened on *opened_on*."""
    return create_account_of_type(
        seed_user, db.session, "Checking", "Joint",
        anchor_balance=Decimal("0.00"), observed_on=opened_on,
    )


def _moves_to(definition, account, starts: date):
    """Move *definition* to *account* from *starts*, as its edit form writes it."""
    accounts = accounts_of(definition)
    write_accounts(definition, moved(
        accounts, accounts.newest._replace(account_id=account.id), starts,
    ), NO_GOALS)
    db.session.commit()


class TestWhichStatementIsOfferedIt:
    """An envelope is offered to the statement of each account it is on today or later."""

    def _offered_to(self, seed_user, starts):
        """Whether Checking's statement and Joint's are offered one moved to Joint on *starts*."""
        joint = _another_account(seed_user, seed_user["bootstrap_period"].start_date)
        definition = a_one_off_envelope(seed_user).template
        _moves_to(definition, joint, starts)
        return [
            definition.id in offerable_templates((account.id,))
            for account in (seed_user["account"], joint)
        ]

    def test_one_that_moves_tomorrow(self, seed_user):
        """Both: today's purchases are on Checking, and tomorrow's on Joint."""
        assert self._offered_to(seed_user, display_today() + _ONE_DAY) == [True, True]

    def test_one_that_moved_today(self, seed_user):
        """Joint's alone."""
        assert self._offered_to(seed_user, display_today()) == [False, True]


def test_a_purchase_goes_in_the_account_of_its_own_paycheck(seed_user):
    """Checking's purchase is put in the envelope, which moves to Joint tomorrow.

    Joint's books open after the purchase, so an envelope made for it on Joint is refused.
    """
    placed = a_one_off_envelope(seed_user, name="Corner Market")
    paycheck = a_later_period(seed_user)
    joint = _another_account(seed_user, paycheck.start_date + _ONE_DAY)
    # The helper opens every account's books before the calendar.
    restate_account_opening(db.session, joint, paycheck.start_date + _ONE_DAY)
    _moves_to(placed.template, joint, display_today() + _ONE_DAY)
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-31.56", posted_on=paycheck.start_date,
        description="POINT OF SALE (Corner Market)", merchant="Corner Market",
    )
    db.session.flush()

    add_purchase(
        seed_user, PurchaseCreation(line_id=line.id, template_id=placed.template_id),
    )

    made = db.session.query(Transaction).filter_by(
        template_id=placed.template_id, pay_period_id=paycheck.id,
    ).one()
    assert made.account_id == seed_user["account"].id
