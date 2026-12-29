"""
Shekel Budget App -- an archived bill or transfer comes back following what it says now

Step#5216, its task#6143.  Unarchiving restores the unpaid rows the archive hid and then
brings them into line with the definition as it stands, by one act for both kinds
(``routes/_unarchive_act``).  A bill's door only filled in missing rows until then, so a bill
edited while it was archived came back as it had been: on its old dates, on the account it
had left, and past an end date set meanwhile.  Its new dates are
``test_the_next_due_pick.py::TestAnArchivedDefinition``'s.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Feb 16.  Unless it says otherwise a case is a $100.00
bill from checking, or a transfer to savings, monthly on the 25th from Feb 25: its rows are
Feb 25, Mar 25 and Apr 25.  Every save posts what the edit page rendered, typed over.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.routes.templates import crud
from app.services import recurrence_engine
from app.services.amount_ownership import state_own_amount
from app.utils.dates import display_today
from tests._definition_edits import edit_door, save_edit
from tests._empty import EMPTY_LIST
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    every_row_of,
    monthly_item,
    price_read_at,
    row_answering,
    schedule_of,
)
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_services.test_archiving_a_salary_profile import (
    _archive as _deactivate,
    _salary_profile,
)

_FEB_25 = date(2026, 2, 25)
_FEB_28 = date(2026, 2, 28)
_MAR_25 = date(2026, 3, 25)
_MAR_28 = date(2026, 3, 28)
_APR_25 = date(2026, 4, 25)
_APR_28 = date(2026, 4, 28)

#: What each kind's message calls the rows it counts.
_NOUN = {"bill": "transaction", "transfer": "transfer"}


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with held_at(date(2026, 2, 16)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which kind's Archive and Unarchive the case presses."""
    return request.param


def _press(client, definition, act, **posted):
    """Press *act* on *definition*'s row of the Recurring page; the page it lands on."""
    response = client.post(
        f"{edit_door(definition)}/{act}", data=posted, follow_redirects=True,
    )
    assert response.status_code == 200, response.data[:400]
    db.session.expire_all()
    return response.data.decode()


def _ended_on_mar_31(client, definition):
    """Set "Ends" to Mar 31 on *definition*'s edit page, which drops Apr 25."""
    save_edit(
        client, definition, recurrence_end_mode="on_date", end_date="2026-03-31",
    )


@pytest.mark.usefixtures("seed_periods")
class TestAnEndDateSetMeanwhile:
    """A row past the end is not owed, and the message counts the ones that are there."""

    def test_the_row_past_it_does_not_come_back(self, auth_client, seed_user, kind):
        """Three hidden, one of them past Mar 31: two are back, and the message says two."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _press(auth_client, paying, "archive")
        _ended_on_mar_31(auth_client, paying)

        page = _press(auth_client, paying, "unarchive")

        assert _live_dates(paying) == [_FEB_25, _MAR_25]
        assert f"2 projected {_NOUN[kind]}(s) restored." in page

    def test_one_holding_a_note_comes_back_and_is_named(
        self, auth_client, seed_user, kind,
    ):
        """Apr 25 holds the owner's note, so it is left in place and the page says why."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        assert _save(
            auth_client, row_answering(paying, _APR_25), notes="ask for the refund",
        ).status_code == 200
        _press(auth_client, paying, "archive")
        _ended_on_mar_31(auth_client, paying)

        page = _press(auth_client, paying, "unarchive")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_25]
        assert f"3 projected {_NOUN[kind]}(s) restored." in page
        assert (
            "1 upcoming instance was left in place because it holds purchases, notes"
        ) in page


@pytest.mark.usefixtures("seed_periods")
class TestARowChangedByHand:
    """It comes back as its owner left it, and nothing is asked."""

    def test_a_price_typed_over_moves_and_is_kept(self, auth_client, seed_user, kind):
        """March at $60.00, "Next due" set to Feb 28: March is due Mar 28, still $60.00."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        march = row_answering(paying, _MAR_25)
        _type_over(auth_client, march, "60.00")
        _press(auth_client, paying, "archive")
        save_edit(auth_client, paying, starts_on="2026-02-28")

        _press(auth_client, paying, "unarchive")

        assert _live_dates(paying) == [_FEB_28, _MAR_28, _APR_28]
        row = every_row_of(paying)[march.id]
        assert (row.occurs_on, row.due_date, row.is_override) == (_MAR_28, _MAR_28, True)
        assert price_read_at(row, display_today()) == Decimal("60.00")

    def test_one_put_in_another_paycheck_stays_there(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """April put in Apr 10's paycheck stays, while the other two move to the 28th."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        april = _move(auth_client, row_answering(paying, _APR_25), seed_periods[7]).id
        _press(auth_client, paying, "archive")
        save_edit(auth_client, paying, starts_on="2026-02-28")

        _press(auth_client, paying, "unarchive")

        row = every_row_of(paying)[april]
        assert (row.occurs_on, row.pay_period_id) == (_APR_25, seed_periods[7].id)
        assert _live_dates(paying) == [_FEB_28, _MAR_28, _APR_25]

    def test_on_a_bill_moved_to_another_account_it_stays_on_its_own(
        self, auth_client, seed_user,
    ):
        """The bill moved to savings: its rows are there, and March's typed one on checking.

        ruling#3230: a row changed by hand does not move to another account without its
        owner being asked, and an unarchive has no edit to ask about.
        """
        bill = monthly_item(seed_user, "bill", _FEB_25)
        savings = empty_savings(seed_user)
        march = row_answering(bill, _MAR_25)
        _type_over(auth_client, march, "60.00")
        _press(auth_client, bill, "archive")
        save_edit(auth_client, bill, account_id=str(savings.id))

        _press(auth_client, bill, "unarchive")

        assert {
            row.occurs_on: row.account_id for row in every_row_of(bill).values()
        } == {
            _FEB_25: savings.id,
            _MAR_25: seed_user["account"].id,
            _APR_25: savings.id,
        }

    def test_an_answer_posted_with_the_press_is_not_read(
        self, auth_client, seed_user, kind,
    ):
        """The page that asks belongs to an edit: "use the template" here changes nothing."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        march = row_answering(paying, _MAR_25)
        _type_over(auth_client, march, "60.00")
        _press(auth_client, paying, "archive")

        _press(
            auth_client, paying, "unarchive",
            conflict_apply="1", **{f"conflict_decision_{march.id}": "use"},
        )

        assert price_read_at(every_row_of(paying)[march.id], display_today()) == Decimal("60.00")


@pytest.mark.usefixtures("seed_periods")
def test_a_deactivated_profiles_paychecks_keep_their_amounts(auth_client, seed_user):
    """Finding N-261's figures survive the unarchive, which states no price.

    Deactivating a salary profile writes what each planned paycheck was worth onto it and
    leaves it live.  The definition then has one price, that day's paycheck, $3,009.62 here
    ($4,000.00 less tax), so a last paycheck worth $3,328.41 would lose $318.79 to it.  The
    fixture's pay never changes, so that paycheck is given its own figure by the act the
    deactivation uses.
    """
    profile, paycheck = _salary_profile(seed_user)
    db.session.commit()
    recurrence_engine.generate_for_template(
        paycheck, schedule_of(seed_user["user"].id), seed_user["scenario"].id,
    )
    db.session.commit()
    assert _deactivate(auth_client, profile).status_code == 200
    db.session.expire_all()
    last = row_answering(paycheck, date(2026, 5, 8))
    state_own_amount(last, Decimal("3328.41"))
    db.session.commit()
    before = {
        row.id: price_read_at(row, display_today()) for row in every_row_of(paycheck).values()
    }
    assert before[last.id] == Decimal("3328.41")
    assert before[row_answering(paycheck, date(2026, 4, 24)).id] == Decimal("3009.62")

    _press(auth_client, paycheck, "unarchive")

    assert paycheck.is_active is True
    assert {
        row.id: price_read_at(row, display_today()) for row in every_row_of(paycheck).values()
    } == before


@pytest.mark.usefixtures("seed_periods")
def test_an_edit_made_in_another_tab_is_a_message_not_an_error(
    auth_client, seed_user, monkeypatch,
):
    """The bill changes between the press reading it and writing it: nothing is restored.

    The definition's write is flushed under the guard before any row is read, as a
    transfer's is.
    """
    bill = monthly_item(seed_user, "bill", _FEB_25)
    _press(auth_client, bill, "archive")
    real_get = crud.get_or_404

    def load_then_race(model, row_id):
        """Read the bill as the door does, then save it from the other tab."""
        template = real_get(model, row_id)
        with db.engine.connect() as conn:
            conn.execute(
                text(
                    "UPDATE budget.transaction_templates "
                    "SET version_id = version_id + 1 WHERE id = :id"
                ),
                {"id": row_id},
            )
            conn.commit()
        return template

    monkeypatch.setattr(crud, "get_or_404", load_then_race)

    page = _press(auth_client, bill, "unarchive")

    assert "This recurring transaction was changed by another action." in page
    assert db.session.get(TransactionTemplate, bill.id).is_active is False
    assert _live_dates(bill) == EMPTY_LIST


@pytest.mark.usefixtures("seed_periods")
def test_an_owner_with_no_baseline_scenario_gets_the_rows_as_they_were(
    auth_client, seed_user, kind,
):
    """With no baseline scenario nothing is brought into line, and nothing breaks.

    The three rows are restored on the dates they were hidden with, "Next due" set to
    Feb 28 meanwhile or not.
    """
    paying = monthly_item(seed_user, kind, _FEB_25)
    _press(auth_client, paying, "archive")
    save_edit(auth_client, paying, starts_on="2026-02-28")
    seed_user["scenario"].is_baseline = False
    db.session.commit()

    page = _press(auth_client, paying, "unarchive")

    assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_25]
    assert f"3 projected {_NOUN[kind]}(s) restored." in page
