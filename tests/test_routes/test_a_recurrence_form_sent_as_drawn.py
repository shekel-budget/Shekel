"""A bill's or a transfer's form sent before its script has run saves what it shows (step#4991).

The server draws ``disabled`` only on a control it locks.  A box that is off because of another
control's choice (the interval beside "Does not repeat", the end date beside a count) is turned off
by ``recurrence_form.js`` once the page is shown, so a form sent before that posts every such box.
These cases send each form exactly as the server drew it and read what was stored: the box the
choices do not name changes nothing.  ``leftover_setting.js`` turns off "Money left over" for
income the same way.
"""

from datetime import timedelta

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.ref import TransactionType
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.recurrence import EndsAfterOccurrences, EndsOnDate, NeverEnds
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._test_helpers import cadence_payload, end_bound_payload

from ._repeats_on_page import form_as_posted

#: Every box a choice elsewhere on the form turns off.
_TOGGLED = ("interval_n", "max_per_month", "end_date", "max_occurrences")

#: A bookkeeping column says when a row was written, never what it means.
_BOOKKEEPING = {"id", "created_at", "updated_at"}


def _stored_rule(name):
    """Return every meaning-bearing column of the rule of the bill called *name*, and of its terms.

    Its one set of terms: a form saved as it was drawn starts no other.
    """
    db.session.expire_all()
    rule = db.session.query(TransactionTemplate).filter_by(name=name).one().recurrence_rule
    [terms] = rule.stretches
    return {
        column.name: getattr(row, column.name)
        for row in (rule, terms) for column in row.__table__.columns
        if column.name not in _BOOKKEEPING
    }


@pytest.mark.usefixtures("seed_periods_today")
class TestAFormSentAsDrawn:
    """What the choices name is saved, and nothing else the form posts."""

    @pytest.mark.parametrize("says", [
        pytest.param(
            {"unit": RecurrenceUnitEnum.MONTH, "interval_n": 3, "times": 7},
            id="every-3-months-7-times",
        ),
        pytest.param(
            {"unit": RecurrenceUnitEnum.MONTH, "interval_n": 1}, id="monthly-never-ending",
        ),
        pytest.param(
            {"unit": RecurrenceUnitEnum.PERIOD, "interval_n": 1, "max_per_month": 2, "days": 90},
            id="each-paycheck-at-most-2-a-month-to-a-date",
        ),
    ])
    def test_an_untouched_bill_keeps_its_repeat(self, auth_client, seed_user, says):
        """The edit form posts all four boxes, and its rule comes back unchanged."""
        today = display_today()
        last_day = today + timedelta(days=says["days"]) if "days" in says else None
        bound = NeverEnds()
        if last_day is not None:
            bound = EndsOnDate(on=last_day)
        elif "times" in says:
            bound = EndsAfterOccurrences(count=says["times"])
        expense = db.session.query(TransactionType).filter_by(name="Expense").one()
        created = auth_client.post("/templates", data={
            "name": "Water",
            "amount": "40.00",
            "category_id": seed_user["categories"]["Rent"].id,
            "transaction_type_id": expense.id,
            "account_id": seed_user["account"].id,
            "leftover_answer_id": ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER),
            **cadence_payload(
                unit=says["unit"], interval_n=says["interval_n"], starts_on=today,
                max_per_month=says.get("max_per_month"),
            ),
            **end_bound_payload(bound),
        })
        assert created.headers["Location"].endswith("/templates")
        before = _stored_rule("Water")
        assert {name: before[name] for name in _TOGGLED} == {
            "interval_n": says["interval_n"],
            "max_per_month": says.get("max_per_month"),
            "end_date": last_day,
            "max_occurrences": says.get("times"),
        }
        bill = db.session.query(TransactionTemplate).filter_by(name="Water").one()

        action = f"/templates/{bill.id}"
        sent = form_as_posted(auth_client, f"{action}/edit", action)
        assert set(_TOGGLED) <= set(sent), "a box the script turns off was drawn off"
        saved = auth_client.post(action, data=sent)

        assert saved.headers["Location"].endswith("/templates")
        assert _stored_rule("Water") == before

    def test_an_untouched_income_answers_nothing(self, auth_client, seed_user):
        """Its hidden "Starting with" posts a paycheck and no answer, which stores no change."""
        income = db.session.query(TransactionType).filter_by(name="Income").one()
        created = auth_client.post("/templates", data={
            "name": "Rent received",
            "amount": "300.00",
            "category_id": seed_user["categories"]["Rent"].id,
            "transaction_type_id": income.id,
            "account_id": seed_user["account"].id,
            **cadence_payload(
                unit=RecurrenceUnitEnum.MONTH, interval_n=1, starts_on=display_today(),
            ),
            **end_bound_payload(NeverEnds()),
        })
        assert created.headers["Location"].endswith("/templates")
        item = db.session.query(TransactionTemplate).filter_by(name="Rent received").one()
        answer = item.leftover_answer_id

        action = f"/templates/{item.id}"
        sent = form_as_posted(auth_client, f"{action}/edit", action)
        assert "leftover_answer_id" not in sent
        assert sent["leftover_start_period_id"], "the script's own list was drawn off"
        saved = auth_client.post(action, data=sent)

        assert saved.headers["Location"].endswith("/templates")
        db.session.expire_all()
        assert (item.is_income, item.leftover_answer_id) == (True, answer)
        assert not item.leftover_changes

    def test_a_new_transfer_that_does_not_repeat_is_one_transfer(self, auth_client, seed_user):
        """The interval box's 1 rides beside "Does not repeat" and makes no rule."""
        savings = add_savings(seed_user, "Savings")
        db.session.commit()

        sent = form_as_posted(
            auth_client, "/transfers/new", "/transfers",
            name="Once", amount="50.00", to_account_id=str(savings.id),
        )
        assert (sent["recurrence_unit"], sent["interval_n"]) == ("", "1")
        saved = auth_client.post("/transfers", data=sent)

        assert saved.status_code == 302
        assert not saved.headers["Location"].endswith("/transfers/new")
        template = db.session.query(TransferTemplate).filter_by(name="Once").one()
        assert template.recurrence_rule is None
        (made,) = db.session.query(Transfer).filter_by(transfer_template_id=template.id)
        assert made.pay_period_id == int(sent["start_period_id"])
