"""A tax return's item on the Recurring page and its own form (step#7648).

The plan holds a filer's federal and state refund, and what is owed on each, as items that follow
the Taxes tab.  Here: what the Recurring page and the item's form say of one, and each change its
form or the archive's button may not make, refused in words with nothing saved.

**Today is held at 2027-03-20**, inside the forty saved paychecks of ``tests/_tax_returns.py``'s
filer, whose figures are worked out by hand there.  Five days after the refunds' first day, so
their next is 2028's.
"""

from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction_template import TransactionTemplate
from tests._definition_edits import as_flashed, edit_door, post_edit
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._statement_forms import form_fields
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2027,
    tax_return_item,
    years_of_pay,
)
from tests._test_helpers import cadence_payload, freeze_today

_TODAY = date(2027, 3, 20)
_FIRST = date(2027, 3, 15)
_OWED = TxnTypeEnum.EXPENSE


@pytest.fixture(name="job")
def _job(monkeypatch, seed_user):
    """The filer's job, today held first."""
    freeze_today(monkeypatch, _TODAY)
    return years_of_pay(seed_user, saved=40)


def _text(page):
    """A page's text with every run of white space one space."""
    return " ".join(page.split())


def _recurring(client):
    """The Recurring page, its white space folded."""
    response = client.get("/templates")
    assert response.status_code == 200
    return _text(response.data.decode())


def _form(client, item):
    """The item's own form, its white space folded."""
    response = client.get(f"{edit_door(item)}/edit")
    assert response.status_code == 200
    return _text(response.data.decode())


def _stored(item):
    """What the item says, read again from the database."""
    db.session.expire_all()
    rule = item.recurrence_rule
    return (
        item.name, item.transaction_type_id, item.tax_return_kind_id, item.is_active,
        rule.newest.starts_on, rule.newest.from_place, rule.newest.interval_n,
        rule.newest.unit_id, item.leftover_answer_id,
    )


def _refused(client, item, sentence, **typed):
    """Send the item's form with *typed* and assert it was refused with *sentence*, unchanged."""
    before = _stored(item)
    response = post_edit(client, item, **typed)

    assert response.status_code == 200
    assert as_flashed(sentence) in response.data, _text(response.data.decode())[:3000]
    assert _stored(item) == before


@pytest.mark.usefixtures("job")
class TestWhatThePagesSay:
    """The next one's figure and day, or that it is not worked out."""

    def test_recurring_shows_the_next_one(self, auth_client, seed_user):
        """North Carolina's $522.75 on March 15, 2028, a twelfth of it $43.56 a month."""
        tax_return_item(seed_user, STATE, _FIRST)

        page = _recurring(auth_client)

        assert STATE_2027 == Decimal("522.75")
        assert '<span class="font-mono">$522.75</span>' in page
        assert 'data-sort-next="2028-03-15"' in page
        # 522.75 / 12 = 43.5625
        assert 'data-sort-monthly="43.56"' in page

    def test_the_form_names_the_day_and_the_tab(self, auth_client, seed_user):
        """The amount is a line of words, with no box to type in."""
        item = tax_return_item(seed_user, STATE, _FIRST)

        page = _form(auth_client, item)

        assert (
            '<span class="font-mono">$522.75</span> on Mar 15, 2028. '
            "Your Taxes tab works out this amount."
        ) in page
        assert 'name="amount"' not in page

    def test_what_is_owed_reads_the_same_way(self, auth_client, seed_user):
        """2027's $37.84 is next once 2026's day has come and gone."""
        item = tax_return_item(seed_user, FEDERAL, date(2027, 3, 18), _OWED)

        assert FEDERAL_OWED_2027 == Decimal("37.84")
        assert '<span class="font-mono">$37.84</span> on Mar 18, 2028.' in _form(
            auth_client, item,
        )

    def test_neither_shows_a_figure_there_is_not(self, auth_client, seed_user, job):
        """With no job to work it out from, both say so, and no $0.00 stands in for it."""
        item = tax_return_item(seed_user, STATE, _FIRST)
        job.is_active = False
        db.session.commit()

        page = _recurring(auth_client)
        assert '<span class="text-muted">Not worked out yet</span>' in page
        assert 'data-sort-next="2028-03-15"' in page
        form = _form(auth_client, item)
        assert "Not worked out yet. Your Taxes tab works out this amount." in form
        assert "$0.00" not in form

    def test_a_form_sent_as_drawn_changes_nothing(self, auth_client, seed_user):
        """Saved with nothing typed, the item is what it was, and its form saves."""
        item = tax_return_item(seed_user, STATE, _FIRST)
        before = _stored(item)

        response = post_edit(auth_client, item)

        assert b"alert-danger" not in response.data
        assert _stored(item) == before

    def test_its_name_and_day_are_its_owners(self, auth_client, seed_user):
        """A new name, and April 2 from next year on."""
        item = tax_return_item(seed_user, STATE, _FIRST)

        response = post_edit(auth_client, item, name="NC refund", starts_on="2028-04-02")

        assert b"alert-danger" not in response.data
        assert '<span class="font-mono">$522.75</span> on Apr 2, 2028.' in _form(
            auth_client, item,
        )
        assert _stored(item)[0] == "NC refund"


@pytest.mark.usefixtures("job")
class TestWhatItsFormMayNotSave:
    """Each is refused in words, and nothing of the save is kept."""

    def test_no_amount_can_be_typed(self, auth_client, seed_user):
        """A crafted amount, since the form has no box, is refused with where to type one."""
        item = tax_return_item(seed_user, STATE, _FIRST)
        url = edit_door(item)
        payload = MultiDict(form_fields(auth_client.get(f"{url}/edit").data.decode(), url))
        payload["amount"] = "700.00"

        response = auth_client.post(url, data=payload, follow_redirects=True)

        assert as_flashed(
            "Your Taxes tab works out this amount, so it cannot be typed here. If you "
            "know what one year really comes to, type over that one on the grid."
        ) in response.data
        assert item.amount_versions == EMPTY_LIST

    def test_it_keeps_its_type(self, auth_client, seed_user):
        """A refund is not what is owed: that half has an item of its own.

        Picking Expense opens "Money left over", which the browser asks an answer of.
        """
        item = tax_return_item(seed_user, STATE, _FIRST)

        _refused(
            auth_client, item,
            "'State refund' follows your Taxes tab, so it can't be changed between income "
            "and expense.",
            transaction_type_id=str(ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)),
            leftover_answer_id=str(
                ref_cache.leftover_answer_id(LeftoverAnswerEnum.UNPAID_UNTIL_PAID),
            ),
        )

    @pytest.mark.parametrize("repeats", [
        pytest.param(lambda: cadence_payload(RecurrenceUnitEnum.MONTH), id="monthly"),
        pytest.param(
            lambda: cadence_payload(RecurrenceUnitEnum.YEAR, interval_n=2), id="every 2 years",
        ),
    ])
    def test_it_comes_once_a_year(self, auth_client, seed_user, repeats):
        """Monthly would count one refund twelve times, and every two years would skip one."""
        item = tax_return_item(seed_user, STATE, _FIRST)

        _refused(
            auth_client, item,
            "'State refund' follows your Taxes tab, so it has to repeat once a year.",
            **repeats(),
        )

    def test_no_calendar_year_holds_two(self, auth_client, seed_user):
        """March 2027's has come; next on December 10, 2027 would settle 2026 a second time."""
        item = tax_return_item(seed_user, STATE, _FIRST)

        _refused(
            auth_client, item,
            "'State refund' follows your Taxes tab, so it can come only once in a calendar "
            "year. These dates would put two in 2027.",
            starts_on="2027-12-10",
        )

    def test_a_year_may_be_left_out(self, auth_client, seed_user):
        """Next in 2029: 2028 holds none, and no year holds two."""
        item = tax_return_item(seed_user, STATE, _FIRST)

        response = post_edit(auth_client, item, starts_on="2029-03-15")

        assert b"alert-danger" not in response.data
        assert _stored(item)[4] == date(2029, 3, 15)

    @pytest.mark.parametrize("answer", [
        LeftoverAnswerEnum.BACK_TO_CHECKING, LeftoverAnswerEnum.CARRIES_OVER,
    ])
    def test_what_is_owed_has_no_money_left_over(self, auth_client, seed_user, answer):
        """It is paid or it is not: an envelope's rest would be of no tax year."""
        item = tax_return_item(seed_user, FEDERAL, date(2027, 4, 15), _OWED)

        _refused(
            auth_client, item,
            "'Federal tax owed' follows your Taxes tab, so it has to stay unpaid until you "
            "pay it.",
            leftover_answer_id=str(ref_cache.leftover_answer_id(answer)),
        )

    def test_nor_from_a_later_paycheck(self, auth_client, seed_user):
        """The same answer, starting with the paycheck of June 18, is refused the same way."""
        item = tax_return_item(seed_user, FEDERAL, date(2027, 4, 15), _OWED)
        later = db.session.query(PayPeriod).filter_by(
            user_id=seed_user["user"].id, start_date=date(2027, 6, 18),
        ).one()

        _refused(
            auth_client, item,
            "'Federal tax owed' follows your Taxes tab, so it has to stay unpaid until you "
            "pay it.",
            leftover_answer_id=str(
                ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER),
            ),
            leftover_start_period_id=str(later.id),
        )
        assert item.leftover_setting.changes == EMPTY_TUPLE


@pytest.mark.usefixtures("job")
class TestOnlyOneIsLive:
    """A second of the same half would count each year twice."""

    def test_an_archived_one_stays_archived_beside_a_live_one(self, auth_client, seed_user):
        """Refused by naming the one the plan has, and brought back once that is archived."""
        first = tax_return_item(seed_user, STATE, _FIRST)
        auth_client.post(f"/templates/{first.id}/archive")
        second = tax_return_item(seed_user, STATE, _FIRST)
        second.name = "NC refund"
        db.session.commit()

        response = auth_client.post(
            f"/templates/{first.id}/unarchive", follow_redirects=True,
        )

        assert as_flashed(
            "Your plan already counts this, as 'NC refund', and there can be only one at a "
            "time. Archive 'NC refund' first."
        ) in response.data
        db.session.expire_all()
        assert not first.is_active

        auth_client.post(f"/templates/{second.id}/archive")
        auth_client.post(f"/templates/{first.id}/unarchive")
        db.session.expire_all()
        assert (first.is_active, second.is_active) == (True, False)

    def test_its_other_half_and_the_other_return_are_no_second_one(
        self, auth_client, seed_user,
    ):
        """What is owed to the state, and the federal refund, each stand beside it."""
        item = tax_return_item(seed_user, STATE, _FIRST)
        auth_client.post(f"/templates/{item.id}/archive")
        tax_return_item(seed_user, STATE, date(2027, 4, 15), _OWED)
        tax_return_item(seed_user, FEDERAL, _FIRST)

        auth_client.post(f"/templates/{item.id}/unarchive")

        db.session.expire_all()
        assert db.session.get(TransactionTemplate, item.id).is_active

    def test_the_archived_drawer_shows_nothing_to_come(self, auth_client, seed_user):
        """An archived refund has no next one: $0.00, as a card's archived payment shows."""
        item = tax_return_item(seed_user, STATE, _FIRST)
        auth_client.post(f"/templates/{item.id}/archive")

        page = _recurring(auth_client)
        drawer = page[page.index("State refund"):]

        assert "$0.00" in drawer
        assert "$522.75" not in page
