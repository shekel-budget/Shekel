"""
Shekel Budget App -- a transfer sent elsewhere asks before moving a row changed by hand

Plan step **recurrence:R7d-g-2**'s card step#5216, its task#6540 (**ruling#3230**).

**The failing control.**  A save that changed either account of a transfer moved its unpaid
ones and left each one its owner had changed by hand on the old accounts, with no page and
no notice.  A bill's save already asked.  An item that no longer repeats was asked nothing
either, bill or transfer.

**The money unless a case says otherwise.**  Paydays are Jan 2 and every two weeks after;
today is Jan 10.  Checking opens at $1,000.00, and every other account at $0.00.  $200.00
goes from checking to savings on the 3rd from Feb 3, and Mar 3's is typed to $300.00.  Every
save posts what its page renders.
"""

import html
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_recurrence
from app.services.balance_at import BalanceContext, balance_at
from tests import _events
from tests._card_terms import a_visa
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import empty_savings, monthly_transfer, price_read_at, row_answering
from tests._statement_forms import form_fields
from tests._test_helpers import create_account_of_type, month_brought_back
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _FEB_3,
    _FEB_13,
    _FEB_14,
    _JAN_2,
    _JAN_10,
    _JAN_30,
    _MAR_3,
    _MAR_31,
    _answered,
    _follow,
    _paying,
    _type_over,
    _url,
)
from tests.test_routes.test_card_repeating_row_moved import _move

_ZERO = Decimal("0.00")


@pytest.fixture(name="on_jan_10")
def _on_jan_10():
    """Today is Jan 10, inside the owner's first paycheck and before every row."""
    with held_at(_JAN_10):
        yield


@pytest.fixture(name="on_feb_14")
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck and after Jan 30's has ended."""
    with held_at(_FEB_14):
        yield


def _spare(seed_user):
    """A second committed checking account holding nothing, opened on the first payday."""
    account = create_account_of_type(
        seed_user, db.session, "Checking", "Spare",
        anchor_balance=_ZERO, observed_on=_JAN_2,
    )
    db.session.commit()
    return account


def _typed_march(client, template):
    """Mar 3's row of *template*, typed to $300.00."""
    row = row_answering(template, _MAR_3)
    _type_over(client, row, "300.00")
    return row


def _said(response):
    """A page as a reader sees its text: entities decoded, whitespace collapsed."""
    assert response.status_code == 200
    return " ".join(html.unescape(response.data.decode()).split())


def _where(row, answer):
    """The answer to the account question about *row*."""
    return {f"conflict_account_{row.id}": answer}


def _accounts(row):
    """The two accounts *row* is on."""
    return row.from_account_id, row.to_account_id


def _held_on(seed_user, *accounts, as_of=_JAN_10):
    """What each account holds at the end of March."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=as_of)
    return [balance_at(account, ctx, _MAR_31) for account in accounts]


@pytest.mark.usefixtures("on_jan_10", "seed_periods")
class TestTheSaveAsks:
    """POST /transfers/<id> with another account, over Mar 3's changed by hand."""

    def test_it_stops_names_both_accounts_and_saves_nothing(self, auth_client, seed_user):
        """The buttons name where the money goes now and where it would; no price is asked."""
        template = _paying(seed_user, "transfer")
        savings_id = template.newest_to_account_id
        row = _typed_march(auth_client, template)
        holiday = empty_savings(seed_user, "Holiday")

        page = _said(post_edit(auth_client, template, to_account_id=str(holiday.id)))

        assert (
            "You moved <strong>Extra to the card</strong> to "
            "<strong>Checking → Holiday</strong>."
        ) in page
        assert "Keep on Checking → Savings" in page
        assert "Move to Checking → Holiday" in page
        assert "They move to Checking → Holiday with it. Any overdue one does too." in page
        assert f"conflict_account_{row.id}" in page
        assert "conflict_decision_" not in page
        db.session.expire_all()
        assert template.newest_to_account_id == savings_id
        assert row_answering(template, _FEB_3).to_account_id == savings_id
        assert row.to_account_id == savings_id

    def test_moved_it_goes_to_the_new_account_as_it_was_typed(self, auth_client, seed_user):
        """Holiday gets 200 + 300 = $500.00 by the end of March, and savings nothing."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        row = _typed_march(auth_client, template)
        holiday = empty_savings(seed_user, "Holiday")

        _answered(
            auth_client, template, _where(row, "use"), to_account_id=str(holiday.id),
        )

        assert _accounts(row) == (seed_user["account"].id, holiday.id)
        assert (row.is_override, row.due_date) == (True, _MAR_3)
        assert price_read_at(row, _JAN_10) == Decimal("300.00")
        assert _held_on(seed_user, seed_user["account"], savings, holiday) == [
            Decimal("500.00"), _ZERO, Decimal("500.00"),
        ]

    def test_kept_it_stays_and_a_later_save_leaves_it(self, auth_client, seed_user):
        """Savings gets Mar 3's $300.00, Holiday Feb 3's $200.00, after a second save too."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        row = _typed_march(auth_client, template)
        holiday = empty_savings(seed_user, "Holiday")

        _answered(
            auth_client, template, _where(row, "keep"), to_account_id=str(holiday.id),
        )
        save_edit(auth_client, template, name="Put by")

        assert _accounts(row) == (seed_user["account"].id, savings.id)
        assert (row.is_override, row_answering(template, _FEB_3).name) == (True, "Put by")
        assert _held_on(seed_user, seed_user["account"], savings, holiday) == [
            Decimal("500.00"), Decimal("300.00"), Decimal("200.00"),
        ]

    @pytest.mark.parametrize("both", [False, True], ids=["from", "from-and-to"])
    def test_the_account_it_leaves_is_asked_about_too(self, auth_client, seed_user, both):
        """Sent from Spare instead: checking keeps its $1,000.00 and Spare sends $500.00."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        row = _typed_march(auth_client, template)
        spare, holiday = _spare(seed_user), empty_savings(seed_user, "Holiday")
        goes_to = holiday if both else savings
        typed = {"from_account_id": str(spare.id), "to_account_id": str(goes_to.id)}

        page = _said(post_edit(auth_client, template, **typed))
        _answered(auth_client, template, _where(row, "use"), **typed)

        assert f"Move to Spare → {goes_to.name}" in page
        assert _accounts(row) == (spare.id, goes_to.id)
        assert _held_on(seed_user, seed_user["account"], spare, goes_to) == [
            Decimal("1000.00"), Decimal("-500.00"), Decimal("500.00"),
        ]

    def test_the_accounts_swapped_are_one_answer(self, auth_client, seed_user):
        """Savings to checking: moved, both are sent back, 1,000 + 200 + 300 = $1,500.00."""
        template = _paying(seed_user, "transfer")
        savings, checking = template.newest_to_account, seed_user["account"]
        row = _typed_march(auth_client, template)

        _answered(
            auth_client, template, _where(row, "use"),
            from_account_id=str(savings.id), to_account_id=str(checking.id),
        )

        assert _accounts(row) == (savings.id, checking.id)
        assert _held_on(seed_user, checking, savings) == [
            Decimal("1500.00"), Decimal("-500.00"),
        ]

    def test_one_put_in_another_paycheck_moves_in_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """Mar 3's $200.00 put in Mar 13's paycheck is a hand change: asked, and kept there."""
        template = _paying(seed_user, "transfer")
        row = _move(auth_client, row_answering(template, _MAR_3), seed_periods[5])
        holiday = empty_savings(seed_user, "Holiday")

        _answered(
            auth_client, template, _where(row, "use"), to_account_id=str(holiday.id),
        )

        assert (row.to_account_id, row.pay_period_id, row.is_override) == (
            holiday.id, seed_periods[5].id, True,
        )
        assert price_read_at(row, _JAN_10) == Decimal("200.00")

    def test_a_crafted_answer_moves_no_paid_row(self, auth_client, seed_user):
        """Feb 3's is paid, so it is never asked about; answered for, it stays on savings."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        row = _typed_march(auth_client, template)
        paid = row_answering(template, _FEB_3)
        _events.transferred(paid)
        db.session.commit()
        holiday = empty_savings(seed_user, "Holiday")
        url = _url(template)
        asked = form_fields(
            post_edit(auth_client, template, to_account_id=str(holiday.id)).data.decode(), url,
        )
        assert f"conflict_account_{paid.id}" not in dict(asked)

        answers = {**_where(row, "use"), **_where(paid, "use")}
        response = auth_client.post(url, data={**dict(asked), **answers})

        assert response.status_code == 302
        db.session.expire_all()
        assert (row.to_account_id, paid.to_account_id) == (holiday.id, savings.id)


@pytest.mark.usefixtures("on_jan_10", "seed_periods")
class TestBesideANewAmount:
    """The save sends the transfer to Holiday at $250.00, so both are asked on one page."""

    @pytest.mark.parametrize(("answer", "held"), [("use", False), ("keep", True)])
    def test_the_amount_followed_leaves_the_account_its_own_answer(
        self, auth_client, seed_user, answer, held,
    ):
        """Followed it is $250.00: on Holiday it is the transfer's own, on savings held."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        row = _typed_march(auth_client, template)
        holiday = empty_savings(seed_user, "Holiday")

        _answered(
            auth_client, template, {**_follow(row), **_where(row, answer)},
            to_account_id=str(holiday.id), amount="250.00",
        )

        assert row.to_account_id == (savings.id if held else holiday.id)
        assert row.is_override is held
        assert price_read_at(row, _JAN_10) == Decimal("250.00")
        # Feb 3's $250.00 goes to Holiday either way.
        assert _held_on(seed_user, seed_user["account"], savings, holiday) == [
            Decimal("500.00"),
            Decimal("250.00") if held else _ZERO,
            Decimal("250.00") if held else Decimal("500.00"),
        ]

    def test_a_deleted_one_brought_back_goes_to_the_new_account(
        self, auth_client, seed_user,
    ):
        """Mar 3's deleted, then the move: back at $250.00, to Holiday and not to savings."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        delete_by_its_popover(auth_client, row_answering(template, _MAR_3))
        holiday = empty_savings(seed_user, "Holiday")
        save_edit(auth_client, template, to_account_id=str(holiday.id), amount="250.00")

        month_brought_back(template, _MAR_3)

        row = row_answering(template, _MAR_3)
        assert row.is_override is False
        assert _accounts(row) == (seed_user["account"].id, holiday.id)
        assert _held_on(seed_user, seed_user["account"], savings, holiday) == [
            Decimal("500.00"), _ZERO, Decimal("500.00"),
        ]


class TestOntoACard:
    """A transfer sent to a card instead of savings."""

    @pytest.mark.usefixtures("on_feb_14")
    def test_one_whose_day_has_passed_is_dated_today(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 30's, put in Feb 13's paycheck, pays the card Feb 14 once moved to it.

        A day already past is the card's counted history (ruling#2965), so left on Jan 30 it
        would pay nothing off.
        """
        savings = empty_savings(seed_user)
        template = monthly_transfer(seed_user, savings, _JAN_30)
        row = _move(auth_client, row_answering(template, _JAN_30), seed_periods[3])
        assert (row.due_date, row.pay_period_id) == (_JAN_30, seed_periods[3].id)
        card = a_visa(seed_user)
        db.session.commit()

        _answered(auth_client, template, _where(row, "use"), to_account_id=str(card.id))

        assert (row.to_account_id, row.due_date) == (card.id, _FEB_14)
        assert (row.pay_period_id, row.occurs_on) == (seed_periods[3].id, _JAN_30)
        assert _FEB_13 <= row.due_date


@pytest.mark.usefixtures("on_jan_10", "seed_periods")
class TestOneThatDoesNotRepeat:
    """The accounts are asked about whether or not the transfer still repeats.

    A bill's form has no "Does not repeat", so its save always leaves it a schedule.
    """

    @pytest.mark.parametrize("answer", ["use", "keep"])
    def test_stopped_before_the_move(self, auth_client, seed_user, answer):
        """Its repeat was stopped, which left Mar 3's $300.00 alone; then it is moved."""
        template = _paying(seed_user, "transfer")
        savings = template.newest_to_account
        row = _typed_march(auth_client, template)
        save_edit(auth_client, template, recurrence_unit="")
        assert not template.recurs
        holiday = empty_savings(seed_user, "Holiday")

        page = _said(post_edit(auth_client, template, to_account_id=str(holiday.id)))
        _answered(
            auth_client, template, _where(row, answer), to_account_id=str(holiday.id),
        )

        assert "Checking → Holiday</strong>. You changed the instances below" in page
        assert "Your other upcoming instances" not in page
        assert "They move to" not in page
        assert "conflict_decision_" not in page
        assert template.newest_to_account_id == holiday.id
        assert (row.is_override, price_read_at(row, _JAN_10)) == (True, Decimal("300.00"))
        gets_it, does_not = (holiday, savings) if answer == "use" else (savings, holiday)
        assert _held_on(seed_user, gets_it, does_not) == [Decimal("300.00"), _ZERO]

    def test_stopped_by_the_same_save(self, auth_client, seed_user):
        """Stopped, re-priced and moved at once: the accounts alone are asked about."""
        template = _paying(seed_user, "transfer")
        row = _typed_march(auth_client, template)
        holiday = empty_savings(seed_user, "Holiday")
        typed = {
            "to_account_id": str(holiday.id), "recurrence_unit": "", "amount": "250.00",
        }

        page = _said(post_edit(auth_client, template, **typed))
        _answered(auth_client, template, _where(row, "use"), **typed)

        assert "conflict_decision_" not in page
        assert not template.recurs
        assert row.to_account_id == holiday.id
        assert _held_on(seed_user, holiday) == [Decimal("300.00")]

    def test_a_save_that_moves_nothing_asks_nothing(self, auth_client, seed_user):
        """Renamed after it was stopped: it saves, and Mar 3's is left as it was."""
        template = _paying(seed_user, "transfer")
        row = _typed_march(auth_client, template)
        save_edit(auth_client, template, recurrence_unit="")

        save_edit(auth_client, template, name="Put by")

        assert (template.name, row.is_override) == ("Put by", True)


@pytest.mark.usefixtures("on_jan_10", "seed_periods")
class TestTheActItself:
    """``transfer_recurrence.resolve_conflicts(..., "move", ...)`` called directly."""

    def test_only_a_live_unpaid_one_changed_by_hand_moves(self, auth_client, seed_user):
        """Of a paid, a deleted, an untouched and a typed one, the typed one alone moves."""
        template = _paying(seed_user, "transfer")
        savings_id = template.newest_to_account_id
        rows = db.session.query(Transfer).filter_by(
            transfer_template_id=template.id,
        ).order_by(Transfer.due_date).all()
        paid, typed, deleted, untouched = rows
        _type_over(auth_client, typed, "300.00")
        _type_over(auth_client, deleted, "300.00")
        delete_by_its_popover(auth_client, deleted)
        _events.transferred(paid)
        holiday = empty_savings(seed_user, "Holiday")
        template.newest_to_account_id = holiday.id
        db.session.flush()

        transfer_recurrence.resolve_conflicts(
            [row.id for row in rows], "move", BalanceContext.build(template.user_id),
        )
        db.session.commit()

        assert [row.to_account_id for row in (paid, typed, deleted, untouched)] == [
            savings_id, holiday.id, savings_id, savings_id,
        ]
