"""A bank line whose day moves after the page was drawn: the press is about the day it showed.

finding#4893, ruling **bank_import:R-BI14**.  A match moves a purchase to the day the bank says it
was made, and undoing it does not put the old day back.  Capital One's card file states that day,
so a later download can state another for a line the app already holds, which is how it moves here.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import pytest
from flask.testing import FlaskClient

from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine
from app.services import entry_service
from tests import _ofx_builder as ofx
from tests._empty import EMPTY_TUPLE
from tests._events import event, matches
from tests._ledger_rows import a_transaction
from tests._made_transfers import a_card
from tests._bank_page import BankPage
from tests.test_routes._reconcile_page import ReconcilePage
from tests.test_routes._statement_upload import upload_statement

_REFUSED = "reviewed against a different day"


@pytest.fixture(name="card")
def _card(seed_user):
    """His card."""
    card = a_card(seed_user)
    db.session.commit()
    return card


@dataclass(frozen=True)
class _Statement:
    """The card's file, which he downloads again after the bank restates the charge's day.

    Attributes:
        client: Who uploads it.
        card: His card.
        made: The day the first one says the charge was made.
        moved: The day the next one says.
    """

    client: FlaskClient
    card: Account
    made: date
    moved: date

    def says(self, day):
        """Upload it saying *day*; its id, posting day and amount are the same each time."""
        posted = self.made + timedelta(days=1)
        answered = upload_statement(
            self.client, self.card.id,
            ofx.build(
                [ofx.line(posted, "-40.00", "CORNER MARKET", made=day, line_id="202600000001")],
                start=self.made - timedelta(days=4), end=posted, balance="-40.00",
                as_of=f"{posted:%Y%m%d}170000.000",
            ),
            source="capital_one_card_ofx", filename="card.ofx",
        )
        assert answered.status_code == 200
        db.session.expire_all()
        return db.session.query(BankStatementLine).one()


@pytest.fixture(name="statement")
def _statement(auth_client, seed_user, card):
    """The charge made five days into the paycheck, and then said to be two days earlier."""
    made = seed_user["bootstrap_period"].start_date + timedelta(days=5)
    return _Statement(auth_client, card, made, made - timedelta(days=2))


def _typed(seed_user, statement, envelope):
    """Type the $40.00 into a new *envelope*, for two days after the bank posted it."""
    row = a_transaction(seed_user, name=envelope, amount="200.00", is_envelope=True)
    purchase = entry_service.create_entry(
        row.id, seed_user["user"].id, entry_service.EntryDetails(
            figure=Decimal("40.00"), description="Corner Market", on_card=True,
            purchased_on=statement.made + timedelta(days=3), card_account_id=statement.card.id,
        ),
    )
    db.session.commit()
    return event(purchase.side.id)


@pytest.fixture(name="purchase")
def _purchase(seed_user, statement):
    """$40.00 at the market on the card, in Groceries."""
    return _typed(seed_user, statement, "Groceries")


def test_a_yes_to_the_old_day_is_refused(auth_client, card, statement, purchase):
    """Nothing is recorded and the purchase keeps the day he typed.

    The line comes back with the bank's new day, and the Yes on it moves the purchase there.
    """
    made, moved = statement.made, statement.moved
    line = statement.says(made)
    page = BankPage.opened(auth_client, card)
    statement.says(moved)

    answer = page.press("Yes", line.id)

    (why,) = answer.refusals(line.id)
    assert _REFUSED in why
    assert f"it was shown as {made} and the bank now states {moved}" in why
    assert (matches(), event(purchase.ref).happened_on) == (EMPTY_TUPLE, made + timedelta(days=3))
    assert answer.press("Yes", line.id).ids("done") == [line.id]
    assert event(purchase.ref).happened_on == moved


class TestWhereHePicksIt:
    """A second $40.00 there that day is in Dining, so neither is suggested, and he ticks."""

    @pytest.fixture(autouse=True)
    def _the_other(self, seed_user, statement, purchase):
        """The one in Dining, typed for the same day."""
        assert _typed(seed_user, statement, "Dining").happened_on == purchase.happened_on

    @staticmethod
    def _first(page, line):
        """What ticks the one in Groceries."""
        return {f"rows-{line.id}": [page.page.items(line.id)["Groceries: Corner Market"]]}

    def test_the_list_warns_of_it_however_often_it_is_drawn(
        self, auth_client, card, statement, purchase,
    ):
        """Each tick asks about the day the line shows, so the warning stays until the line is
        drawn again; it went after one tick until task#5055, and the press moved the purchase."""
        line = statement.says(statement.made)
        page = ReconcilePage(auth_client, card)
        page.redraws(line).redraws(line, **self._first(page, line))
        statement.says(statement.moved)

        for _tick in range(3):
            page.redraws(line)
            (why,) = page.page.refusals(line.id)
            assert _REFUSED in why
            assert "Match" not in page.page.buttons(line.id)

        fresh = ReconcilePage(auth_client, card)
        fresh.redraws(line).redraws(line, **self._first(fresh, line))
        fresh.matches(line)
        assert event(purchase.ref).happened_on == statement.moved

    def test_with_no_script_it_comes_back_on_the_new_day(
        self, auth_client, card, statement, purchase,
    ):
        """The line says why, and the list under it is about the day it now shows (task#5106)."""
        line = statement.says(statement.made)
        page = ReconcilePage(auth_client, card, script=False, open=line.id)
        ticked = self._first(page, line)
        statement.says(statement.moved)

        why = page.is_refused(line, **ticked)

        assert _REFUSED in why
        assert len(page.page.refusals(line.id)) == 1
        rows = f"rows-{line.id}"
        assert page.page.ticked(line.id, rows) == ticked[rows]
        page.matches(line)
        assert event(purchase.ref).happened_on == statement.moved
